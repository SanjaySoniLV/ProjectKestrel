"""Fast upgrade of an existing folder to the current pipeline (2.x -> 4 and 3.x -> 4).

Built from the real legacy fixtures in fixtures/legacy_databases (plus tiny crop
/ export JPEGs) with stubbed BioCLIP / SigLIP / quality models and a stubbed
crop mask, so it runs in the fast lane. The key property: the upgrade never
touches the user's decisions -- culling marks, manual star ratings, scene names /
tags, the primary-crop choice -- and never deletes a detection.
"""

import json
import os
import shutil
import sys
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import config, quality_model as qm
from kestrel_analyzer import smart_search as ss
from kestrel_analyzer import upgrade
from kestrel_analyzer.ml import siglip

pytestmark = pytest.mark.unit

FIX = Path(__file__).parent.parent / "fixtures" / "legacy_databases"


def _axis(i):
    v = np.zeros(siglip.DIM, np.float32)
    v[0] = 1.0
    v[i] = 1.0
    return v / np.linalg.norm(v)


class _Species:
    def set_regions(self, regions):
        self.regions = list(regions)

    def embed(self, img):
        return _axis(3)[None]

    def route(self, emb):
        return {"route": "bird", "bird_prob": 0.98, "wildlife_prob": 0.02, "wildlife_label": None,
                "wildlife_scientific": "", "wildlife_family": "", "wildlife_class": "", "wildlife_confidence": 0.0}

    def classify_embedding(self, emb, top_k=5):
        return {"top_species_labels": np.array(["Pine Siskin"], dtype=object), "top_species_scores": np.array([0.77]),
                "top_family_labels": ["Finch sp."], "top_family_scores": [0.88]}


class _Siglip:
    def embed(self, img):
        return _axis(4)[None]


class _Quality:
    def __init__(self):
        self.calls = 0

    def classify(self, crop, mask):
        self.calls += 1
        return 0.912


class _Gate:
    def __init__(self, score=0.9):
        self.score = score

    def animal_score(self, emb):
        return self.score


class _Models:
    def __init__(self, gate_score=0.9):
        self.species_clf = _Species()
        self.siglip_img = _Siglip()
        self.quality_clf = _Quality()
        self.animal_gate = _Gate(gate_score)
        self.sn_sam = object()


@pytest.fixture(autouse=True)
def _no_sam_and_no_influence(monkeypatch):
    # The crop mask needs MegaDetector + SAM-HQ; influence "none" keeps quality == quality_v5.
    monkeypatch.setattr(upgrade, "fast_mask", lambda models, crop: np.ones(crop.shape[:2], np.float32))
    monkeypatch.setattr(qm, "settings_adjust_levels", lambda: ("none", "none"))


def _build(tmp_path, stem="v_file-size", culled=True):
    from PIL import Image

    root = tmp_path / "shoot"
    kdir = root / ".kestrel"
    (kdir / "crop").mkdir(parents=True)
    (kdir / "export").mkdir()
    df = pd.read_csv(FIX / f"{stem}_kestrel_database.csv")
    if culled:
        df["culled"] = ["reject", "", "accept", ""]
        df["culled_origin"] = ["manual", "", "manual", ""]
    df.to_csv(kdir / "kestrel_database.csv", index=False)
    shutil.copy(FIX / f"{stem}_kestrel_metadata.json", kdir / "kestrel_metadata.json")
    sd_src = FIX / f"{stem}_kestrel_scenedata.json"
    sd = json.loads(sd_src.read_text()) if sd_src.exists() else {"version": "2.0", "image_ratings": {}, "scenes": {}}
    if "2" in sd.get("scenes", {}):
        sd["scenes"]["2"]["user_tags"] = {"species": ["Yellow Warbler"], "families": [], "finalized": True}
        sd["scenes"]["2"]["name"] = "warblers at the pond"
    sd["image_ratings"] = {"IMG_2014.CR3": {"rating": 5, "origin": "manual"}}
    (kdir / "kestrel_scenedata.json").write_text(json.dumps(sd, indent=2))
    for fn in df["filename"]:
        base = os.path.splitext(fn)[0]
        Image.new("RGB", (64, 64), (90, 120, 60)).save(kdir / "crop" / f"{base}_crop_0.jpg")
        Image.new("RGB", (96, 64), (40, 80, 160)).save(kdir / "export" / f"{base}_export.jpg")
    return root, kdir


def test_eligibility_rules(tmp_path):
    _, kdir = _build(tmp_path)
    e = upgrade.eligibility(str(kdir))
    assert e["status"] == "upgradable" and e["version"] == "2.0.4" and e["missing"] == 4
    # Kentucky-Warbler (1.7.0) predates the 2.0.0 detector/crop pipeline.
    _, k_old = _build(tmp_path / "old", stem="v_Kentucky-Warbler")
    assert upgrade.eligibility(str(k_old))["status"] == "reanalyze"
    assert upgrade.eligibility(str(tmp_path / "nothing"))["status"] == "not_analyzed"
    # Crops deleted -> re-analyse.
    shutil.rmtree(kdir / "crop")
    (kdir / "crop").mkdir()
    assert upgrade.eligibility(str(kdir))["status"] == "reanalyze"


def test_upgrade_keeps_user_decisions(tmp_path):
    _, kdir = _build(tmp_path)
    before = pd.read_csv(kdir / "kestrel_database.csv")
    sd_before = (kdir / "kestrel_scenedata.json").read_bytes()
    stats = upgrade.upgrade_folder(str(kdir), _Models())
    assert stats["upgraded"] == 4 and stats["failed"] == 0 and stats["backup"].startswith("OLD_kestrel_database_pre-v4_")
    after = pd.read_csv(kdir / "kestrel_database.csv")

    # Scenedata (ratings, names, tags, membership) is byte-for-byte untouched.
    assert (kdir / "kestrel_scenedata.json").read_bytes() == sd_before
    # Culling marks and the primary-crop choice survive.
    assert after["culled"].fillna("").tolist() == ["reject", "", "accept", ""]
    assert after["culled_origin"].fillna("").tolist() == ["manual", "", "manual", ""]
    assert after["primary_crop_index"].tolist() == before["primary_crop_index"].tolist()
    # Every detection is kept.
    for a, b in zip(before["crops_json"], after["crops_json"]):
        assert len(json.loads(a)) == len(json.loads(b))
    assert np.allclose(after["quality_v5"], 0.912) and np.allclose(after["quality"], 0.912)
    # Scene 1 (no user tags) re-IDed; scene 2 (finalized tags) kept its species.
    assert after.loc[after.filename == "IMG_2014.CR3", "species"].item() == "Pine Siskin"
    assert after.loc[after.filename == "IMG_3067.CR3", "species"].item() == "Yellow Warbler"
    crop = json.loads(after.loc[after.filename == "IMG_3067.CR3", "crops_json"].item())[0]
    assert crop["species"] == "Yellow Warbler" and crop["quality_v5"] == pytest.approx(0.912)
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    assert meta["pipeline_major"] == config.PIPELINE_MAJOR == 4 and meta["schema_version"] == 4
    assert "quality_model" not in meta
    # One pipeline version per folder: the upgrade replaces the 2.x build stamp.
    assert meta["pipeline_version"] == config.PIPELINE_VERSION
    assert "version" not in meta and "kestrel_version" not in meta
    fu = meta["fast_upgrade"]
    assert fu["from_pipeline_major"] == 2 and fu["from_pipeline_version"] == "2.0.4" and fu["utc"]
    assert upgrade.eligibility(str(kdir))["status"] == "current"
    cov = ss.coverage(str(kdir))
    assert cov["indexed_images"] == cov["indexable_images"] == 4
    assert cov["frame_indexed_images"] == 4


def test_v3_folder_only_rescores_quality(tmp_path):
    _, kdir = _build(tmp_path)
    upgrade.upgrade_folder(str(kdir), _Models())
    # Make it look like a pipeline-3 folder: embeddings on disk, no quality_v5 scores.
    df = pd.read_csv(kdir / "kestrel_database.csv").drop(columns=["quality_v5"])
    df.to_csv(kdir / "kestrel_database.csv", index=False)
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    meta.update(pipeline_version="3.0.0", pipeline_major=3)
    meta.pop("fast_upgrade")
    (kdir / "kestrel_metadata.json").write_text(json.dumps(meta))
    assert upgrade.eligibility(str(kdir))["status"] == "upgradable"

    models = _Models()
    models.species_clf.classify_embedding = None  # species must not be re-run
    stats = upgrade.upgrade_folder(str(kdir), models)
    assert stats["upgraded"] == 4 and stats["failed"] == 0 and models.quality_clf.calls == 4
    after = pd.read_csv(kdir / "kestrel_database.csv")
    assert np.allclose(after["quality_v5"], 0.912)
    assert after.loc[after.filename == "IMG_2014.CR3", "species"].item() == "Pine Siskin"
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    assert meta["pipeline_major"] == 4 and meta["fast_upgrade"]["from_pipeline_major"] == 3


def test_gate_only_flags_in_an_upgrade(tmp_path):
    _, kdir = _build(tmp_path)
    stats = upgrade.upgrade_folder(str(kdir), _Models(gate_score=0.01))
    assert stats["flagged"] == 4
    after = pd.read_csv(kdir / "kestrel_database.csv")
    crops = [json.loads(c) for c in after["crops_json"]]
    assert all(len(c) == 1 and c[0]["gate_flagged"] is True for c in crops)


def test_upgrade_is_resumable_and_idempotent(tmp_path):
    _, kdir = _build(tmp_path)
    ev = threading.Event()

    def progress(done, total, fn):
        if done >= 2:
            ev.set()

    s1 = upgrade.upgrade_folder(str(kdir), _Models(), progress_cb=progress, cancel_event=ev)
    assert s1["canceled"] and s1["upgraded"] == 2
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    assert meta.get("pipeline_major", 0) < 4 and "fast_upgrade" not in meta  # not stamped until complete
    s2 = upgrade.upgrade_folder(str(kdir), _Models())
    assert s2["total"] == 2 and s2["upgraded"] == 2 and s2["backup"] == ""  # one backup only
    assert len([n for n in os.listdir(kdir) if n.startswith(upgrade.BACKUP_PREFIX)]) == 1
    assert upgrade.upgrade_folder(str(kdir), _Models())["total"] == 0


def test_influence_is_applied_after_an_upgrade(tmp_path, monkeypatch):
    _, kdir = _build(tmp_path)
    upgrade.upgrade_folder(str(kdir), _Models())
    off = ("none", "none")
    assert not qm.needs_apply(str(kdir), off)
    before = (kdir / "kestrel_scenedata.json").read_bytes()
    assert qm.apply_influence(str(kdir), levels=("strong", "strong"))
    df = pd.read_csv(kdir / "kestrel_database.csv")
    assert np.allclose(df["quality_v5"], 0.912)          # the raw score is never rewritten
    assert df["culled"].fillna("").tolist() == ["reject", "", "accept", ""]
    assert (kdir / "kestrel_scenedata.json").read_bytes() == before


def test_influence_is_a_noop_for_folders_without_v5(tmp_path):
    _, kdir = _build(tmp_path)
    before = (kdir / "kestrel_database.csv").read_bytes()
    assert not qm.needs_apply(str(kdir))
    assert not qm.apply_influence(str(kdir))
    assert (kdir / "kestrel_database.csv").read_bytes() == before


def test_upgrade_log_records_gpu_mode(tmp_path, monkeypatch):
    _, kdir = _build(tmp_path)
    models = _Models()
    models.use_gpu = True
    sentinel = {"ep": "OpenVINOExecutionProvider", "models": ["detector"]}
    monkeypatch.setattr("kestrel_analyzer.ml.enhanced_gpu.mode_summary", lambda: sentinel)
    log_path = tmp_path / "upgrade.jsonl"
    upgrade.upgrade_folder(str(kdir), models, log_path=str(log_path))
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ups = [e for e in events if e.get("event") == "upgrade"]
    assert len(ups) == 1
    assert ups[0]["use_gpu"] is True
    assert ups[0]["enhanced_gpu"] == sentinel
