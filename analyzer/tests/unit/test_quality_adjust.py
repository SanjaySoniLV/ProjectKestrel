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
    """A pipeline-4 folder with two photos: one whose embedding points along
    the head-visible probe (head visible) and one pointing against it."""
    from kestrel_analyzer.database import BASE_COLUMNS
    from kestrel_analyzer.ml import siglip

    kdir = tmp_path / ".kestrel"
    kdir.mkdir()
    rows = []
    for fn in ("A.JPG", "B.JPG"):
        crop = {"quality": 0.5, "quality_v5": 0.5, "detection_index": 0}
        row = {c: "" for c in BASE_COLUMNS}
        row.update(filename=fn, quality=0.5, quality_v5=0.5,
                   crops_json=json.dumps([crop]), primary_crop_index=0)
        rows.append(row)
    pd.DataFrame(rows, columns=BASE_COLUMNS).to_csv(kdir / "kestrel_database.csv", index=False)
    (kdir / "kestrel_metadata.json").write_text(json.dumps({"pipeline_version": "4.0.0"}))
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
    assert qm.needs_apply(str(kdir), ("moderate", "none"))
    assert qm.apply_influence(str(kdir), levels=("moderate", "none"))
    df = _read(kdir)
    assert float(df.at["A.JPG", "quality"]) > 0.5 > float(df.at["B.JPG", "quality"])
    crop = json.loads(df.at["A.JPG", "crops_json"])[0]
    assert crop[qa.BASE_KEY] == 0.5 and crop[qa.HEAD_KEY] > 0.5 and qa.OCCLUSION_KEY in crop
    assert crop["quality"] == pytest.approx(float(df.at["A.JPG", "quality"]))
    meta = json.loads((kdir / "kestrel_metadata.json").read_text())
    assert meta[qa.METADATA_KEY]["head"] == "moderate"


def test_changing_the_influence_keeps_favorites(tmp_path):
    """Re-scoring rewrites the CSV through pandas; a favorite ("1") must come
    back as "1", not the float "1.0" the UI does not read as a favorite."""
    kdir = _folder(tmp_path)
    csv = kdir / "kestrel_database.csv"
    df = pd.read_csv(csv, dtype=str, keep_default_na=False)
    df["favorite"] = ["1", ""]
    df.to_csv(csv, index=False)
    qm.apply_influence(str(kdir), levels=("slight", "slight"))
    assert qm.apply_influence(str(kdir), levels=("strong", "moderate"))
    raw = pd.read_csv(csv, dtype=str, keep_default_na=False).set_index("filename")
    assert raw.at["A.JPG", "favorite"] == "1"
    assert raw.at["B.JPG", "favorite"] == ""


def test_needs_apply_tracks_settings_and_unapplied_rows(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_influence(str(kdir), levels=("slight", "slight"))
    assert not qm.needs_apply(str(kdir), ("slight", "slight"))
    assert qm.needs_apply(str(kdir), ("strong", "slight"))
    # A row merged in later (no influence keys yet) triggers a rewrite.
    df = _read(kdir).reset_index()
    extra = df.iloc[[0]].copy()
    extra["filename"] = "C.JPG"
    extra["crops_json"] = json.dumps([{"quality": 0.5, "quality_v5": 0.5}])
    pd.concat([df, extra]).to_csv(kdir / "kestrel_database.csv", index=False)
    assert qm.needs_apply(str(kdir), ("slight", "slight"))


def test_none_levels_restore_the_sharpness_score(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_influence(str(kdir), levels=("strong", "strong"))
    qm.apply_influence(str(kdir), levels=("none", "none"))
    df = _read(kdir)
    assert df["quality"].astype(float).tolist() == [0.5, 0.5]


def test_new_probe_version_rescores_applied_folders(tmp_path):
    kdir = _folder(tmp_path)
    qm.apply_influence(str(kdir), levels=("slight", "slight"))
    meta_path = kdir / "kestrel_metadata.json"
    meta = json.loads(meta_path.read_text())
    meta[qa.METADATA_KEY]["probes"] = qa.shared_probes().version - 1
    meta_path.write_text(json.dumps(meta))
    assert qm.needs_apply(str(kdir), ("slight", "slight"))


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


def _influence_dom(body: str):
    """Run quality-influence.js against a tiny DOM and return the JSON it prints."""
    script = (
        "global.window = {};"
        "global.T = (s, vars) => String(s).replace(/\\{(\\w+)\\}/g, (_, k) =>"
        "  (vars && Object.prototype.hasOwnProperty.call(vars, k) && vars[k] != null) ? String(vars[k]) : '');"
        "function el(tag) {"
        "  return { tag, className: '', textContent: '', title: '', type: '', dataset: {}, children: [], attrs: {}, listeners: {},"
        "    setAttribute(k, v) { this.attrs[k] = String(v); },"
        "    getAttribute(k) { return this.attrs[k] || ''; },"
        "    replaceChildren(...kids) { this.children = kids; },"
        "    append(...kids) { this.children.push(...kids); },"
        "    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },"
        "    click() { for (const fn of this.listeners.click || []) fn({ stopPropagation() {} }); },"
        "  };"
        "}"
        "global.document = { getElementById: () => null, createElement: el };"
        "global.getSetting = (k, d) => d;"
        "global.fmt3 = (v) => { const n = Number(v); return Number.isFinite(n) && n >= 0 ? n.toFixed(3) : '\\u2014'; };"
        "const opened = [];"
        "global.showSettings = (s) => { opened.push(s); };"
        f"eval(require('fs').readFileSync({json.dumps(str(_INFLUENCE_JS))}, 'utf8'));"
        "const QI = window.KestrelQualityInfluence;"
        f"const out = (() => {{ {body} }})();"
        "out.opened = opened;"
        "console.log(JSON.stringify(out));"
    )
    # Node prints UTF-8. The default Windows text encoding would turn the minus glyph into mojibake.
    return json.loads(subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_scene_quality_chips_share_one_slot_and_keep_the_tooltip():
    """0, 1 and 2 factors render the same two-slot row. Each chip shows the
    short label for its factor variant; the full sentence, the sharpness
    score and the exact change stay in the tooltip, and a click still opens
    Star ratings."""
    out = _influence_dom(
        "function view(crop, q) {"
        "  const host = document.createElement('div');"
        "  QI.renderSceneQuality(host, crop, q);"
        "  const score = host.children[0] || { className: '', textContent: '', title: '' };"
        "  const box = host.children[1] || { className: '', children: [] };"
        "  return { slots: host.children.map(c => c.className),"
        "    score: score.textContent, scoreTitle: score.title,"
        "    chips: box.children.map(c => ({ cls: c.className, n: c.children.length,"
        "      sign: c.children[0] ? c.children[0].textContent : '',"
        "      label: c.children[1] ? c.children[1].textContent : '',"
        "      title: c.title, aria: c.getAttribute('aria-label'), factor: c.dataset.factor })) };"
        "}"
        "const oneCrop = { quality_base: 0.5, head_visible: 0.9, occluded: 0.05 };"
        "const twoCrop = { quality_base: 0.42, head_visible: 0.4, occluded: 0.8 };"
        "const two = view(twoCrop, 0.191);"
        "const host = document.createElement('div');"
        "QI.renderSceneQuality(host, twoCrop, 0.191);"
        "host.children[1].children[0].click();"
        "const b = QI.breakdown(twoCrop);"
        "return { zero: view({}, 0.5), one: view(oneCrop, 0.62), two,"
        "  oneDelta: QI.breakdown(oneCrop).head.delta, headDelta: b.head.delta, occDelta: b.occ.delta };"
    )
    slots = ["qi-score", "qi-factors"]
    assert out["zero"]["slots"] == slots
    assert out["one"]["slots"] == slots
    assert out["two"]["slots"] == slots
    assert out["zero"]["chips"] == []
    assert out["zero"]["score"] == "Quality 0.500"
    assert out["zero"]["scoreTitle"] == ""
    assert out["one"]["scoreTitle"] == "Sharpness 0.500"
    head, occ = out["one"]["chips"][0], out["two"]["chips"]
    assert head["sign"] == "+" and head["factor"] == "head" and head["n"] == 2
    assert head["label"] == "Head visible"
    assert "Head and face seem clearly visible" in head["title"]
    assert head["cls"].endswith("is-plus")
    assert f"{abs(out['oneDelta']):.3f}" in head["title"]
    assert "Sharpness 0.500" in head["title"] and head["title"] == head["aria"]
    assert occ[0]["sign"] == "~" and occ[0]["label"] == "Head hidden"
    assert "Head and face seem hidden" in occ[0]["title"]
    assert occ[1]["sign"] == "−" and occ[1]["factor"] == "occ" and occ[1]["n"] == 2
    assert occ[1]["label"] == "Leaves in front"
    assert "Leaves or branches seem to cover the bird" in occ[1]["title"]
    for chip, delta, sharp in (
        (occ[0], out["headDelta"], "Sharpness 0.420"),
        (occ[1], out["occDelta"], "Sharpness 0.420"),
    ):
        assert f"{abs(delta):.3f}" in chip["title"]
        assert sharp in chip["title"]
        assert "Click to change how much this counts" in chip["title"]
        assert chip["title"] == chip["aria"]
        assert "qf" not in chip["cls"]
    assert out["opened"] == ["ratings"]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_influence_reload_shows_the_open_photo_again_from_the_new_rows():
    """Saving a new influence reloads every row; the open scene viewer must show
    the same photo again from the reloaded rows, not keep the old score."""
    script = (
        "global.window = {}; global.T = s => s;"
        "global.document = { getElementById: () => null };"
        "global.getSetting = (k, d) => d;"
        f"eval(require('fs').readFileSync({json.dumps(str(_INFLUENCE_JS))}, 'utf8'));"
        "const QI = window.KestrelQualityInfluence;"
        "async function run(open, split) {"
        "  const calls = [];"
        "  global.sceneDlg = { open };"
        "  global._splitMode = split;"
        "  global._currentScene = { id: '0:3', images: [{ filename: 'a' }, { filename: 'b', quality: 0.5 }] };"
        "  global.currentImageIndex = 1;"
        "  global._resortAndFocusSceneImage = async (row, overlay) => { calls.push(['focus', row.filename, overlay]); };"
        "  await QI.reloadKeepingSceneViewer(async () => {"
        "    calls.push(['reload']);"
        "    global._currentScene = { id: '0:3', images: [{ filename: 'b', quality: 0.7 }, { filename: 'a' }] };"
        "  });"
        "  return calls;"
        "}"
        "(async () => console.log(JSON.stringify({"
        "  open: await run(true, false), closed: await run(false, false), split: await run(true, true),"
        "})))();"
    )
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["open"] == [["reload"], ["focus", "b", False]]
    assert out["closed"] == [["reload"]]
    assert out["split"] == [["reload"]]
