"""js/gpu-crash-help.js: the startup dialog after repeated graphics-driver
crashes, run under Node with stubs for the bridge and the dialog (skipped
without Node)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = str(Path(__file__).resolve().parents[2] / "js" / "gpu-crash-help.js")
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [file, scenario] = process.argv.slice(1);
const sc = JSON.parse(scenario);
const log = { answers: [], urls: [], merged: [], toasts: [], asked: null };
const api = {
  get_gpu_crash_notice: async () => ({ success: true, notice: sc.notice }),
  answer_gpu_crash_notice: async (latest, choice) => { log.answers.push([latest, choice]); return { success: true }; },
  open_url: (u) => log.urls.push(u),
};
const sw = { checked: true, dispatchEvent: () => { log.switchEvent = true; } };
const ctx = vm.createContext({
  T: globalThis.T, console,
  window: { pywebview: { api } },
  document: { getElementById: (id) => id === 'analyzeUseGpu' ? sw : null },
  Event: class { constructor(t) { this.type = t; } },
  getSetting: (k) => sc.gpu,
  mergeSetting: (k, v) => log.merged.push([k, v]),
  showToast: (m) => log.toasts.push(m),
  KestrelDialog: { choose: async (id, params) => { log.asked = [id, params]; return sc.choice; } },
});
vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
(async () => {
  log.shown = await ctx.window.KestrelGpuCrashHelp.maybeShow();
  log.switchChecked = sw.checked;
  process.stdout.write(JSON.stringify(log));
})();
"""

NOTICE = {"count": 2, "vendor": "intel", "module": "igd12umd64.dll", "latest": "2026-12-12T19:40:00Z"}


def run(**scenario):
    sc = {"notice": NOTICE, "gpu": True, "choice": "cpu", **scenario}
    res = subprocess.run([NODE, "-e", _HARNESS, JS, json.dumps(sc)], capture_output=True, text=True,
                         check=True, encoding="utf-8")
    return json.loads(res.stdout)


def test_use_the_cpu_turns_the_gpu_off():
    out = run(choice="cpu")
    assert out["shown"] is True
    assert out["asked"] == ["gpuDriverCrashes", {"count": 2, "vendor": "Intel"}]
    assert out["merged"] == [["analysis_use_gpu", False]]
    assert out["switchChecked"] is False and out["switchEvent"] is True
    assert out["answers"] == [["2026-12-12T19:40:00Z", "cpu"]]
    assert out["urls"] == []


def test_open_the_guide_keeps_the_gpu():
    out = run(choice="guide")
    assert out["urls"] == ["https://projectkestrel.org/docs/gpu-crashes/"]
    assert out["merged"] == [] and out["switchChecked"] is True
    assert out["answers"] == [["2026-12-12T19:40:00Z", "guide"]]


def test_escape_counts_as_keep():
    out = run(choice="")
    assert out["answers"] == [["2026-12-12T19:40:00Z", "keep"]] and out["merged"] == []


def test_nothing_to_show():
    out = run(notice=None)
    assert out["shown"] is False and out["asked"] is None and out["answers"] == []


def test_not_shown_when_the_gpu_is_already_off():
    out = run(gpu=False)
    assert out["shown"] is False and out["asked"] is None


def test_unknown_vendor_reads_as_graphics_driver():
    out = run(notice={**NOTICE, "vendor": "directml"})
    assert out["asked"][1]["vendor"] == "graphics"
