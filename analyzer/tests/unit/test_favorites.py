"""Favorites (js/favorites.js): the `favorite` column and the card heart.

Behaviour is driven through node with a tiny DOM stub, matching the repo's
other frontend tests. Python-side preservation of the column across a pipeline
save is covered in test_database.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import pytest

pytestmark = pytest.mark.unit

_ANALYZER_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FAVORITES = os.path.join(_ANALYZER_DIR, "js", "favorites.js")
_NODE = shutil.which("node")

_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.header = ['filename'];
    global.dirty = [];
    global.markDirty = (root) => { dirty.push(root); };
    global.KestrelIcon = { el: (name) => ({ icon: name }) };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const F = window.KestrelFavorites;
    const row = { filename: 'a.NEF', __rootPath: '/p' };
    const out = {};
    out.before = F.isFavorite(row);
    out.toggled = F.toggle(row);
    out.value = row.favorite;
    out.header = header.slice();
    out.setSameIsNoop = F.set(row, true);
    out.dirtyCalls = dirty.length;
    out.count = F.count([row, { favorite: '' }, { favorite: 'true' }]);
    out.floatOne = F.isFavorite({ favorite: '1.0' });
    out.zero = F.isFavorite({ favorite: '0.0' });
    F.toggle(row);
    out.after = F.isFavorite(row);
    out.cleared = row.favorite;
    console.log(JSON.stringify(out));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_toggle_writes_the_column_and_marks_the_folder_dirty():
    res = subprocess.run([_NODE, "-e", _HARNESS, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["before"] is False
    assert out["toggled"] is True
    assert out["value"] == "1"
    assert "favorite" in out["header"]
    assert out["setSameIsNoop"] is False
    assert out["dirtyCalls"] == 1
    assert out["count"] == 2
    assert out["floatOne"] is True  # "1" after a pandas float round trip
    assert out["zero"] is False
    assert out["after"] is False
    assert out["cleared"] == ""


_SCENES = os.path.join(_ANALYZER_DIR, "js", "scenes.js")

_STRIP_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.KestrelIcon = { el: (name) => ({ icon: name }) };
    global.document = { createElement: () => ({ className: '', dataset: {} }) };
    global.parseCaptureTimeMs = (s) => (s ? Date.parse(s) : NaN);
    global.editorRootForRow = (r) => r.__rootPath || '';
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const F = window.KestrelFavorites;
    const a = { filename: 'a.NEF', favorite: '1', capture_time: '2026-04-12T07:30:00', __rootPath: '/p' };
    const b = { filename: 'b.NEF', favorite: '1', capture_time: '2026-04-12T07:05:00', __rootPath: '/q' };
    const c = { filename: 'c.NEF', favorite: '', capture_time: '2026-04-12T07:00:00', __rootPath: '/p' };
    const d = { filename: '/d.NEF', favorite: '1', capture_time: '', __rootPath: '/p' };
    const scenes = [{ id: 1, images: [a, c] }, { id: 2, images: [d, b] }];
    const favs = F.collectFavorites(scenes);
    const groups = F.groupByRoot(favs.map(f => f.row));
    console.log(JSON.stringify({
      order: favs.map(f => f.row.filename),
      sceneOfB: favs.find(f => f.row === b).scene.id,
      groups: Array.from(groups.entries()),
      none: F.buildStrip([{ id: 3, images: [c] }]),
    }));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_strip_lists_favorites_in_capture_order_and_groups_them_by_folder():
    res = subprocess.run([_NODE, "-e", _STRIP_HARNESS, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    # Untimed photos go last; non-favorites are left out.
    assert out["order"] == ["b.NEF", "a.NEF", "/d.NEF"]
    assert out["sceneOfB"] == 2
    # One editor launch per folder, with relative filenames.
    assert out["groups"] == [["/q", ["b.NEF"]], ["/p", ["a.NEF", "d.NEF"]]]
    # A folder with no favorites still gets a strip, hidden until the first one.
    assert out["none"]["className"] == "fav-strip hidden"
    assert out["none"]["dataset"]["folderPath"] == ""


_LIVE_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    function makeEl(tag) {
      const el = {
        tagName: String(tag || 'div').toUpperCase(),
        className: '', textContent: '', title: '', dataset: {}, children: [],
        appendChild(c) { if (c) { c.parentNode = this; this.children.push(c); } return c; },
        append(...xs) { xs.forEach(x => this.appendChild(x)); },
        replaceChildren(...xs) { this.children = []; xs.forEach(x => this.appendChild(x)); },
        addEventListener() {},
        setAttribute() {},
        replaceWith(next) {
          const i = document.strips.indexOf(this);
          if (i >= 0) document.strips[i] = next;
        },
        querySelector(sel) {
          const cls = sel.slice(1);
          const walk = (n) => {
            for (const c of n.children || []) {
              if (String(c.className || '').split(/\\s+/).includes(cls)) return c;
              const hit = walk(c);
              if (hit) return hit;
            }
            return null;
          };
          return walk(this);
        },
      };
      el.classList = {
        toggle(c, on) {
          const parts = String(el.className || '').split(/\\s+/).filter(Boolean);
          const has = parts.includes(c);
          const want = on === undefined ? !has : !!on;
          el.className = parts.filter(x => x !== c).concat(want ? [c] : []).join(' ');
        },
        contains(c) { return String(el.className || '').split(/\\s+/).includes(c); },
      };
      return el;
    }
    const document = {
      strips: [],
      createElement: makeEl,
      querySelectorAll(sel) {
        return sel === '.fav-strip'
          ? this.strips.filter(s => String(s.className).split(/\\s+/).includes('fav-strip'))
          : [];
      },
    };
    global.window = global;
    global.document = document;
    global.T = Object.assign((s) => s, { n: (n, a) => a });
    global.header = ['filename'];
    global.KestrelIcon = { el: () => makeEl('i') };
    global.getSetting = (k, d) => d;
    global._editorDisplayName = () => 'Photos';
    global.applyThumbnailExposureToImg = () => {};
    global.lazyLoadImg = () => {};
    global.getBlobUrlForPath = () => '';
    global.parseCaptureTimeMs = (s) => (s ? Date.parse(s) : NaN);
    const row = { filename: 'a.NEF', favorite: '', capture_time: '2026-04-12T07:30:00', __rootPath: '/p' };
    global.scenes = [{ id: 1, representative: { __rootPath: '/p' }, images: [row] }];
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const F = window.KestrelFavorites;
    (async () => {
      const empty = F.buildStrip(global.scenes, '/p', []);
      document.strips.push(empty);
      F.set(row, true);
      await new Promise(r => setTimeout(r, 120));
      const shown = document.strips[0];
      const countEl = shown.querySelector('.fav-strip-count');
      F.set(row, false);
      await new Promise(r => setTimeout(r, 120));
      console.log(JSON.stringify({
        beforeHidden: empty.className.split(/\\s+/).includes('hidden'),
        afterHidden: shown.className.split(/\\s+/).includes('hidden'),
        count: countEl ? countEl.textContent : '',
        clearedHidden: document.strips[0].className.split(/\\s+/).includes('hidden'),
      }));
    })();
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_setting_a_favorite_shows_and_hides_the_strip_in_place():
    res = subprocess.run([_NODE, "-e", _LIVE_HARNESS, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["beforeHidden"] is True
    assert out["afterHidden"] is False
    assert out["count"] == "1"
    assert out["clearedHidden"] is True


_REP_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.KestrelIcon = { el: (name) => ({ icon: name }) };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const src = fs.readFileSync(process.argv[2], 'utf8');
    const grab = (name) => {
      const i = src.indexOf('function ' + name);
      return src.slice(i, src.indexOf('\\n    }', i) + 6);
    };
    global.parseNumber = Number;
    global.getCullStatus = (r) => r.cull || '';
    eval(grab('_bestByQuality') + grab('_pickSceneRepresentative') + ';global.pick = _pickSceneRepresentative;');
    const best = { filename: 'best', quality: 0.9 };
    const acc = { filename: 'acc', quality: 0.7, cull: 'accept' };
    const fav = { filename: 'fav', quality: 0.5, favorite: '1' };
    const favRejected = { filename: 'favRejected', quality: 0.4, favorite: '1', cull: 'reject' };
    console.log(JSON.stringify({
      favWins: pick([best, acc, fav]).filename,
      bestFav: pick([fav, favRejected, acc]).filename,
      rejectedFav: pick([best, favRejected]).filename,
      noFav: pick([best, acc]).filename,
    }));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_a_favorite_is_the_scene_preview_ahead_of_accepted_photos():
    res = subprocess.run([_NODE, "-e", _REP_HARNESS, _FAVORITES, _SCENES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["favWins"] == "fav"
    assert out["bestFav"] == "fav"
    assert out["rejectedFav"] == "favRejected"
    assert out["noFav"] == "acc"


_CUSTOM_SCENE = os.path.join(_ANALYZER_DIR, "js", "custom-scene.js")

_CUSTOM_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    const classes = new Set();
    const els = {};
    const fakeEl = (id) => els[id] || (els[id] = {
      id, textContent: '', disabled: false, listeners: {},
      classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) },
      addEventListener(t, f) { this.listeners[t] = f; }, after() {}, click() {},
    });
    global.document = {
      getElementById: (id) => (id === 'sceneViewInSceneBtn' ? null : fakeEl(id)),
      createElement: () => fakeEl('sceneViewInSceneBtn'),
      querySelectorAll: () => [],
    };
    const r1 = { filename: 'b' }, r2 = { filename: 'a' }, other = { filename: 'z' };
    global.scenes = [{ id: 7, images: [other, r2] }, { id: 9, images: [r1] }];
    const opened = [];
    global.openSceneDialog = async (s, i) => { opened.push([s, i]); };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    (async () => {
      await KestrelCustomScene.open({ key: 'favorites:/p', title: 'Favorites', rows: [r1, r2], startIndex: 5 });
      const [scene, idx] = opened[0];
      const shownClass = classes.has('is-custom-scene');
      els.sceneDlg.listeners.close();
      console.log(JSON.stringify({
        custom: scene.custom, order: scene.images.map(r => r.filename), idx,
        title: els.sceneTopbarTitle.textContent, shownClass, afterClose: classes.has('is-custom-scene'),
        sceneOfR2: KestrelCustomScene.sceneOfRow(r2).id,
      }));
    })();
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_custom_scene_opens_the_given_rows_in_order_and_finds_their_real_scene():
    # Node prints UTF-8; decode it as such so the "·" survives on Windows.
    res = subprocess.run([_NODE, "-e", _CUSTOM_HARNESS, _CUSTOM_SCENE], capture_output=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["custom"] == {"key": "favorites:/p", "title": "Favorites"}
    assert out["order"] == ["b", "a"]  # kept as given, not re-sorted
    assert out["idx"] == 1  # start index clamped to the set
    assert out["title"] == "Favorites · 2 photos"
    assert out["shownClass"] is True and out["afterClose"] is False
    assert out["sceneOfR2"] == 7


_BEST_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.header = ['filename', 'favorite'];
    global.dirty = 0;
    global.markDirty = () => { dirty += 1; };
    global.KestrelIcon = { el: (name) => ({ icon: name, classList: { add() {} } }) };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const F = window.KestrelFavorites;
    const out = {};
    const row = { filename: 'a.NEF', favorite: '', __rootPath: '/p' };

    // Plain favorite on a folder without the column does not add it.
    F.toggle(row);
    out.plainFav = [F.isFavorite(row), F.isBest(row), 'best' in row, header.includes('best')];
    F.toggle(row);

    // Best implies favorite.
    out.bestOn = F.toggleLevel(row, true);
    out.afterBest = [row.favorite, row.best, F.isFavorite(row), header.includes('best')];
    // Removing Best keeps the favorite.
    F.toggleBest(row);
    out.afterBestOff = [row.favorite, row.best];
    // Removing the favorite removes Best.
    F.setBest(row, true);
    out.unfavorited = F.toggleLevel(row, false);
    out.afterUnfav = [row.favorite, row.best, F.isBest(row)];

    // A best left on a non-favorite (an older build un-hearted it) is ignored,
    // and re-hearting starts as a plain favorite.
    const stale = { filename: 'b.NEF', favorite: '', best: '1' };
    out.staleBest = F.isBest(stale);
    F.toggle(stale);
    out.staleRefav = [stale.favorite, stale.best, F.isBest(stale)];
    out.floatBest = F.isBest({ favorite: '1.0', best: '1.0' });
    out.noop = F.setBest({ favorite: '1', best: '1' }, true);
    out.dirty = dirty;

    // Best photos lead the strip, each group in capture order.
    const rows = ['p', 'q', 'r', 's'].map((n, i) => ({ filename: n, favorite: '1', best: i % 2 ? '1' : '' }));
    out.order = F.stripOrder(rows.map(r => ({ row: r }))).map(f => f.row.filename);

    // The heart shows a star for Best.
    const cls = new Set();
    const btn = { classList: { toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)) }, setAttribute() {},
      children: [], replaceChildren(...xs) { this.children = xs; }, appendChild(x) { this.children.push(x); } };
    F.syncButton(btn, rows[1]);
    out.button = [[...cls].sort(), btn.children.map(c => c.icon)];
    console.log(JSON.stringify(out));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_best_implies_favorite_and_unfavoriting_clears_best():
    res = subprocess.run([_NODE, "-e", _BEST_HARNESS, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["plainFav"] == [True, False, False, False]
    assert out["bestOn"] is True
    assert out["afterBest"] == ["1", "1", True, True]
    assert out["afterBestOff"] == ["1", ""]
    assert out["unfavorited"] is False
    assert out["afterUnfav"] == ["", "", False]
    assert out["staleBest"] is False
    assert out["staleRefav"] == ["1", "", False]
    assert out["floatBest"] is True
    assert out["noop"] is False
    assert out["dirty"] == 7
    assert out["order"] == ["q", "s", "p", "r"]
    assert out["button"] == [["is-best", "is-favorite"], ["award-fill"]]


_CYCLE_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.header = ['filename'];
    global.markDirty = () => {};
    global.KestrelIcon = { el: (name) => ({ icon: name }) };
    function makeEl() {
      const cls = new Set();
      return {
        className: '', title: '', textContent: '', children: [], attrs: {},
        classList: { toggle(c, on) { if (on) cls.add(c); else cls.delete(c); }, list: cls },
        setAttribute(k, v) { this.attrs[k] = v; },
        appendChild(c) { this.children.push(c); return c; },
        replaceChildren(...xs) { this.children = xs; },
      };
    }
    global.document = { createElement: makeEl };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const F = window.KestrelFavorites;
    const row = { filename: 'a.NEF', __rootPath: '/p' };
    const btn = makeEl();
    const state = () => {
      F.syncButton(btn, row, true);
      return [F.isFavorite(row), F.isBest(row), [...btn.classList.list].sort(),
        btn.children[0].icon, btn.children[1].textContent];
    };
    const out = { start: state(), steps: [] };
    for (let i = 0; i < 3; i++) { F.clickLevel(row, false); out.steps.push(state()); }
    F.clickLevel(row, true);
    out.shiftFromOff = state();
    console.log(JSON.stringify(out));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_one_click_cycles_favorite_best_off_and_shift_click_sets_best():
    res = subprocess.run([_NODE, "-e", _CYCLE_HARNESS, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["start"] == [False, False, [], "heart", "Favorite"]
    assert out["steps"] == [
        [True, False, ["is-favorite"], "heart-fill", "Favorite"],
        [True, True, ["is-best", "is-favorite"], "award-fill", "Best"],
        [False, False, [], "heart", "Favorite"],
    ]
    # Shift+click goes straight to Best from off.
    assert out["shiftFromOff"] == [True, True, ["is-best", "is-favorite"], "award-fill", "Best"]
