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
    assert out["after"] is False
    assert out["cleared"] == ""


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_a_float_written_favorite_still_counts():
    """A folder saved with the column as a float holds "1.0"; it is still a favorite."""
    script = textwrap.dedent(
        """
        const fs = require('fs');
        global.window = global;
        global.KestrelIcon = { el: (name) => ({ icon: name }) };
        eval(fs.readFileSync(process.argv[1], 'utf8'));
        const F = window.KestrelFavorites;
        console.log(JSON.stringify([F.isFavorite({ favorite: '1.0' }), F.isFavorite({ favorite: '0.0' }),
                                    F.isFavorite({ favorite: '' })]));
        """
    )
    res = subprocess.run([_NODE, "-e", script, _FAVORITES], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == [True, False, False]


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
