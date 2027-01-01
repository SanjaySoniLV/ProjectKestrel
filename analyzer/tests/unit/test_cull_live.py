"""Cull mode taking in new photos while its folder is still being analyzed.

js/queue.js merges freshly analyzed rows into ``rows`` and then calls
``KestrelCullMode.onRowsRefreshed``. These tests load the real cull-logic.js
and cull-mode.js under node with the app's globals stubbed, put Cull mode in a
known state, add rows the way the queue does, and check where the user is left
and what happened to decisions and confirmed scenes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.skipif(shutil.which("node") is None, reason="no node runtime")]

_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "js")

_HARNESS = r"""
const fs = require('fs');
global.window = global;
global.T = (s, p) => String(s).replace(/\{(\w+)\}/g, (_, k) => (p && k in p ? String(p[k]) : ''));
T.n = (n, one, other, p) => T(n === 1 ? one : other, { n, ...(p || {}) });
const timers = [];
global.setTimeout = (fn) => { timers.push(fn); return timers.length; };
global.clearTimeout = () => {};
global.rows = [];
global._scenedata = {};
const toasts = [];
global.showToast = (m) => toasts.push(m);
global.parseNumber = (v) => (v === '' || v == null ? NaN : Number(v));
global.parseCaptureTimeMs = (v) => Date.parse(v);
global.normalizeCullOrigin = (r) => r.culled_origin || (r.culled ? 'auto' : '');
global.ensureRatingColumns = () => {};
global.markDirty = () => {};
global.saveCsv = async () => {};
global.getSetting = (_k, d) => d;
global.KestrelFavorites = { isFavorite: (r) => r.favorite === '1', count: () => 0 };
global.KestrelSpeciesRow = { sceneLabel: (list) => (list[0] && list[0].species) || '' };
let zooming = false;
global.KestrelCullStage = { isZooming: () => zooming, endZoom() {} };
global.pywebview = { api: { save_cull_session: async () => ({ success: true }) } };
eval(fs.readFileSync(process.argv[1] + '/cull-logic.js', 'utf8'));
eval(fs.readFileSync(process.argv[1] + '/cull-mode.js', 'utf8'));
eval(fs.readFileSync(process.argv[1] + '/cull-flow.js', 'utf8'));
const CM = window.KestrelCullMode;
const S = CM.state;
const ROOT = 'C:\\photos\\outing';
// file name, scene, minute, quality, species
const R = (fn, scene, min, q, species) => ({
  filename: fn, scene_count: String(scene), capture_time: `2026-12-28T10:${String(min).padStart(2, '0')}:00Z`,
  quality: String(q), species, culled: '', culled_origin: '', __rootPath: ROOT,
});
const add = (...list) => { rows = rows.concat(list); };
function start(list, group = 'species') {
  rows = list;
  S.active = true; S.root = ROOT; S.group = group; S.filter = 'all'; S.view = null;
  S.session = { current: 1, rules: { threshold: 0.5, min_per_scene: 1, no_bird: 'reject' },
                cuts: {}, confirmed: [], passes: [], started: true, ended: false };
  CM.rebuild();
  CM.applyPicksAll();
}
const ids = () => CM.orderedScenes().map(s => s.id);
const row = (fn) => rows.find(r => r.filename === fn);
const out = (() => {
"""


def _run(body: str):
    script = _HARNESS + textwrap.dedent(body) + "\n})();\nconsole.log(JSON.stringify(out));\n"
    res = subprocess.run([shutil.which("node"), "-e", script, _JS], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


# Two scenes at the start: a Robin scene (1) and a Wren scene (2).
_START = "start([R('a1', 1, 0, 0.9, 'Robin'), R('a2', 1, 1, 0.2, 'Robin'), R('b1', 2, 5, 0.8, 'Wren')]);"


def test_new_scene_gets_picks_and_the_user_stays_put():
    out = _run(_START + """
        CM.go(CM.orderedScenes().find(s => s.id === '2'));
        add(R('c1', 3, 9, 0.7, 'Robin'), R('c2', 3, 9, 0.3, 'Robin'));
        CM.onRowsRefreshed();
        const inList = S.scenes.includes(S.cur);
        return { cur: S.cur.id, sel: S.sel.filename, order: ids(), c1: row('c1').culled, c2: row('c2').culled,
                 origin: row('c1').culled_origin, toasts, inList };
    """)
    # Sorted by species, the new Robin scene lands before the current Wren scene.
    assert out["order"] == ["1", "3", "2"]
    assert out["cur"] == "2" and out["sel"] == "b1"
    assert (out["c1"], out["c2"], out["origin"]) == ("accept", "reject", "auto")
    assert out["toasts"] == ["1 new scene from analysis"]
    assert out["inList"]


def test_scene_that_lands_before_the_current_one_is_still_reached():
    out = _run(_START + """
        CM.go(CM.orderedScenes().find(s => s.id === '1'));
        S.session.confirmed = ['1'];
        CM.go(CM.orderedScenes().find(s => s.id === '2'));
        add(R('c1', 3, 9, 0.7, 'Robin'));
        CM.onRowsRefreshed();
        return { open: CM.openScenes().map(s => s.id) };
    """)
    # Finish and "Confirm and next" work from the open scenes, so scene 3 is not skipped.
    assert out["open"] == ["3", "2"]


def test_confirmed_scene_that_grows_is_reopened_and_keeps_the_users_decisions():
    out = _run(_START + """
        row('a2').culled = 'accept'; row('a2').culled_origin = 'manual';
        S.session.confirmed = ['1'];
        for (const r of rows) if (r.culled_origin === 'auto') r.culled_origin = 'verified';
        CM.go(CM.orderedScenes().find(s => s.id === '2'));
        add(R('a3', 1, 2, 0.95, 'Robin'));
        CM.onRowsRefreshed();
        return { confirmed: S.session.confirmed, a2: [row('a2').culled, row('a2').culled_origin],
                 a3: row('a3').culled, cur: S.cur.id, toasts };
    """)
    assert out["confirmed"] == []
    assert out["a2"] == ["accept", "manual"]
    assert out["a3"] == "accept"
    assert out["cur"] == "2"
    assert out["toasts"] == ["New photos reopened 1 confirmed scene"]


def test_repaired_boundary_follows_the_selected_photo_and_drops_a_stale_cut():
    out = _run(_START + """
        CM.go(CM.orderedScenes().find(s => s.id === '2'));
        S.session.cuts['2'] = 1;
        S.session.confirmed = ['2'];
        // A late photo joins the Wren scene and the boundary repair renumbers it to scene 4.
        for (const r of rows) if (r.scene_count === '2') r.scene_count = '4';
        add(R('b0', 4, 4, 0.6, 'Wren'));
        CM.onRowsRefreshed();
        return { cur: S.cur.id, sel: S.sel.filename, cuts: S.session.cuts, confirmed: S.session.confirmed };
    """)
    assert out["cur"] == "4" and out["sel"] == "b1"
    assert "2" not in out["cuts"] and out["confirmed"] == []


def test_refresh_of_another_folder_changes_nothing():
    out = _run(_START + """
        CM.go(CM.orderedScenes()[0]);
        add({ ...R('z1', 1, 0, 0.9, 'Robin'), __rootPath: 'C:\\\\photos\\\\other' });
        CM.onRowsRefreshed();
        const inList = S.scenes.includes(S.cur);
        CM.step(1);
        return { order: ids(), toasts, inList, next: S.cur.id };
    """)
    assert out == {"order": ["1", "2"], "toasts": [], "inList": True, "next": "2"}


def test_refresh_waits_for_a_zoom_to_end():
    out = _run(_START + """
        zooming = true;
        add(R('c1', 3, 9, 0.7, 'Robin'));
        const n = timers.length;
        CM.onRowsRefreshed();
        const during = ids();
        zooming = false;
        timers.slice(n).forEach(fn => fn());
        return { during, after: ids() };
    """)
    assert out["during"] == ["1", "2"]
    assert out["after"] == ["1", "3", "2"]


def test_finished_pass_gets_no_new_picks():
    out = _run(_START + """
        S.session.ended = true; S.session.started = false;
        S.session.passes = [{ decisions: { a1: 'accept', a2: 'reject', b1: 'accept' } }];
        CM.rebuild();
        add(R('c1', 3, 9, 0.7, 'Robin'));
        CM.onRowsRefreshed();
        return { c1: row('c1').culled, order: ids() };
    """)
    assert out["c1"] == ""


def test_finish_waits_while_the_folder_is_still_being_analyzed():
    out = _run(_START + """
        const queued = { items: [{ path: 'C:/photos/outing', status: 'running' }] };
        window._lastQueueStatus = queued;
        CM.go(CM.orderedScenes()[0]);
        KestrelCullFlow.finish();
        const during = { toasts: toasts.slice(), filter: S.filter, notice: S.notice };
        queued.items[0].status = 'done';
        KestrelCullFlow.finish();
        return { during, filter: S.filter };
    """)
    assert out["during"]["toasts"] == [
        "Kestrel is still analyzing this folder. Finish when it is done, so this pass covers every photo."
    ]
    assert out["during"]["filter"] == "all" and out["during"]["notice"] == ""
    # Once analysis is done, Finish works as before (here: send the user to the open scenes).
    assert out["filter"] == "open"


def test_favorites_view_keeps_its_selection():
    out = _run(_START + """
        S.favView = true; S.sel = row('b1');
        add(R('c1', 3, 9, 0.7, 'Robin'));
        CM.onRowsRefreshed();
        return { sel: S.sel.filename, favView: S.favView };
    """)
    assert out == {"sel": "b1", "favView": True}
