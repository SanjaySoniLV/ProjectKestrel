// Favorites: a pink heart on a photo, kept in the folder database's
// `favorite` column ("1" or empty). Re-analysis keeps it the same way it
// keeps accept / reject (kestrel_analyzer/database.py _UI_PRESERVE_COLUMNS).
// Best (Shift+F, Shift+click a heart) marks the final picks among the
// favorites, in its own `best` column: older builds read any `favorite` but
// "1" as not a favorite, so Best cannot be a second value of that column.
// Best implies favorite: setting Best favorites the photo, and removing the
// favorite removes Best. A `best` left on a photo that is not a favorite
// (an older build un-hearted it) is ignored.
// A favorite is independent of accept / reject: setting one never flips the
// other. Used by the scene viewer (F, heart on filmstrip cards and the info
// bar), by Cull mode, and by the Favorites strip above each folder's timeline.
(function () {
  const COL = 'favorite';
  const BEST_COL = 'best';
  const TEXT = {
    add: T('Favorite'),
    remove: T('Remove from favorites'),
    label: T('Favorite'),
    best: T('Best'),
    bestAdd: T('Shift+click to mark as best'),
    bestRemove: T('Best photo. Shift+click to remove best'),
    bestBtnAdd: T('Mark as best'),
    bestBtnRemove: T('Remove best'),
    strip: T('Favorites'),
    stripToggle: T('Show or hide favorites'),
    openAll: T('Open all in {editor}'),
    openAllTitle: T('Open the originals of these favorites in {editor}'),
    opened: (n, editor) => T.n(n, 'Opened {n} favorite in {editor}', 'Opened {n} favorites in {editor}', { editor }),
    openedSome: (n, editor, skipped) => T.n(n, 'Opened {n} favorite in {editor}. {skipped} could not be found.', 'Opened {n} favorites in {editor}. {skipped} could not be found.', { editor, skipped }),
    openedCapped: (n, editor) => T('Opened the first {n} favorites in {editor}', { n, editor }),
    openFailed: T('Could not open favorites in {editor}. Check the editor in Settings.'),
    noRoot: T('Set Local Root in Settings to open originals.'),
  };
  const fill = (tpl, vals) => tpl.replace(/\{(\w+)\}/g, (m, k) => (k in vals ? String(vals[k]) : m));
  // Matches MAX_EDITOR_BATCH in editor_bridge.py.
  const MAX_OPEN = 200;
  const STRIP_COLLAPSED_KEY = 'favoritesStripCollapsed';

  function _flag(row, col) {
    const v = String(row?.[col] ?? '').trim().toLowerCase();
    // '1.0' is '1' after a float round trip in pandas; accept it so a folder
    // saved that way keeps its favorites.
    return v === '1' || v === '1.0' || v === 'true' || v === 'yes';
  }

  function isFavorite(row) { return _flag(row, COL); }

  function isBest(row) { return isFavorite(row) && _flag(row, BEST_COL); }

  function ensureColumn(col = COL) {
    if (typeof header !== 'undefined' && Array.isArray(header) && !header.includes(col)) header.push(col);
  }

  /** Write the favorite and best columns; returns true when either changed. */
  function _write(row, fav, best) {
    const nextFav = fav ? '1' : '';
    const nextBest = best ? '1' : '';
    const hasBestCol = BEST_COL in row;
    if ((row[COL] || '') === nextFav && (row[BEST_COL] || '') === nextBest) return false;
    ensureColumn();
    row[COL] = nextFav;
    // Leave the column out of folders that never had a best photo.
    if (best || hasBestCol) {
      ensureColumn(BEST_COL);
      row[BEST_COL] = nextBest;
    }
    if (typeof markDirty === 'function') markDirty(row.__rootPath || null);
    _scheduleStripRefresh();
    return true;
  }

  /** Favorite on or off. Off also removes Best; on starts as a plain favorite. */
  function set(row, on) {
    if (!row) return false;
    if (on && isFavorite(row)) return false;
    return _write(row, on, false);
  }

  function toggle(row) {
    set(row, !isFavorite(row));
    return isFavorite(row);
  }

  /** Best on (also favorites the photo) or off (stays a favorite). */
  function setBest(row, on) {
    if (!row) return false;
    if (!!on === isBest(row)) return false;
    return _write(row, on || isFavorite(row), on);
  }

  function toggleBest(row) {
    setBest(row, !isBest(row));
    return isBest(row);
  }

  /** Shift+F / Shift+click toggle Best; plain F / click toggle the favorite. */
  function toggleLevel(row, best) {
    return best ? toggleBest(row) : toggle(row);
  }

  function count(rowList) {
    let n = 0;
    for (const r of rowList || []) if (isFavorite(r)) n += 1;
    return n;
  }

  /** Card classes: is-favorite for a favorite, is-best on top for Best. */
  function syncCard(card, row) {
    if (!card) return;
    card.classList.toggle('is-favorite', isFavorite(row));
    card.classList.toggle('is-best', isBest(row));
  }

  /**
   * Sync a heart button's icon, colour and label to the row. On a thumbnail
   * card a Best photo shows the gold Best ribbon in place of the heart; the
   * labelled info-bar button stays a heart, because its Best button
   * (makeBestButton) sits beside it.
   */
  function syncButton(btn, row, withLabel = false) {
    if (!btn) return;
    const on = isFavorite(row);
    const best = !withLabel && isBest(row);
    btn.classList.toggle('is-favorite', on);
    btn.classList.toggle('is-best', best);
    const keys = window.KestrelKeys ? KestrelKeys.titleSuffix('favorite') : '';
    // Two sentences, each translated on its own.
    btn.title = (on ? TEXT.remove : TEXT.add) + keys + '. ' + (isBest(row) ? TEXT.bestRemove : TEXT.bestAdd);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.replaceChildren(KestrelIcon.el(best ? 'award-fill' : on ? 'heart-fill' : 'heart'));
    if (withLabel) {
      const span = document.createElement('span');
      span.textContent = TEXT.label;
      btn.appendChild(span);
    }
  }

  /** Sync a Best button (ribbon + "Best") to the row: gold when the photo is Best. */
  function syncBestButton(btn, row) {
    if (!btn) return;
    const best = isBest(row);
    btn.classList.toggle('is-best', best);
    btn.title = best ? TEXT.bestBtnRemove : TEXT.bestBtnAdd;
    btn.setAttribute('aria-pressed', best ? 'true' : 'false');
    const span = document.createElement('span');
    span.textContent = TEXT.best;
    btn.replaceChildren(KestrelIcon.el(best ? 'award-fill' : 'award'), span);
  }

  /** A Best button next to a Favorite button; `onClick` toggles Best and re-syncs. */
  function makeBestButton(row, onClick) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'scene-info-fav-btn scene-info-best-btn';
    syncBestButton(btn, row);
    btn.addEventListener('click', (ev) => { ev.stopPropagation(); onClick(); });
    return btn;
  }

  /**
   * Add the hover heart to a thumbnail card. Clicking it toggles the favorite
   * (Shift+click: Best) without selecting or flipping the photo;
   * `onChange(row)` runs after.
   */
  function decorateCard(card, row, onChange) {
    if (!card || !row) return;
    syncCard(card, row);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'fav-heart';
    syncButton(btn, row);
    const stop = (ev) => { ev.stopPropagation(); };
    btn.addEventListener('mousedown', stop);
    btn.addEventListener('dblclick', stop);
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
      toggleLevel(row, ev.shiftKey);
      syncCard(card, row);
      syncButton(btn, row);
      if (typeof onChange === 'function') onChange(row);
    });
    card.appendChild(btn);
  }

  // ── Scene viewer ──
  // The info-bar button is created here rather than in visualizer.html so the
  // feature stays in one file; it sits after the Quality readout.
  function _sceneViewerRow() {
    if (typeof _currentScene === 'undefined' || !_currentScene) return null;
    return _currentScene.images?.[currentImageIndex] || null;
  }

  function _sceneViewerButton() {
    let btn = document.getElementById('sceneInfoFavBtn');
    if (btn) return btn;
    const anchor = document.getElementById('sceneInfoQuality');
    if (!anchor) return null;
    btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'sceneInfoFavBtn';
    btn.className = 'scene-info-fav-btn';
    btn.addEventListener('click', (ev) => { ev.stopPropagation(); toggleSceneViewerCurrent(ev.shiftKey); });
    anchor.after(btn);
    return btn;
  }

  function _sceneViewerBestButton() {
    let btn = document.getElementById('sceneInfoBestBtn');
    if (btn) return btn;
    const fav = _sceneViewerButton();
    if (!fav) return null;
    btn = makeBestButton(null, () => toggleSceneViewerCurrent(true));
    btn.id = 'sceneInfoBestBtn';
    fav.after(btn);
    return btn;
  }

  /** Refresh the info-bar heart and Best buttons and the active filmstrip card's heart. */
  function syncSceneViewerButton() {
    const row = _sceneViewerRow();
    syncButton(_sceneViewerButton(), row, true);
    syncBestButton(_sceneViewerBestButton(), row);
    const card = document.querySelector(`#imageGrid .filmstrip-card[data-idx="${currentImageIndex}"]`);
    if (card && row) {
      syncCard(card, row);
      syncButton(card.querySelector('.fav-heart'), row);
    }
  }

  /** F in the scene viewer; `best` (Shift+F) toggles Best instead. */
  function toggleSceneViewerCurrent(best = false) {
    const row = _sceneViewerRow();
    if (!row) return;
    toggleLevel(row, best);
    syncSceneViewerButton();
  }


  // ── Favorites strip ──
  // A collapsible row of a folder's favorites above its timeline, with
  // "Open all in <editor>". Built by renderScenes for each folder group.

  function _timeOf(r) {
    const ms = typeof parseCaptureTimeMs === 'function' ? parseCaptureTimeMs(r.capture_time) : NaN;
    return Number.isFinite(ms) ? ms : Number.POSITIVE_INFINITY;
  }

  /** Favorite rows of ``sceneList`` with their scene, in capture order. */
  function collectFavorites(sceneList) {
    const out = [];
    for (const s of sceneList || []) {
      for (const r of s.images || []) if (isFavorite(r)) out.push({ row: r, scene: s });
    }
    const t = _timeOf;
    out.sort((a, b) => (t(a.row) - t(b.row))
      || String(a.row.filename || '').localeCompare(String(b.row.filename || ''), undefined, { numeric: true }));
    return out;
  }

  /** Best photos first, each group keeping its order: the strip and its viewer. */
  function stripOrder(favs) {
    return [...favs.filter(f => isBest(f.row)), ...favs.filter(f => !isBest(f.row))];
  }

  /** Group rows by the root an editor launch needs, keeping order. */
  function groupByRoot(rowList) {
    const groups = new Map();
    for (const r of rowList) {
      const root = editorRootForRow(r);
      const rel = String(r.filename || '').replace(/^[\\/]+/, '');
      if (!root || !rel) continue;
      if (!groups.has(root)) groups.set(root, []);
      groups.get(root).push(rel);
    }
    return groups;
  }

  async function openAllInEditor(rowList) {
    const editor = getSetting('editor', 'system');
    const name = _editorDisplayName(editor);
    const capped = rowList.slice(0, MAX_OPEN);
    const groups = groupByRoot(capped);
    if (!groups.size) { showToast(TEXT.noRoot, 5000, () => showSettings()); return; }
    let opened = 0, skipped = 0;
    try {
      for (const [root, rels] of groups) {
        const res = await window.pywebview.api.open_many_in_editor(root, rels, editor);
        if (!res || !res.success) throw new Error(res && res.error || 'Launch failed');
        opened += res.opened || 0;
        skipped += res.skipped || 0;
      }
    } catch (e) {
      console.warn('[favorites] open all failed', e);
      if (!opened) { showToast(fill(TEXT.openFailed, { editor: name }), 6000, () => showSettings()); return; }
    }
    let msg = TEXT.opened(opened, name);
    if (rowList.length > MAX_OPEN) msg = TEXT.openedCapped(opened, name);
    else if (skipped) msg = TEXT.openedSome(opened, name, skipped);
    showToast(msg, 5000);
  }

  function buildStripCard(favs, i, key) {
    const { row } = favs[i];
    const card = document.createElement('div');
    card.className = 'fav-strip-card';
    card.title = row.filename || '';
    const img = document.createElement('img');
    img.alt = row.filename || '';
    applyThumbnailExposureToImg(img, row);
    lazyLoadImg(img, () => getBlobUrlForPath(row.export_path || row.crop_path, row.__rootPath));
    card.appendChild(img);
    // Browse every favorite in the viewer, starting from this one.
    card.addEventListener('click', () => {
      void KestrelCustomScene.open({ key, title: TEXT.strip, rows: favs.map(f => f.row), startIndex: i });
    });
    // Un-hearting here removes the photo from the strip, so re-render.
    decorateCard(card, row, () => renderScenes());
    return card;
  }

  let _stripTimer = 0;

  // The strip is already in the page (hidden while empty). A heart from the
  // scene viewer or a card updates that node in place. Debounced so a burst
  // of hearts rebuilds it once, after the column has changed.
  function _scheduleStripRefresh() {
    if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return;
    clearTimeout(_stripTimer);
    _stripTimer = setTimeout(_refreshStrips, 50);
  }

  function _scenesForStrip(folderKey) {
    if (typeof scenes === 'undefined' || !Array.isArray(scenes)) return [];
    if (!folderKey) return scenes;
    return scenes.filter(s => ((s.representative && s.representative.__rootPath) || '') === folderKey);
  }

  function _refreshStrips() {
    document.querySelectorAll('.fav-strip').forEach((old) => {
      const folderKey = old.dataset.folderPath || '';
      const list = _scenesForStrip(folderKey);
      const videos = (typeof KestrelVideos !== 'undefined' && KestrelVideos.favoritesFor)
        ? KestrelVideos.favoritesFor({ folderPath: folderKey, scenes: list })
        : [];
      old.replaceWith(buildStrip(list, folderKey, videos));
    });
  }

  /**
   * The Favorites strip for one folder group. Always a section: with no
   * favorites it stays in the page with .hidden, so the first one can show
   * it without rebuilding the grid. ``sceneList`` is every scene of the
   * folder, not just the filtered ones, so the strip still shows picks
   * while "To review" hides their scenes.
   */
  function buildStrip(sceneList, folderKey = '', videoFavs = []) {
    const favs = stripOrder(collectFavorites(sceneList));
    const videos = videoFavs || [];
    const el = document.createElement('section');
    el.dataset.folderPath = folderKey;
    if (!favs.length && !videos.length) {
      el.className = 'fav-strip hidden';
      return el;
    }
    const collapsed = !!getSetting(STRIP_COLLAPSED_KEY, false);
    const editorName = _editorDisplayName(getSetting('editor', 'system'));
    el.className = 'fav-strip' + (collapsed ? ' collapsed' : '');

    const head = document.createElement('div');
    head.className = 'fav-strip-head';
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'fav-strip-toggle';
    toggle.title = TEXT.stripToggle;
    toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    const caret = document.createElement('span');
    caret.className = 'fav-strip-caret';
    caret.textContent = '▼';
    const label = document.createElement('span');
    label.textContent = TEXT.strip;
    const n = document.createElement('span');
    n.className = 'fav-strip-count';
    n.textContent = String(favs.length + videos.length);
    toggle.append(caret, KestrelIcon.el('heart-fill'), label, n);
    toggle.addEventListener('click', () => {
      const now = !el.classList.contains('collapsed');
      el.classList.toggle('collapsed', now);
      toggle.setAttribute('aria-expanded', now ? 'false' : 'true');
      mergeSetting(STRIP_COLLAPSED_KEY, now);
    });

    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.className = 'k-btn k-btn--quiet k-btn--sm fav-strip-open';
    openBtn.textContent = fill(TEXT.openAll, { editor: editorName });
    openBtn.title = fill(TEXT.openAllTitle, { editor: editorName });
    openBtn.addEventListener('click', async () => {
      openBtn.disabled = true;
      try { await openAllInEditor(favs.map(f => f.row)); } finally { openBtn.disabled = false; }
    });
    head.append(toggle);
    if (favs.length) head.append(openBtn);

    const rowEl = document.createElement('div');
    rowEl.className = 'fav-strip-row';
    // Best photos lead the strip. Favorite videos (js/videos.js) sit among the
    // other photos by capture time; they open in the video viewer, and Open
    // all leaves them out.
    const cards = favs.map((f, i) => ({ t: _timeOf(f.row), best: isBest(f.row),
      build: () => buildStripCard(favs, i, `favorites:${folderKey}`) }));
    for (const v of videos) {
      cards.push({ t: Number.isFinite(v.captureTimeMs) ? v.captureTimeMs : Number.POSITIVE_INFINITY, best: false, build: () => KestrelVideos.buildStripCard(v) });
    }
    cards.sort((a, b) => (b.best - a.best) || (a.t - b.t));
    for (const c of cards) rowEl.appendChild(c.build());

    el.append(head, rowEl);
    return el;
  }

  window.KestrelFavorites = {
    COL, BEST_COL, isFavorite, isBest, set, toggle, setBest, toggleBest, toggleLevel, count,
    syncButton, syncCard, decorateCard, syncBestButton, makeBestButton,
    syncSceneViewerButton, toggleSceneViewerCurrent,
    collectFavorites, stripOrder, groupByRoot, buildStrip,
  };
})();
