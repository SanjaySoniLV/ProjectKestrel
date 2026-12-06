"""Unit tests for per-folder description and tags (backend, bridge, and JS UI)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api_bridge
from kestrel_analyzer import folder_notes as fn

pytestmark = pytest.mark.unit
NODE = shutil.which("node")
JS_FILE = Path(__file__).resolve().parents[2] / "js" / "folder-notes.js"


class TestFolderNotesStorage:
    def test_defaults_when_missing_or_corrupt(self, tmp_path):
        assert fn.read_folder_notes(str(tmp_path)) == {"description": "", "tags": []}
        (tmp_path / fn.NOTES_FILENAME).write_text("{bad json", encoding="utf-8")
        assert fn.read_folder_notes(str(tmp_path)) == {"description": "", "tags": []}

    def test_round_trip_partial_updates_and_normalization(self, tmp_path):
        out = fn.write_folder_notes(str(tmp_path), description="  Dawn\nmarsh walk  ", tags=["Wetlands", "wetlands", " Heron  Marsh ", ""])
        assert out == {"description": "Dawn marsh walk", "tags": ["Wetlands", "Heron Marsh"]}

        # Updating only description preserves tags, and vice versa.
        out2 = fn.write_folder_notes(str(tmp_path), description="Updated dawn walk")
        assert out2 == {"description": "Updated dawn walk", "tags": ["Wetlands", "Heron Marsh"]}

        out3 = fn.write_folder_notes(str(tmp_path), tags=["Coastal"])
        assert out3 == {"description": "Updated dawn walk", "tags": ["Coastal"]}
        assert fn.read_folder_notes(str(tmp_path)) == out3

    def test_invalid_inputs_raise(self, tmp_path):
        with pytest.raises(ValueError):
            fn.write_folder_notes(str(tmp_path), description=123)
        with pytest.raises(ValueError):
            fn.write_folder_notes(str(tmp_path), tags="not-a-list")
        with pytest.raises(ValueError):
            fn.write_folder_notes(str(tmp_path), tags=[1])


class TestFolderNotesBridge:
    def test_bridge_round_trip_and_validation(self, tmp_path):
        folder = tmp_path / "shoot"
        (folder / ".kestrel").mkdir(parents=True)
        api = api_bridge.Api()

        assert api.get_folder_notes(str(folder)) == {
            "success": True,
            "notes": {"description": "", "tags": []},
        }
        res = api.set_folder_notes(str(folder), "Bosque morning", ["Crane", "Sunrise"])
        assert res["success"] is True
        assert res["notes"] == {"description": "Bosque morning", "tags": ["Crane", "Sunrise"]}
        assert api.get_folder_notes(str(folder))["notes"] == res["notes"]

        assert not api.set_folder_notes(str(folder), description=99)["success"]
        assert not api.set_folder_notes(str(folder), tags="bad")["success"]
        assert not api.set_folder_notes(str(tmp_path / "missing"), description="x")["success"]

        unanalyzed = tmp_path / "empty_folder"
        unanalyzed.mkdir()
        assert not api.set_folder_notes(str(unanalyzed), description="x")["success"]


@pytest.mark.skipif(NODE is None, reason="node not installed")
class TestFolderNotesFrontend:
    def test_match_collect_inline_edit_and_load_only(self):
        harness = r"""
const fs = require('fs'), vm = require('vm');
function makeEl(tag) {
  const listeners = {};
  const node = {
    tagName: tag.toUpperCase(),
    id: '', className: '', type: '', value: '', placeholder: '', maxLength: 0,
    textContent: '', title: '', alt: '', dataset: {}, children: [], isConnected: true,
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); },
      delete(c) { this._s.delete(c); },
      toggle(c, on) { if (on === undefined) { if (this._s.has(c)) this._s.delete(c); else this._s.add(c); } else if (on) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    setAttribute(k, v) { this[k] = v; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    append(...items) { items.forEach(i => this.appendChild(i)); },
    replaceChildren(...items) { this.children = []; items.forEach(i => this.appendChild(i)); },
    replaceWith(other) {
      if (!this.parentNode) return;
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) { other.parentNode = this.parentNode; this.parentNode.children[idx] = other; }
    },
    focus() {},
    select() {},
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch(ev, extra = {}) {
      const event = { target: this, preventDefault() {}, stopPropagation() {}, ...extra };
      (listeners[ev] || []).forEach(fn => fn(event));
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const cls = sel.startsWith('.') ? sel.slice(1) : null;
      const tag = !cls ? sel.toUpperCase() : null;
      const out = [];
      (function walk(n) {
        for (const c of (n.children || [])) {
          const matchCls = cls && String(c.className || '').split(/\s+/).includes(cls);
          const matchTag = tag && c.tagName === tag;
          if (matchCls || matchTag) out.push(c);
          walk(c);
        }
      })(this);
      return out;
    },
  };
  return node;
}

const savedCalls = [];
const diskNotes = { 'C:/photos/coast': { description: 'Foggy cliffs', tags: ['Ocean'] } };
const ctx = vm.createContext({
  window: {
    pywebview: {
      api: {
        get_folder_notes: async (fp) => ({ success: true, notes: diskNotes[fp] || { description: '', tags: [] } }),
        set_folder_notes: async (fp, d, t) => {
          savedCalls.push({ fp, d, t });
          const cur = diskNotes[fp] || { description: '', tags: [] };
          diskNotes[fp] = {
            description: d !== null && d !== undefined ? d : cur.description,
            tags: t !== null && t !== undefined ? t : cur.tags,
          };
          return { success: true, notes: diskNotes[fp] };
        },
      },
    },
  },
  T: Object.assign(
    (s, v) => v ? String(s).replace(/\{(\w+)\}/g, (_, k) => v[k] ?? '') : s,
    { n: (n, s, p) => (n === 1 ? s : p).replace('{n}', String(n)) }
  ),
  KestrelIcon: { el: (n) => makeEl('i') },
  folderBaseName: (p) => String(p).split(/[\\/]/).filter(Boolean).pop(),
  parseCaptureTimeMs: (s) => (s ? Date.parse(s) : NaN),
  parseNumber: (v) => Number(v) || 0,
  _pickSceneRepresentative: (arr) => arr[0],
  getBlobUrlForPath: (p, rp) => `blob://${rp}/${p}`,
  lazyLoadImg: (img, fn) => { img.src = fn(); },
  applyThumbnailExposureToImg: () => {},
  showToast: () => {},
  document: { createElement: makeEl },
  rows: [
    { __rootPath: 'C:/photos/bosque', scene_count: '2', filename: 'B.jpg', capture_time: '2026-01-02T08:00:00Z', export_path: 'e/B.jpg' },
    { __rootPath: 'C:/photos/bosque', scene_count: '1', filename: 'A.jpg', capture_time: '2026-01-01T07:00:00Z', export_path: 'e/A.jpg' },
    { __rootPath: 'C:/photos/bosque', scene_count: '1', filename: 'A2.jpg', capture_time: '2026-01-01T07:01:00Z', export_path: 'e/A2.jpg' },
    { __rootPath: 'C:/photos/coast', scene_count: '1', filename: 'C.jpg', capture_time: '2026-01-03T09:00:00Z', export_path: 'e/C.jpg' },
  ],
  rootPath: 'C:/photos/bosque',
});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const FN = ctx.window.KestrelFolderNotes;

(async () => {
  FN.setCachedNotes('C:/photos/bosque', { description: 'Sunrise cranes at Bosque', tags: ['Wetlands', 'Winter'] });
  FN.setCachedNotes('C:/photos/coast', { description: 'Foggy cliffs', tags: ['Ocean'] });

  const m1 = FN.collectLoadedFolderMatches('winter cranes');
  const mNone = FN.collectLoadedFolderMatches('desert');

  // Inline bar edit + tag add
  const bar = FN.buildBar('C:/photos/coast');
  const descBtn = bar.querySelector('.folder-notes-desc-btn');
  descBtn.dispatch('click');
  const descInput = bar.querySelector('.folder-notes-desc-input');
  descInput.value = 'Windy coastal cliffs';
  descInput.dispatch('keydown', { key: 'Enter' });
  await new Promise(r => setTimeout(r, 10));

  const addTagBtn = bar.querySelector('.folder-notes-add-tag-btn');
  addTagBtn.dispatch('click');
  const tagInput = bar.querySelector('.folder-notes-tag-input');
  tagInput.value = 'Puffins, Sea';
  tagInput.dispatch('keydown', { key: 'Enter' });
  await new Promise(r => setTimeout(r, 10));

  // Matches panel + load-only callback
  const loadedOnly = [];
  const panel = FN.buildMatchesPanel(m1, (fp) => loadedOnly.push(fp));
  const loadBtn = panel.querySelector('.folder-match-load-btn');
  loadBtn.dispatch('click');
  const toggleBtn = panel.querySelector('.folder-matches-toggle');
  toggleBtn.dispatch('click');

  // Blur awaits the save. A click into the tag field during that await must
  // still be there once the description half rebuilds.
  let releaseSave;
  ctx.window.pywebview.api.set_folder_notes = (fp, d, t) => new Promise((resolve) => {
    releaseSave = () => resolve({
      success: true,
      notes: { description: d != null ? d : '', tags: Array.isArray(t) ? t : ['Ocean'] },
    });
  });
  FN.setCachedNotes('C:/photos/marsh', { description: 'Foggy cliffs', tags: ['Ocean'] });
  const bar2 = FN.buildBar('C:/photos/marsh');
  bar2.querySelector('.folder-notes-desc-btn').dispatch('click');
  const descInput2 = bar2.querySelector('.folder-notes-desc-input');
  descInput2.value = 'Windy cliffs';
  descInput2.dispatch('blur');
  bar2.querySelector('.folder-notes-add-tag-btn').dispatch('click');
  const tagInput2 = bar2.querySelector('.folder-notes-tag-input');
  tagInput2.value = 'kept';
  releaseSave();
  await new Promise(r => setTimeout(r, 0));
  const survived = bar2.querySelector('.folder-notes-tag-input');

  process.stdout.write(JSON.stringify({
    m1Count: m1.length,
    m1First: m1[0],
    mNoneCount: mNone.length,
    coastAfter: FN.getNotes('C:/photos/coast'),
    savedCalls,
    loadedOnly,
    collapsedAfterToggle: panel.classList.contains('collapsed'),
    thumbSrc: panel.querySelector('img')?.src || '',
    tagEditorSurvived: survived === tagInput2,
    tagEditorValue: survived ? survived.value : '',
    descAfterBlur: bar2.querySelector('.folder-notes-desc-btn')?.textContent || '',
  }));
})();
"""
        proc = subprocess.run([NODE, "-e", harness, str(JS_FILE)], capture_output=True, text=True, check=True, encoding="utf-8")
        res = json.loads(proc.stdout)
        assert res["m1Count"] == 1
        assert res["m1First"]["folderName"] == "bosque"
        assert res["m1First"]["sceneCount"] == 2
        assert res["m1First"]["imageCount"] == 3
        assert res["m1First"]["firstRow"]["filename"] == "A.jpg"
        assert res["m1First"]["descMatched"] is True
        assert res["m1First"]["matchedTags"] == ["Winter"]
        assert res["mNoneCount"] == 0
        assert res["coastAfter"] == {"description": "Windy coastal cliffs", "tags": ["Ocean", "Puffins", "Sea"]}
        assert len(res["savedCalls"]) == 2
        assert res["loadedOnly"] == ["C:/photos/bosque"]
        assert res["collapsedAfterToggle"] is True
        assert res["thumbSrc"] == "blob://C:/photos/bosque/e/A.jpg"
        assert res["tagEditorSurvived"] is True
        assert res["tagEditorValue"] == "kept"
        assert res["descAfterBlur"] == "Windy cliffs"
