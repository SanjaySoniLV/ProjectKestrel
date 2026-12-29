"""js/greeting.js: which start screen greetings can appear when, run under Node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = str(Path(__file__).resolve().parents[2] / "js" / "greeting.js")
NODE = shutil.which("node")

pytestmark = [pytest.mark.unit, pytest.mark.skipif(NODE is None, reason="node not installed")]

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const [src, input] = process.argv.slice(1);
const { cases, settings, mode } = JSON.parse(input);
const classes = new Set();
const heading = {
  textContent: 'Welcome', classList: { add: c => classes.add(c), remove: c => classes.delete(c) },
};
const api = { get_settings: async () => {
  if (mode === 'broken') throw new Error('bridge');
  return { settings };
} };
const window = { pywebview: { api } };
const ctx = vm.createContext({
  window, T: s => s, console: { warn() {} },
  setTimeout: (fn, ms, arg) => setTimeout(fn, ms / 100, arg),
  waitForPywebview: () => (mode === 'silent' ? new Promise(() => {}) : Promise.resolve()),
  document: { getElementById: () => heading },
});
vm.runInContext(fs.readFileSync(src, 'utf8'), ctx);
const during = classes.has('is-choosing'), G = window.KestrelGreeting;
setTimeout(() => process.stdout.write(JSON.stringify({
  choices: cases.map(([stamp, zone]) => G.choices(new Date(stamp), zone)),
  picks: [0, 0.9999].map(r => G.pick(settings, new Date('2027-01-10T12:00'), 'America/Chicago', r)),
  during, after: classes.has('is-choosing'), text: heading.textContent,
})), 100);
"""

USED = {"folder_recents": ["/photos/a"]}
SPRING = "Enjoying spring migration?"
FALL = "Enjoying fall migration?"


def _run(cases=(), settings=USED, mode="ok"):
    payload = json.dumps({"cases": list(cases), "settings": settings, "mode": mode})
    out = subprocess.run([NODE, "-e", _HARNESS, JS, payload], capture_output=True, text=True, check=True,
                         encoding="utf-8")
    return json.loads(out.stdout)


@pytest.mark.parametrize("settings", [{}, {"folder_recents": []}, None])
def test_someone_who_never_opened_a_folder_keeps_the_welcome(settings):
    got = _run(settings=settings)
    assert (got["picks"], got["text"], got["after"]) == ([None, None], "Welcome", False)


def test_returning_user_gets_a_greeting_from_the_list():
    got = _run([("2027-01-10T12:00", "America/Chicago")])
    assert got["picks"] == [got["choices"][0][0], got["choices"][0][-1]]
    assert got["text"] != "Welcome"
    assert (got["during"], got["after"]) == (True, False)


def test_migration_greetings_follow_the_season():
    expected = {
        "2027-03-14": [], "2027-03-15": [SPRING], "2027-05-31": [SPRING], "2027-06-01": [],
        "2027-08-14": [], "2027-08-15": [FALL], "2027-10-31": [FALL], "2027-11-01": [],
    }
    got = _run([(day + "T12:00", "America/Chicago") for day in expected])["choices"]
    assert [[c for c in found if "migration" in c] for found in got] == list(expected.values())


def test_migration_greetings_only_where_the_months_are_right():
    expected = {
        "Europe/London": True, "America/Vancouver": True, "America/Phoenix": True, "America/Indiana/Knox": True,
        "Australia/Sydney": False, "America/Santiago": False, "Asia/Kolkata": False, "": False,
    }
    got = _run([("2027-04-20T12:00", zone) for zone in expected])["choices"]
    assert [SPRING in found for found in got] == list(expected.values())


def test_up_with_the_birds_is_for_early_mornings():
    times = {"04:59": False, "05:00": True, "08:59": True, "09:00": False}
    got = _run([("2027-01-10T" + t, "Europe/London") for t in times])["choices"]
    assert ["Up with the birds?" in found for found in got] == list(times.values())


@pytest.mark.parametrize("mode", ["broken", "silent"])
def test_heading_still_appears_when_settings_never_arrive(mode):
    got = _run(mode=mode)
    assert (got["during"], got["after"], got["text"]) == (True, False, "Welcome")
