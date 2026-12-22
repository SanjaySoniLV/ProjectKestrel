"""Ctrl+C/Z/X must not cull, and explicit Undecided keeps a manual origin (WP-26).

The scene-dialog Z/X/C keys (and 7/8/9) write accept / empty / reject. Those
letters are also the browser's copy / undo / cut chords. The handler already
skips input fields and handles Ctrl+Shift+C before the switch; it must also
leave Ctrl/Cmd+Z, Ctrl/Cmd+X, and Ctrl/Cmd+C alone so preventDefault does not
eat the browser shortcut.

Explicit Undecided is the X key (and the filmstrip "none" toggle): culled is
empty and origin is manual.

Key resolution runs through js/keybindings.js under node.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
SCENE_DIALOG = ANALYZER / "js" / "scene-dialog.js"
FILMSTRIP_CARD = ANALYZER / "js" / "filmstrip-card.js"


pytestmark = pytest.mark.unit


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _fn_body(src: str, header: str) -> str:
    start = src.find(header)
    assert start != -1, f"missing {header!r}"
    candidates = [
        src.find(marker, start + len(header))
        for marker in ("\n    function ", "\n    async function ")
    ]
    nxt = min(i for i in candidates if i != -1)
    return src[start:nxt]


KEYBINDINGS = ANALYZER / "js" / "keybindings.js"
_NODE = shutil.which("node")

_RESOLVE = r"""
const fs = require('fs');
global.window = global;
global.document = { addEventListener() {}, dispatchEvent() {}, querySelectorAll: () => [] };
global.getSetting = (_k, d) => d;
eval(fs.readFileSync(process.argv[1], 'utf8'));
const out = {};
for (const [key, code] of [['z', 'KeyZ'], ['x', 'KeyX'], ['c', 'KeyC'], ['7', 'Digit7'], ['8', 'Digit8'], ['9', 'Digit9']]) {
  const hit = (mods) => (KestrelKeys.resolve('viewer', { key, code, ...mods }) || {}).id || null;
  out[key] = { plain: hit({}), ctrl: hit({ ctrlKey: true }), meta: hit({ metaKey: true }) };
}
console.log(JSON.stringify(out));
"""


def _viewer_keys() -> dict:
    res = subprocess.run([_NODE, "-e", _RESOLVE, str(KEYBINDINGS)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_ctrl_shift_c_is_handled_before_the_key_bindings():
    handler = _fn_body(_read(SCENE_DIALOG), "function _sceneKeyHandler(e)")
    ctrl_shift_c = handler.find("ctrlShift && lowerKey === 'c'")
    resolve_at = handler.find("KestrelKeys.resolve('viewer', e)")
    assert ctrl_shift_c != -1
    assert resolve_at != -1
    assert ctrl_shift_c < resolve_at


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_cull_letter_keys_yield_when_ctrl_or_meta_is_held():
    """Ctrl/Cmd+Z/X/C resolve to nothing, so the handler leaves the browser chord alone."""
    for key, hits in _viewer_keys().items():
        assert hits["ctrl"] is None, key
        assert hits["meta"] is None, key


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_plain_zxc_still_map_to_accept_undecided_reject():
    keys = _viewer_keys()
    assert {k: keys[k]["plain"] for k in keys} == {
        "z": "accept", "x": "clear", "c": "reject", "7": "accept", "8": "clear", "9": "reject",
    }


def test_clearing_cull_is_a_manual_origin():
    """X / none is explicit Undecided, not 'never touched'."""
    body = _fn_body(_read(SCENE_DIALOG), "function setCullStatus(row, status)")
    assert "row.culled = status || '';" in body
    assert "row.culled_origin = 'manual';" in body
    assert "status ? 'manual' : ''" not in body


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_scene_decisions_keep_thumbnails_and_keyboard_owns_preview():
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const cardSource = fs.readFileSync(process.argv[2], 'utf8');
const window = {};
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
function element() {
  const classes = new Set();
  return {
    children: [], dataset: {}, events: {}, isConnected: true,
    classList: {
      add: (...names) => names.forEach(n => classes.add(n)),
      remove: (...names) => names.forEach(n => classes.delete(n)),
      toggle: (n, on) => on ? classes.add(n) : classes.delete(n),
      contains: n => classes.has(n),
    },
    set innerHTML(value) { this.html = value; this.children = []; },
    appendChild(child) { this.children.push(child); },
    querySelector(selector) {
      if (this.className === selector.slice(1)) return this;
      return this.children.map(child => child.querySelector(selector)).find(Boolean);
    },
    querySelectorAll: () => [],
    addEventListener(name, fn) { this.events[name] = fn; },
    closest() { return this; },
  };
}
const grid = element(), panel = element(), toggle = element();
const el = id => ({'#imageGrid': grid, '#scenePreviewExport': panel, '#sceneCullToggle': toggle}[id]);
const buttons = ['accept', 'none', 'reject'].map(cull => Object.assign(element(), {dataset: {cull}}));
toggle.querySelectorAll = () => buttons;
let previousHit, loads = 0, rebuilds = 0;
const document = {createElement: element, createDocumentFragment: () => grid,
  elementFromPoint: () => previousHit};
grid.appendChild = child => { if (child !== grid) grid.children.push(child); };
const scene = {images: [{filename: 'A'}, {filename: 'B'}, {filename: 'C'}]};
const scenes = [scene], rows = scene.images, header = [];
const ensureRatingColumns = () => {}, markDirty = () => {};
const normalizeCullOrigin = r => r.culled_origin;
const getRating = r => r.rating || 0, getOrigin = r => r.rating ? 'manual' : '';
const T = v => v, escapeHtml = v => v, fmt3 = () => '0.000';
const formatCaptureTime = () => '', _sceneTooltipSpeciesLine = () => '';
const KestrelFavorites = {decorateCard() {}};
const KestrelKeys = {resolve: (_, event) => ({id: event.id})};
const applyThumbnailExposureToImg = () => {};
const lazyLoadImg = img => { img.src = 'thumb-' + ++loads; };
const navigateToScene = () => { rebuilds++; renderFilmstrip(scene); };
const _splitMode = false;
const key = id => _sceneKeyHandler({id, target: {}, preventDefault() {}, stopPropagation() {}});
eval([
  part('    let currentImageIndex', '    async function _blobUrlToBlob'),
  cardSource,
  'const KestrelFilmstripCard = window.KestrelFilmstripCard;',
  part('    function renderFilmstrip', '    function scrollFilmstripToCenter'),
  part('    let _filmstripPreviewToken', '    // keepExportPreview'),
  part('    function _sceneKeyHandler', '    function _stepActiveCrop'),
  part('    function _refreshCurrentFilmstripCard', '    // ── Filmstrip order toggle'),
  `
    function selectFilmstripImage(idx, scene, hover) {
      if (!hover) currentImageIndex = idx;
      _filmstripPreviewRow = scene.images[idx];
      KestrelFilmstripCard.syncCullControls(_filmstripPreviewRow);
    }
    _currentScene = scene;
    renderFilmstrip(scene);
    const [a, b, c] = grid.children;
    const thumbs = grid.children.map(card => card.children[0].children[0]);
    selectFilmstripImage(0, scene);
    key('accept');
    assert(a.classList.contains('accepted') && panel.classList.contains('scene-accepted'));
    assert(buttons[0].classList.contains('active'));
    buttons[2].onclick({stopPropagation() {}});
    assert(a.classList.contains('rejected') && !a.classList.contains('accepted'));
    key('clear');
    assert(buttons[1].classList.contains('active') && !panel.classList.contains('scene-rejected'));
    rejectUndecidedRows(scene.images);
    _refreshCurrentFilmstripCard();
    assert(grid.children.every(card => card.classList.contains('rejected')));
    assert.deepEqual(grid.children, [a, b, c]);
    assert.deepEqual(grid.children.map(card => card.children[0].children[0]), thumbs);
    assert.equal(loads, 3);
    const move = (card, clientX) => _onFilmstripPointerMove({target: card, clientX, clientY: 1});
    a.events.mouseenter();
    move(a, 1);
    key('nextPhoto');
    a.events.mouseleave(); c.events.mouseenter(); move(c, 1);
    assert.equal(_filmstripPreviewRow, rows[1]);
    previousHit = c;
    move(c, 2);
    assert.equal(_filmstripPreviewRow, rows[1]);
    previousHit = a;
    move(c, 3);
    assert.equal(_filmstripPreviewRow, rows[2]);
    assert.equal(currentImageIndex, 1);
    c.events.mouseleave();
    assert.equal(_filmstripPreviewRow, rows[1]);
    key('nextPhoto');
    key('nextPhoto');
    assert.equal(rebuilds, 1);
    grid.children[0].events.mouseenter();
    assert.equal(_filmstripPreviewRow, rows[2]);
    grid.children[0].events.click();
    assert.equal(currentImageIndex, 0);
    grid.children[1].events.mouseenter();
    assert.equal(_filmstripPreviewRow, rows[1]);
  `,
].join('\n'));
"""
    res = subprocess.run([_NODE, "-e", script, str(SCENE_DIALOG), str(FILMSTRIP_CARD)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_cull_mode_keyboard_selection_survives_thumbnail_hover():
    script = r"""
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(process.argv[1], 'utf8');
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const photos = ['a', 'b', 'c'].map(filename => ({filename}));
const card = row => ({dataset: {key: row.filename}, closest(sel) {
  return sel === '.cm-strip .cm-card' ? this : null;
}});
const [a, b, c] = photos.map(card);
let previousHit = a;
const S = {active: true, sel: photos[0], cur: {}, drag: false, zoom: null,
  el: {querySelector: () => null, contains: () => true}};
const document = {querySelector: () => null, elementFromPoint: () => previousHit};
const KestrelCullTour = {active: () => false};
const KestrelKeys = {resolve: (_mode, e) => ({id: e.id})};
const currentList = () => photos;
const refreshSel = () => {};
const setDecision = (r, state) => { r.culled = state; };
const flip = r => { r.culled = r.culled === 'accept' ? 'reject' : 'accept'; };
const step = () => { S.sel = photos[0]; refreshSel(); };
const event = (target, clientX) => ({target, clientX, clientY: 10,
  preventDefault() {}, stopPropagation() {}});
eval([
  part('  function move(dx, jump)', '  function isLastScene'),
  part('  function rowByKey', '  function onSeg'),
  part('  function onKey', '  function onMouseUp'),
  `
  const key = id => onKey({...event({}, 0), id});
  onMouseOver(event(a, 10));
  onMouseMove(event(a, 10));
  key('nextPhoto');
  assert.equal(S.sel, photos[1]);

  // A new card or a child under an unmoved cursor cannot steal selection.
  previousHit = c;
  onMouseOver(event(c, 10));
  onMouseMove(event(c, 10));
  assert.equal(S.sel, photos[1]);
  key('reject');
  assert.equal(photos[1].culled, 'reject');
  assert.equal(photos[2].culled, undefined);

  // Movement within the same card still leaves the keyboard in control.
  onMouseMove(event(c, 11));
  assert.equal(S.sel, photos[1]);
  // Crossing onto another card deliberately restores mouse selection.
  previousHit = c;
  onMouseOver(event(a, 30));
  onMouseMove(event(a, 30));
  assert.equal(S.sel, photos[0]);
  onMouseOver(event(c, 40));
  onMouseMove(event(c, 40));
  assert.equal(S.sel, photos[2]);

  // Scene navigation can replace the whole strip; protect the new selection.
  key('nextScene');
  const rebuiltB = card(photos[1]);
  previousHit = rebuiltB;
  onMouseOver(event(rebuiltB, 40));
  onMouseMove(event(rebuiltB, 40));
  assert.equal(S.sel, photos[0]);

  // Clicks always take effect, and ordinary hover works again afterward.
  onClick(event(rebuiltB, 40));
  assert.equal(S.sel, photos[1]);
  assert.equal(photos[1].culled, 'accept');
  onMouseOver(event(c, 50));
  onMouseMove(event(c, 50));
  assert.equal(S.sel, photos[2]);

  // Zoom does not allow thumbnail hover to select a different photo.
  key('prevPhoto');
  S.zoom = {};
  onMouseOver(event(a, 60));
  onMouseMove(event(a, 60));
  assert.equal(S.sel, photos[1]);
  `
].join('\n'));
"""
    res = subprocess.run(
        [_NODE, "-e", script, str(ANALYZER / "js" / "cull-mode.js")],
        capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0, res.stderr
