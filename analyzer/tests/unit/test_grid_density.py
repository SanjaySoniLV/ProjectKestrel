"""Scene grid layout density (js/grid-density.js) and its settings sanitizer.

The JS module runs under node with small DOM and settings stubs, matching the
repo's other frontend tests.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import pytest

import settings_utils

pytestmark = pytest.mark.unit

_ANALYZER_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_JS = os.path.join(_ANALYZER_DIR, "js", "grid-density.js")
_NODE = shutil.which("node")

_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    function classList() {
      const set = new Set();
      return { set, toggle: (c, on) => { if (on) set.add(c); else set.delete(c); }, contains: (c) => set.has(c) };
    }
    function button(value) {
      return { dataset: { value }, classList: classList(), attrs: {},
               setAttribute(k, v) { this.attrs[k] = v; }, closest() { return this; } };
    }
    const buttons = [button('relaxed'), button('compact')];
    let onClick = null;
    const seg = { querySelectorAll: () => buttons, addEventListener: (t, f) => { onClick = f; } };
    const grid = { classList: classList() };
    global.window = global;
    global.document = { getElementById: (id) => ({ sceneGrid: grid, gridDensitySeg: seg })[id] || null };
    global.__settings = JSON.parse(process.argv[2]);
    global.__merged = [];
    global.getSetting = (k, d) => (k in __settings ? __settings[k] : d);
    global.mergeSetting = (k, v) => { __settings[k] = v; __merged.push([k, v]); };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const state = () => ({
      grid: [...grid.classList.set].sort(),
      on: buttons.filter((b) => b.classList.contains('on')).map((b) => b.dataset.value),
      pressed: buttons.map((b) => b.attrs['aria-pressed']),
    });
    const out = { initial: state() };
    onClick({ target: buttons[1] });
    out.afterClick = state();
    out.merged = __merged;
    out.unknown = KestrelGridDensity.normalize('tiny');
    console.log(JSON.stringify(out));
    """
)


def _run(settings: dict) -> dict:
    proc = subprocess.run(
        [_NODE, "-e", _HARNESS, _JS, json.dumps(settings)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(proc.stdout)


@pytest.mark.skipif(_NODE is None, reason="node not installed")
def test_default_is_relaxed_and_click_switches_and_saves():
    out = _run({})
    assert out["initial"]["grid"] == ["density-relaxed"]
    assert out["initial"]["on"] == ["relaxed"]
    assert out["afterClick"]["grid"] == ["density-compact"]
    assert out["afterClick"]["on"] == ["compact"]
    assert out["afterClick"]["pressed"] == ["false", "true"]
    assert out["merged"] == [["gridDensity", "compact"]]
    assert out["unknown"] == "relaxed"


@pytest.mark.skipif(_NODE is None, reason="node not installed")
def test_saved_choice_is_applied_and_bad_value_falls_back():
    assert _run({"gridDensity": "compact"})["initial"]["grid"] == ["density-compact"]
    assert _run({"gridDensity": "huge"})["initial"]["grid"] == ["density-relaxed"]


@pytest.mark.parametrize(
    "value, expected",
    [("compact", "compact"), ("relaxed", "relaxed"), ("COMPACT", "compact"),
     ("dense", "relaxed"), (3, "relaxed"), (None, "relaxed")],
)
def test_sanitizer_allowlists_grid_density(value, expected):
    out = settings_utils._sanitize_settings_payload({"gridDensity": value})
    assert out["gridDensity"] == expected


def test_sanitizer_leaves_grid_density_out_when_absent():
    assert "gridDensity" not in settings_utils._sanitize_settings_payload({})
