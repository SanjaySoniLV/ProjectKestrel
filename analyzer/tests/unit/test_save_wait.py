"""Pending edits are saved before the Perch dialog reads the folder (js/save-wait.js),
and an edit made during a save is not forgotten (saveCsv in js/scene-dialog.js).
Runs the real functions in Node (skipped without it).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

_HARNESS = r"""
const vm = require('vm'), fs = require('fs'), path = require('path');
const [root, scenario] = process.argv.slice(1);
const read = (f) => fs.readFileSync(path.join(root, 'js', f), 'utf8');
const cut = (src, from, to) => { const i = src.indexOf(from), j = src.indexOf(to, i); if (i < 0 || j < 0) throw new Error('not found: ' + from); return src.slice(i, j); };

const log = { writes: [], dialogs: 0, open: 0, asked: 0, toasts: 0 };
const opts = JSON.parse(scenario);
const node = () => ({ setAttribute() {}, addEventListener() {}, append() {}, remove() {},
  showModal() { log.dialogs++; log.open++; }, close() { log.open--; } });
const T = (s) => s; T.n = (n, one, other) => other;
const ctx = vm.createContext({
  T, console: { warn() {} }, setTimeout, clearTimeout, header: ['filename', 'culled'],
  rows: [{ filename: 'a.CR3', culled: '', __rootPath: 'R' }], rootPath: 'R',
  _autoSaveTimer: null, el: () => null, ensureSceneNameColumn() {}, ensureRatingColumns() {}, takeSnapshot() { ctx.clean(); },
  _normalizeScenedataForSave: () => ({}), setStatus() {}, showToast() { log.toasts++; },
  getSetting: (k, d) => (k === 'auto_save_enabled' ? opts.autoSave !== false : d),
  showCullingAssistantPrompt: async () => { log.asked++; return opts.answer; },
  document: { getElementById: () => null, createElement: node, body: { append() {} } },
  window: { pywebview: { api: {
    write_kestrel_csv: async (_r, text) => {
      log.writes.push(text.split('\r\n')[1].split(',')[1]);
      if (opts.slow) await new Promise((r) => setTimeout(r, 350));
      if (opts.editDuringSave && log.writes.length === 1) vm.runInContext("rows[0].culled = 'reject'; edit();", ctx);
      return { success: !opts.fail };
    },
    write_kestrel_scenedata: async () => ({ success: true }),
  } } },
});
const state = read('state.js'), scene = read('scene-dialog.js');
vm.runInContext(cut(state, 'let dirty = false;', 'let _cleanSnapshot')
  + cut(scene, 'function csvEscape(', '// Warn user on unsaved changes')
  + "function edit() { _addDirtyRoot('R'); _setDirtyUi(true); } function clean() { _clearDirtyRoots(); }", ctx);
vm.runInContext(read('save-wait.js'), ctx);
(async () => {
  vm.runInContext("rows[0].culled = 'accept'; edit();", ctx);
  if (opts.saveOnly) await vm.runInContext('saveCsv()', ctx);
  else log.result = await ctx.window.KestrelSave.finish();
  log.dirty = vm.runInContext('dirty', ctx);
  process.stdout.write(JSON.stringify(log));
})();
"""


def _run(**scenario):
    out = subprocess.run([NODE, "-e", _HARNESS, str(ANALYZER), json.dumps(scenario)],
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_auto_save_finishes_without_asking():
    r = _run()
    assert r["result"] is True and r["asked"] == 0 and r["writes"] == ["accept"] and not r["dirty"]
    assert r["dialogs"] == 0   # too quick to be worth a dialog


def test_a_slow_save_says_so_and_closes_its_dialog():
    r = _run(slow=True)
    assert r["result"] is True and r["dialogs"] == 1 and r["open"] == 0


def test_a_failed_save_stops_and_tells_the_person():
    r = _run(fail=True)
    assert r["result"] is False and r["toasts"] == 1 and r["dirty"]


def test_with_auto_save_off_the_person_chooses():
    assert _run(autoSave=False, answer="cancel")["result"] is False
    skipped = _run(autoSave=False, answer="dontsave")
    assert skipped["result"] is True and skipped["writes"] == []
    assert _run(autoSave=False, answer="save")["writes"] == ["accept"]


def test_an_edit_made_during_a_save_stays_unsaved_until_its_own_save():
    assert _run(saveOnly=True, editDuringSave=True)["dirty"] is True
    r = _run(editDuringSave=True)
    assert r["writes"] == ["accept", "reject"] and not r["dirty"]
