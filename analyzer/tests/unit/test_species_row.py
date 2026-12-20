"""js/species-row.js: which species chips a scene shows and whether it still needs a look."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROW_JS = str(Path(__file__).resolve().parents[2] / "js" / "species-row.js")
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

# Minimal stand-ins for the scene-dialog globals the module reads. Computed
# scene tags are every species at or above 0.5 confidence.
_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const T = s => s;
const ctx = vm.createContext({
  window: {}, T, document: {},
  getRowCropRecords: r => r.crops,
  rowHasOnlyHiddenCrops: () => false,
  isHiddenWildlifeLabel: () => false,
  _isMeaningfulSpeciesLabel: s => !!s && s !== 'Unknown',
  _currentSceneTagSettings: () => ({ confThreshold: 0.5, includeSecondary: true }),
  _computeSceneTagsFromRows: rows => ({
    species: [...new Set(rows.flatMap(r => r.crops).filter(c => c.species_confidence >= 0.5 && c.species !== 'Unknown').map(c => c.species))],
    families: [],
  }),
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const R = ctx.window.KestrelSpeciesRow;
const cases = JSON.parse(process.argv[2]);
process.stdout.write(JSON.stringify(cases.map(([rows, entry]) => ({
  chips: R.chipsFor(rows, entry).chips.map(c => [c.name, c.conf, c.crops.length]),
  needs: R.needsCheck(rows, entry),
  band: R.sceneBand(rows, entry),
  label: R.sceneLabel(rows, entry),
}))));
"""


def _run(*cases):
    out = subprocess.run([NODE, "-e", _HARNESS, ROW_JS, json.dumps(cases)],
                         capture_output=True, text=True, check=True, encoding="utf-8")
    return json.loads(out.stdout)


def _row(fn, *crops):
    return {"filename": fn, "crops": [
        {"species": s, "species_confidence": c, "crop_index": i} for i, (s, c) in enumerate(crops)]}


def test_one_chip_per_species_sorted_by_confidence():
    rows = [_row("a.jpg", ("Mallard", 0.92), ("Gadwall", 0.61)), _row("b.jpg", ("Mallard", 0.85))]
    (got,) = _run([rows, None])
    assert got["chips"] == [["Mallard", 0.92, 2], ["Gadwall", 0.61, 1]]
    assert got["needs"] is True  # Gadwall is below the high band
    assert got["band"] == "mid"


def test_all_high_confidence_scene_needs_no_check():
    (got,) = _run([[_row("a.jpg", ("Mallard", 0.95))], None])
    assert got["needs"] is False and got["band"] == "high"


def test_confirmed_scene_shows_its_saved_species_and_needs_no_check():
    rows = [_row("a.jpg", ("Mallard", 0.4))]
    entry = {"user_tags": {"finalized": True, "species": ["American Black Duck", "Mallard"]}}
    (got,) = _run([rows, entry])
    assert got["chips"] == [["Mallard", 0.4, 1], ["American Black Duck", None, 0]]
    assert got["needs"] is False and got["band"] == "high"


def test_scene_without_species_needs_a_look():
    (got,) = _run([[_row("a.jpg", ("Unknown", 0.9))], None])
    assert got["chips"] == [] and got["needs"] is True and got["band"] == "none"


def test_scene_label_follows_the_chips_not_a_low_confidence_guess():
    # One photo guessed below the tag threshold: the header shows no chip, so
    # Cull mode's By species group must not be named after that guess either.
    low = [_row("a.jpg", ("Calliope Hummingbird", 0.43)), _row("b.jpg", ("Unknown", 0.9))]
    normal = [_row("a.jpg", ("Mallard", 0.92), ("Gadwall", 0.61))]
    confirmed = [[_row("a.jpg", ("Mallard", 0.4))],
                 {"user_tags": {"finalized": True, "species": ["American Black Duck", "Mallard"]}}]
    got = _run([low, None], [normal, None], confirmed)
    assert [g["label"] for g in got] == ["", "Mallard", "American Black Duck"]


_KEY_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const ctx = vm.createContext({ window: {}, T: s => s, document: {} });
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const R = ctx.window.KestrelSpeciesRow;
const cases = JSON.parse(process.argv[2]);
process.stdout.write(JSON.stringify(cases.map(c => R.pickerKey(...c))));
"""


def test_picker_keys_remove_and_switch_only_from_an_empty_box():
    names = ["Mallard", "Gadwall", "Wood Duck"]
    cases = [
        ["Delete", False, names, "Gadwall"],
        ["ArrowRight", False, names, "Gadwall"],
        ["ArrowLeft", False, names, "Mallard"],      # wraps to the last chip
        ["ArrowRight", False, names, "Wood Duck"],   # wraps to the first chip
        ["Delete", True, names, "Gadwall"],          # typing: Delete edits the text
        ["ArrowLeft", True, names, "Gadwall"],       # typing: arrows move the caret
        ["ArrowRight", False, ["Mallard"], "Mallard"],  # nothing to switch to
        ["Delete", False, [], None],                 # Add species: no chip to remove
        ["Backspace", False, names, "Gadwall"],      # never removes
    ]
    out = subprocess.run([NODE, "-e", _KEY_HARNESS, ROW_JS, json.dumps(cases)],
                         capture_output=True, text=True, check=True, encoding="utf-8")
    assert json.loads(out.stdout) == [
        {"remove": True}, {"switchTo": "Wood Duck"}, {"switchTo": "Wood Duck"}, {"switchTo": "Mallard"},
        None, None, None, None, None,
    ]
