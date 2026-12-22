"""Species names and favorites a folder sends to Perch (perch_uploader.py, js/perch-tags.js)."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from perch_uploader import (
    PerchKestrelUploader,
    clean_suggested_tags,
    export_name,
    favorite_exports,
    scene_tags_for_upload,
)

TAGS_JS = str(Path(__file__).resolve().parents[2] / "js" / "perch-tags.js")
NODE = shutil.which("node")
pytestmark = pytest.mark.unit


@pytest.fixture
def folder(tmp_path):
    kestrel = tmp_path / ".kestrel"
    (kestrel / "export").mkdir(parents=True)
    rows = [("a", 1, "1"), ("b", 1, ""), ("c", 2, "1.0"), ("d", 3, "")]
    with open(kestrel / "kestrel_database.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["filename", "scene_count", "export_path", "favorite", "crops_json"])
        for name, scene, fav in rows:
            (kestrel / "export" / f"{name}.jpg").write_bytes(b"x")
            w.writerow([f"{name}.CR3", scene, f".kestrel/export/{name}.jpg", fav, "[]"])
    scenes = {
        "1": {"user_tags": {"species": ["Osprey"], "families": [], "finalized": True}},
        "2": {"user_tags": {"species": [], "families": [], "finalized": False}},
        "3": {"user_tags": {"species": [], "families": [], "finalized": True}},
    }
    (kestrel / "kestrel_scenedata.json").write_text(json.dumps({"version": "2.0", "scenes": scenes}))
    return tmp_path


def _payload(folder, suggested):
    up = PerchKestrelUploader("https://example.invalid", None, dev_user="t")
    up.preflight(folder)
    body, _ = up._build_presign_payload(up._cached_rows, up._cached_scenedata, folder, suggested)
    return up, {s["kestrelSceneId"]: s for s in body["scenes"]}


def test_unconfirmed_scene_uploads_the_suggested_names(folder):
    suggested = {s: {"species": ["Mallard"], "families": ["Ducks"], "confidence": {"Mallard": 0.82}} for s in ("1", "2", "3")}
    _, scenes = _payload(folder, suggested)
    assert (scenes["1"]["speciesList"], scenes["1"]["userTagsFinalized"]) == (["Osprey"], True)
    assert (scenes["2"]["speciesList"], scenes["2"]["familyList"]) == (["Mallard"], ["Ducks"])
    assert scenes["2"]["userTagsFinalized"] is False
    assert scenes["2"]["tagConfidence"] == {"Mallard": 0.82}
    assert scenes["1"]["tagConfidence"] is None
    # Confirmed as having no species: a suggestion must not fill it back in.
    assert (scenes["3"]["speciesList"], scenes["3"]["userTagsFinalized"]) == (None, True)


def test_no_suggestions_leaves_an_unconfirmed_scene_unnamed(folder):
    _, scenes = _payload(folder, None)
    assert scenes["2"]["speciesList"] is None


def test_favorites_map_to_the_export_assets(folder):
    up, scenes = _payload(folder, None)
    for s in scenes.values():
        for e in s["exports"]:
            e["assetId"] = "id-" + e["filename"]
    assert favorite_exports({"scenes": list(scenes.values())}, up._cached_rows) == {
        "id-a.jpg": "a.jpg", "id-c.jpg": "c.jpg"}


def test_export_names_from_either_system():
    assert export_name(".kestrel\\export\\a_export.jpg") == export_name(".kestrel/export/a_export.jpg") == "a_export.jpg"
    assert export_name("N/A") == export_name(None) == export_name(float("nan")) == ""


def test_malformed_suggestions_are_dropped():
    assert clean_suggested_tags("x") == {}
    messy = {"species": [" Wren ", "", None], "families": 5, "confidence": {"Wren": 0.91234, "Owl": "x", "Tern": 7}}
    assert clean_suggested_tags({"1": "x", 2: messy}) == {
        "2": {"species": ["Wren"], "families": [], "confidence": {"Wren": 0.912}}}
    assert scene_tags_for_upload(None, None) == ([], [], False)


_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const row = (root, scene, species, culled) => ({ __rootPath: root, scene_count: scene, species, species_confidence: '0.8', culled });
const ctx = vm.createContext({
  window: {}, T: s => s,
  rows: [row('A', 1, 'Osprey'), row('A', 2, 'Mallard'), row('A', 2, 'Gadwall', 'reject'), row('B', 2, 'Wren')],
  _scenedata: { A: { scenes: { 1: { user_tags: { finalized: true } } } } },
  getRawCullStatus: r => r.culled || '',
  _currentSceneTagSettings: () => ({ confThreshold: 0.5, includeSecondary: false }),
  _computeSceneTagsFromRows: rs => ({ species: rs.map(r => r.species), families: [] }),
  parseSecondarySpecies: () => [{ name: 'Mallard', score: 0.9 }], parseSecondaryFamilies: () => [],
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const P = ctx.window.KestrelPerchTags;
process.stdout.write(JSON.stringify([P.suggested('A', true), P.suggested('A', false)]));
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_suggestions_cover_only_this_folders_unconfirmed_kept_photos():
    out = subprocess.run([NODE, "-e", _HARNESS, TAGS_JS], capture_output=True, text=True, check=True)
    kept, everything = json.loads(out.stdout)
    assert kept == {"2": {"species": ["Mallard"], "families": [], "confidence": {"Mallard": 0.9}}}
    assert everything == {"2": {
        "species": ["Mallard", "Gadwall"], "families": [], "confidence": {"Mallard": 0.9, "Gadwall": 0.8}}}
