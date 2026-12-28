"""Which species name a scene (``_computeSceneTagsFromRows`` in crop-data.js), run through Node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[2] / "js"
NODE = shutil.which("node")
pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [speciesJs, cropJs, payload] = process.argv.slice(1);
const ctx = vm.createContext({
  console, _folderSettings: {}, rootPath: '/photos',
  parseNumber: (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : -1; },
  el: () => ({ value: '0.75' }), getSetting: () => true,
  document: { getElementById: () => null },
});
vm.runInContext(fs.readFileSync(speciesJs, 'utf8'), ctx);
vm.runInContext(fs.readFileSync(cropJs, 'utf8'), ctx);
Object.assign(ctx, JSON.parse(payload));
const out = vm.runInContext(`(() => {
  if (typeof entry !== 'undefined') {
    _pruneFinalizedSceneTagsAfterRemoval(entry, remaining, removed);
    return entry.user_tags;
  }
  return _computeSceneTagsFromRows(photos, 0.75, multi, true);
})()`, ctx);
console.log(JSON.stringify(out));
"""


def _run(**payload):
    r = subprocess.run([NODE, "-e", _HARNESS, str(JS / "species.js"), str(JS / "crop-data.js"), json.dumps(payload)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _photo(*birds):
    """One photo. ``birds`` are (species, score); the first is the main bird."""
    names, scores = json.dumps([b[0] for b in birds]), json.dumps([b[1] for b in birds])
    fams = json.dumps([b[0] + " family" for b in birds])
    return {
        "species": birds[0][0], "species_confidence": birds[0][1],
        "family": birds[0][0] + " family", "family_confidence": birds[0][1],
        "secondary_species_list": names, "secondary_species_scores": scores,
        "secondary_family_list": fams, "secondary_family_scores": scores,
    }


def _names(*photos, multi=True):
    out = _run(photos=list(photos), multi=multi)
    assert out["families"] == [s + " family" for s in out["species"]]
    return out["species"]


COOT = ("American Coot", 0.95)


def test_other_bird_seen_in_one_photo_does_not_name_the_scene():
    assert _names(_photo(COOT, ("White Ibis", 0.89)), _photo(COOT)) == ["American Coot"]


def test_two_crops_in_the_same_photo_count_once():
    assert _names(_photo(COOT, ("White Ibis", 0.8), ("White Ibis", 0.85)), _photo(COOT)) == ["American Coot"]


def test_other_bird_seen_in_two_photos_names_the_scene():
    duck = ("Ruddy Duck", 0.76)
    assert _names(_photo(COOT, duck), _photo(COOT, duck)) == ["American Coot", "Ruddy Duck"]


def test_a_photo_below_the_threshold_is_not_support():
    assert _names(_photo(COOT, ("Ruddy Duck", 0.8)), _photo(COOT, ("Ruddy Duck", 0.74))) == ["American Coot"]


def test_one_very_confident_view_is_enough():
    assert _names(_photo(COOT, ("Bufflehead", 0.9)), _photo(COOT)) == ["American Coot", "Bufflehead"]


def test_main_bird_still_needs_only_one_photo():
    assert _names(_photo(("Ruddy Duck", 0.76)), _photo(COOT)) == ["American Coot", "Ruddy Duck"]


def test_multi_subject_off_uses_main_birds_only():
    duck = ("Bufflehead", 0.99)
    assert _names(_photo(COOT, duck), _photo(COOT, duck), multi=False) == ["American Coot"]


def test_split_keeps_a_confirmed_name_that_one_remaining_photo_supports():
    duck = ("Ruddy Duck", 0.8)
    entry = {"user_tags": {"finalized": True, "species": ["American Coot", "Ruddy Duck"], "families": []}}
    tags = _run(entry=entry, remaining=[_photo(COOT, duck)], removed=[_photo(COOT, duck), _photo(COOT, duck)])
    assert tags["species"] == ["American Coot", "Ruddy Duck"]
