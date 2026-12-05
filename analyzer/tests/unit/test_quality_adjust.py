"""Head-visibility / occlusion influence on the effective quality (quality_adjust.py)."""

import json
import shutil
import subprocess
from pathlib import Path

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


def test_new_probe_version_rescores_applied_folders(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_quality_model(str(kdir), "legacy", levels=("slight", "slight"))
    meta_path = kdir / "kestrel_metadata.json"
    meta = json.loads(meta_path.read_text())
    meta[qa.METADATA_KEY]["probes"] = qa.shared_probes().version - 1
    meta_path.write_text(json.dumps(meta))
    assert qm.needs_apply(str(kdir), "legacy", ("slight", "slight"))


_INFLUENCE_JS = Path(__file__).resolve().parents[2] / "js" / "quality-influence.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_viewer_breakdown_adds_up_to_the_python_adjustment():
    """The scene viewer splits the change between head and occlusion with a JS
    copy of adjust(); its parts must sum to what Python stored."""
    base, ph, po = 0.42, 0.2, 0.7
    script = (
        "global.document = { getElementById: () => null };"
        "global.window = {}; global.T = s => s;"
        "global.getSetting = (k, d) => ({quality_head_influence: 'moderate', quality_occlusion_influence: 'strong'})[k] ?? d;"
        f"eval(require('fs').readFileSync({json.dumps(str(_INFLUENCE_JS))}, 'utf8'));"
        f"const b = window.KestrelQualityInfluence.breakdown({{quality_base: {base}, head_visible: {ph}, occluded: {po}}});"
        "console.log(JSON.stringify(b));"
    )
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    want = qa.adjust(base, ph, po, "moderate", "strong")
    assert out["head"]["delta"] < 0 and out["occ"]["delta"] < 0
    assert base + out["head"]["delta"] + out["occ"]["delta"] == pytest.approx(want, abs=1e-6)
    assert out["head"]["delta"] == pytest.approx(qa.adjust(base, ph, None, "moderate", "none") - base, abs=1e-6)


def test_analysis_applies_the_influence_to_each_new_crop():
    """Crops scored during analysis carry the influence keys and adjusted score
    straight away, so the viewer shows them before the run finishes."""
    item = {"siglip_embedding": _unit(qa.shared_probes()._head[1])}
    q = qa.apply_to_item(item, 0.5, ("moderate", "none"))
    assert q > 0.5 and item[qa.BASE_KEY] == 0.5 and item[qa.HEAD_KEY] > 0.5
    assert set(qa.fields(item)) == {qa.BASE_KEY, qa.HEAD_KEY, qa.OCCLUSION_KEY}

    bare = {}
    assert qa.apply_to_item(bare, 0.5, ("strong", "strong")) == 0.5
    assert bare[qa.HEAD_KEY] is None and bare[qa.OCCLUSION_KEY] is None


def _influence_js(body: str):
    script = (
        "global.document = { getElementById: () => null };"
        "global.window = {}; global.T = s => s;"
        "global.getSetting = (k, d) => d;"
        "global.getRowCropRecords = r => JSON.parse(r.crops_json);"
        "global.getRowPrimaryCropIndex = r => Number(r.primary_crop_index);"
        f"eval(require('fs').readFileSync({json.dumps(str(_INFLUENCE_JS))}, 'utf8'));"
        "const QI = window.KestrelQualityInfluence;"
        f"console.log(JSON.stringify((() => {{ {body} }})()));"
    )
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_factor_rows_are_signed_only_when_kestrel_is_sure():
    """+ / − when the probe is past the cut-offs, ~ in between; a bird that is
    clearly not covered gets no occlusion row."""
    out = _influence_js(
        "const f = (h, o) => QI.factors(QI.breakdown({quality_base: 0.5, head_visible: h, occluded: o}))"
        "  .map(x => x.key + x.sign);"
        "return [f(0.9, 0.1), f(0.1, 0.8), f(0.5, 0.4)];"
    )
    assert out == [["head+"], ["head-", "occ-"], ["head~", "occ~"]]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_cull_pass_influence_rescores_the_primary_crop_like_python():
    """Cull mode's sliders rescore each photo from its primary crop's sharpness
    score with any influence, matching quality_adjust.adjust at the levels."""
    crops = [{"quality_base": 0.9, "head_visible": 0.9, "occluded": 0.0},
             {"quality_base": 0.42, "head_visible": 0.2, "occluded": 0.7}]
    row = {"quality": 0.4, "primary_crop_index": "1", "crops_json": json.dumps(crops)}
    out = _influence_js(
        f"const row = {json.dumps(row)};"
        "return [QI.rowQualityWith(row, 0.8, 1.6), QI.rowQualityWith(row, 0, 0),"
        "        QI.rowQualityWith({quality: 0.3, primary_crop_index: '0', crops_json: '[{}]'}, 1.6, 1.6)];"
    )
    assert out[0] == pytest.approx(qa.adjust(0.42, 0.2, 0.7, "moderate", "strong"), abs=1e-6)
    assert out[1] == pytest.approx(0.42)
    assert out[2] == pytest.approx(0.3)  # no influence data: the stored Quality
