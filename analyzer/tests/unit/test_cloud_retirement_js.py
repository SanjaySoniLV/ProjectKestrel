"""js/cloud-retirement.js: what the app shows before and after Cloud Compute's last day, run under Node."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

JS = str(Path(__file__).resolve().parents[2] / "js" / "cloud-retirement.js")
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

# A tiny DOM: just the elements the module touches, recording .hidden and notes.
_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [src, stamp, call, arg] = process.argv.slice(1);
function el() {
  const hidden = { on: false }, notes = [];
  return {
    hidden, notes, firstChild: null,
    classList: { toggle: (c, on) => { hidden.on = on; } },
    querySelector: s => (s === '.cloud-retire-note' ? notes[0] || null : usage),
    insertBefore: n => notes.push(n),
  };
}
const usage = el(), column = el(), card = el(), runColumn = el(), toasts = [];
const byId = { analyzeDlgDestinationRow: { parentElement: runColumn }, analyzeDestCloud: card };
const ctx = vm.createContext({
  window: {}, T: s => s, showToast: m => toasts.push(m),
  document: { getElementById: id => byId[id] || null, querySelector: () => column, createElement: () => ({}) },
});
vm.runInContext(fs.readFileSync(src, 'utf8'), ctx);
// "2027-02-01T00:00" has no zone, so it is read as this computer's local time.
const now = new Date(stamp), R = ctx.window.KestrelCloudRetirement;
const run = () => (call === 'applyToAccount' ? R[call](Number(arg), now) : R[call](now));
run();
const result = run();
process.stdout.write(JSON.stringify({
  result: result ?? null, toasts: toasts.length,
  runHidden: runColumn.hidden.on, cardNotes: card.notes.length,
  columnHidden: column.hidden.on, usageHidden: usage.hidden.on, usageNotes: usage.notes.length,
}));
"""

LAST_MINUTE = "2027-01-31T23:59"
CLOSED = "2027-02-01T00:00"


def _run(stamp, call, arg="0", tz="America/Chicago"):
    out = subprocess.run([NODE, "-e", _HARNESS, JS, stamp, call, arg], capture_output=True, text=True,
                         check=True, encoding="utf-8", env={**os.environ, "TZ": tz})
    return json.loads(out.stdout)


@pytest.mark.parametrize("tz", ["America/Chicago", "Asia/Tokyo", "UTC"])
def test_closes_at_local_midnight_after_january_31(tz):
    assert _run(LAST_MINUTE, "isOver", tz=tz)["result"] is False
    assert _run(CLOSED, "isOver", tz=tz)["result"] is True


def test_analyze_dialog_shows_one_note_then_hides_the_choice():
    before = _run(LAST_MINUTE, "applyToAnalyze")
    assert (before["result"], before["runHidden"], before["cardNotes"]) == (False, False, 1)
    after = _run(CLOSED, "applyToAnalyze")
    assert (after["result"], after["runHidden"]) == (True, True)


def test_start_is_blocked_only_after_the_last_day():
    before = _run(LAST_MINUTE, "blockStart")
    assert (before["result"], before["toasts"]) == (False, 0)
    after = _run(CLOSED, "blockStart")
    assert after["result"] is True and after["toasts"] > 0


def test_account_panel_keeps_results_that_can_still_be_downloaded():
    before = _run(LAST_MINUTE, "applyToAccount")
    assert (before["columnHidden"], before["usageHidden"], before["usageNotes"]) == (False, False, 1)
    nothing_left = _run(CLOSED, "applyToAccount", "0")
    assert nothing_left["columnHidden"] is True
    results_left = _run(CLOSED, "applyToAccount", "2")
    assert (results_left["columnHidden"], results_left["usageHidden"]) == (False, True)
