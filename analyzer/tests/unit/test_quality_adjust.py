"""Head-visibility / occlusion influence on the effective quality (quality_adjust.py)."""

import json

import numpy as np
import pandas as pd
import pytest

from kestrel_analyzer import quality_adjust as qa
from kestrel_analyzer import quality_model as qm

pytestmark = pytest.mark.unit


class TestAdjust:
    def test_none_levels_leave_score_unchanged(self):
        assert qa.adjust(0.5, 0.0, 1.0, "none", "none") == 0.5

    def test_unrated_and_unknown_probabilities_pass_through(self):
        assert qa.adjust(-1.0, 0.9, 0.9, "strong", "strong") == -1.0
        assert qa.adjust(0.5, None, None, "strong", "strong") == 0.5

    def test_visible_head_raises_and_hidden_head_lowers(self):
        assert qa.adjust(0.5, 0.95, None, "moderate", "none") > 0.5
        assert qa.adjust(0.5, 0.05, None, "moderate", "none") < 0.5
        assert qa.adjust(0.5, 0.5, None, "strong", "none") == pytest.approx(0.5)

    def test_occlusion_only_lowers(self):
        assert qa.adjust(0.5, None, 0.9, "none", "moderate") < 0.5
        assert qa.adjust(0.5, None, 0.0, "none", "moderate") == pytest.approx(0.5)

    def test_shift_is_smaller_near_the_ends(self):
        mid = 0.5 - qa.adjust(0.5, 0.0, None, "moderate", "none")
        top = 0.97 - qa.adjust(0.97, 0.0, None, "moderate", "none")
        assert 0 < top < mid

    def test_stronger_level_moves_further(self):
        moves = [0.5 - qa.adjust(0.5, 0.0, None, lv, "none") for lv in ("slight", "moderate", "strong")]
        assert moves == sorted(moves) and moves[0] > 0

    def test_unknown_level_falls_back_to_default(self):
        assert qa.resolve_level("bogus") == qa.DEFAULT_INFLUENCE
        assert qa.levels_from_settings({qa.HEAD_SETTING: "strong"}) == ("strong", qa.DEFAULT_INFLUENCE)


def test_bundled_probes_load_and_give_probabilities():
    probes = qa.PoseProbes()
    emb = np.random.default_rng(0).normal(size=(4, 768)).astype(np.float32)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    ph, po = probes.probabilities(emb)
    assert ph.shape == po.shape == (4,)
    assert ((ph > 0) & (ph < 1)).all() and ((po > 0) & (po < 1)).all()


def _unit(v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def _folder(tmp_path):
    """A pipeline-3.0 folder with two photos: one whose embedding points along
    the head-visible probe (head visible) and one pointing against it."""
    from kestrel_analyzer.database import BASE_COLUMNS
    from kestrel_analyzer.ml import siglip

    kdir = tmp_path / ".kestrel"
    kdir.mkdir()
    rows = []
    for fn in ("A.JPG", "B.JPG"):
        crop = {"quality": 0.5, "quality_siglip": 0.4, "quality_legacy": 0.5, "detection_index": 0}
        row = {c: "" for c in BASE_COLUMNS}
        row.update(filename=fn, quality=0.5, quality_siglip=0.4, quality_legacy=0.5,
                   crops_json=json.dumps([crop]), primary_crop_index=0)
        rows.append(row)
    pd.DataFrame(rows, columns=BASE_COLUMNS).to_csv(kdir / "kestrel_database.csv", index=False)
    (kdir / "kestrel_metadata.json").write_text(json.dumps({"quality_model": "legacy"}))
    w = qa.shared_probes()._head[1]
    store = siglip.open_store(str(kdir))
    store.put("A.JPG", {0: _unit(w)})
    store.put("B.JPG", {0: _unit(-w)})
    return kdir


def _read(kdir):
    from kestrel_analyzer.database import read_database_csv
    return read_database_csv(str(kdir / "kestrel_database.csv")).set_index("filename")


def test_apply_moves_scores_by_head_visibility(tmp_path):
    kdir = _folder(tmp_path)
    assert qm.needs_apply(str(kdir), "legacy", ("moderate", "none"))
    assert qm.apply_quality_model(str(kdir), "legacy", levels=("moderate", "none"))
    df = _read(kdir)
    assert float(df.at["A.JPG", "quality"]) > 0.5 > float(df.at["B.JPG", "quality"])
    crop = json.loads(df.at["A.JPG", "crops_json"])[0]
    assert crop[qa.BASE_KEY] == 0.5 and crop[qa.HEAD_KEY] > 0.5 and qa.OCCLUSION_KEY in crop
    assert crop["quality"] == pytest.approx(float(df.at["A.JPG", "quality"]))
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    assert meta[qa.METADATA_KEY]["head"] == "moderate"


def test_needs_apply_tracks_settings_and_unapplied_rows(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_quality_model(str(kdir), "legacy", levels=("slight", "slight"))
    assert not qm.needs_apply(str(kdir), "legacy", ("slight", "slight"))
    assert qm.needs_apply(str(kdir), "legacy", ("strong", "slight"))
    # A row merged in later (no influence keys yet) triggers a rewrite.
    df = _read(kdir).reset_index()
    extra = df.iloc[[0]].copy()
    extra["filename"] = "C.JPG"
    extra["crops_json"] = json.dumps([{"quality": 0.5, "quality_siglip": 0.4, "quality_legacy": 0.5}])
    pd.concat([df, extra]).to_csv(kdir / "kestrel_database.csv", index=False)
    assert qm.needs_apply(str(kdir), "legacy", ("slight", "slight"))


def test_none_levels_restore_the_sharpness_score(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_quality_model(str(kdir), "legacy", levels=("strong", "strong"))
    qm.apply_quality_model(str(kdir), "legacy", levels=("none", "none"))
    df = _read(kdir)
    assert df["quality"].astype(float).tolist() == [0.5, 0.5]
