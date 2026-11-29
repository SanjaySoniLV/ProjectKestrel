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


_SCENES = os.path.join(_ANALYZER_DIR, "js", "scenes.js")

_STRIP_HARNESS = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.KestrelIcon = { el: (name) => ({ icon: name }) };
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
    # A folder with no favorites gets no strip.
    assert out["none"] is None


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
