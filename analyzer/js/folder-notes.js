// Per-folder user descriptions and tags: inline bar under each folder header
// in timeline view, plus matching-folder results above the scene grid when searching.
(function () {
  'use strict';

  const _cache = new Map(); // normPath -> { description: string, tags: string[] }
  let _matchesCollapsed = false;

  const TEXT = {
    addDesc: T('Click to add description…'),
    descPlaceholder: T('Add a short description…'),
    addTags: T('Click to add tags…'),
    moreTags: T('+ Add tags…'),
    tagsPlaceholder: T('Comma-separated tags…'),
    saveFailed: T('Could not save folder notes.'),
    matchedHeading: T('Folders that matched your query'),
    loadOnly: T('Load only this folder'),
    loadOnlyTitle: T('Unload all other folders and load only this folder'),
  };

  function _norm(p) {
    return String(p || '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
  }

  function _empty() {
    return { description: '', tags: [] };
  }

  function _cleanTags(list) {
    const out = [];
    const seen = new Set();
    for (const raw of (Array.isArray(list) ? list : [])) {
      const tag = String(raw || '').replace(/[\x00-\x1f\x7f]+/g, ' ').trim().replace(/\s+/g, ' ').slice(0, 64).trim();
      if (!tag) continue;
      const key = tag.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(tag);
      if (out.length >= 30) break;
    }
    return out;
  }

  function _normalizeNotes(raw) {
    if (!raw || typeof raw !== 'object') return _empty();
    const description = typeof raw.description === 'string'
      ? raw.description.replace(/[\x00-\x1f\x7f]+/g, ' ').trim().slice(0, 500).trim()
      : '';
    return { description, tags: _cleanTags(raw.tags) };
  }

  function getNotes(root) {
    const key = _norm(root);
    const hit = key ? _cache.get(key) : null;
    return hit ? { description: hit.description, tags: hit.tags.slice() } : _empty();
  }

  function setCachedNotes(root, raw) {
    const key = _norm(root);
    if (!key) return _empty();
    const norm = _normalizeNotes(raw);
    _cache.set(key, norm);
    return norm;
  }

  async function loadFor(root) {
    const key = _norm(root);
    if (!key) return _empty();
    const api = window.pywebview?.api;
    if (!api?.get_folder_notes) return getNotes(root);
    try {
      const res = await api.get_folder_notes(root);
      if (res?.success) return setCachedNotes(root, res.notes);
    } catch (_) { /* fall back to empty notes */ }
    return getNotes(root);
  }

  async function saveFor(root, patch) {
    const cur = getNotes(root);
    const nextDesc = patch && 'description' in patch ? patch.description : null;
    const nextTags = patch && 'tags' in patch ? patch.tags : null;
    const optimistic = _normalizeNotes({
      description: nextDesc !== null ? nextDesc : cur.description,
      tags: nextTags !== null ? nextTags : cur.tags,
    });
    setCachedNotes(root, optimistic);
    const api = window.pywebview?.api;
    if (!api?.set_folder_notes) return optimistic;
    try {
      const res = await api.set_folder_notes(root, nextDesc, nextTags);
      if (res?.success && res.notes) return setCachedNotes(root, res.notes);
      if (typeof showToast === 'function') showToast(TEXT.saveFailed, 4000);
    } catch (_) {
      if (typeof showToast === 'function') showToast(TEXT.saveFailed, 4000);
    }
    return getNotes(root);
  }

  function _parseTagInput(raw) {
    return String(raw || '')
      .split(',')
      .map(s => s.trim())
      .filter(Boolean);
  }

  // Each editor rebuilds only its own half. A blur awaits the save, and the
  // click that left the field may already have opened the other editor.
  function _renderDescription(descWrap, folderPath) {
    const notes = getNotes(folderPath);
    descWrap.replaceChildren();
    const descBtn = document.createElement('button');
    descBtn.type = 'button';
    descBtn.className = 'folder-notes-desc-btn' + (notes.description ? '' : ' is-empty');
    descBtn.textContent = notes.description || TEXT.addDesc;
    descBtn.title = notes.description || TEXT.addDesc;
    descBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'folder-notes-input folder-notes-desc-input';
      input.maxLength = 500;
      input.placeholder = TEXT.descPlaceholder;
      input.value = getNotes(folderPath).description;
      let done = false;
      const finish = async (commit) => {
        if (done) return;
        done = true;
        if (commit) {
          const val = input.value.trim();
          if (val !== getNotes(folderPath).description) {
            await saveFor(folderPath, { description: val });
          }
        }
        if (descWrap.isConnected) _renderDescription(descWrap, folderPath);
      };
      input.addEventListener('keydown', (ke) => {
        if (ke.key === 'Enter') { ke.preventDefault(); void finish(true); }
        else if (ke.key === 'Escape') { ke.preventDefault(); void finish(false); }
      });
      input.addEventListener('blur', () => { void finish(true); });
      input.addEventListener('click', (e) => e.stopPropagation());
      descWrap.replaceChildren(input);
      input.focus();
      input.select();
    });
    descWrap.appendChild(descBtn);
  }

  function _renderTags(tagsWrap, folderPath) {
    const notes = getNotes(folderPath);
    tagsWrap.replaceChildren();
    for (const tag of notes.tags) {
      const pill = document.createElement('span');
      pill.className = 'chip folder-notes-tag';
      const lbl = document.createElement('span');
      lbl.textContent = tag;
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'folder-notes-tag-del';
      del.textContent = '×';
      const removeLabel = T('Remove tag {tag}', { tag });
      del.setAttribute('aria-label', removeLabel);
      del.title = removeLabel;
      del.addEventListener('click', async (ev) => {
        ev.stopPropagation();
        const cur = getNotes(folderPath).tags;
        const next = cur.filter(t => t.toLowerCase() !== tag.toLowerCase());
        await saveFor(folderPath, { tags: next });
        if (tagsWrap.isConnected) _renderTags(tagsWrap, folderPath);
      });
      pill.append(lbl, del);
      tagsWrap.appendChild(pill);
    }

    const addTagBtn = document.createElement('button');
    addTagBtn.type = 'button';
    addTagBtn.className = 'folder-notes-add-tag-btn';
    addTagBtn.textContent = notes.tags.length ? TEXT.moreTags : TEXT.addTags;
    addTagBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'folder-notes-input folder-notes-tag-input';
      input.placeholder = TEXT.tagsPlaceholder;
      let done = false;
      const finish = async (commit) => {
        if (done) return;
        done = true;
        if (commit) {
          const added = _parseTagInput(input.value);
          if (added.length) {
            const next = _cleanTags([...getNotes(folderPath).tags, ...added]);
            await saveFor(folderPath, { tags: next });
          }
        }
        if (tagsWrap.isConnected) _renderTags(tagsWrap, folderPath);
      };
      input.addEventListener('keydown', (ke) => {
        if (ke.key === 'Enter') { ke.preventDefault(); void finish(true); }
        else if (ke.key === 'Escape') { ke.preventDefault(); void finish(false); }
      });
      input.addEventListener('blur', () => { void finish(true); });
      input.addEventListener('click', (e) => e.stopPropagation());
      addTagBtn.replaceWith(input);
      input.focus();
    });
    tagsWrap.appendChild(addTagBtn);
  }

  function _renderBarContents(bar, folderPath) {
    bar.replaceChildren();
    const descWrap = document.createElement('div');
    descWrap.className = 'folder-notes-desc-wrap';
    const tagsWrap = document.createElement('div');
    tagsWrap.className = 'folder-notes-tags-wrap';
    bar.append(descWrap, tagsWrap);
    _renderDescription(descWrap, folderPath);
    _renderTags(tagsWrap, folderPath);
  }

  /** Inline bar placed under each folder header in the timeline view. */
  function buildBar(folderPath) {
    const bar = document.createElement('div');
    bar.className = 'folder-notes-bar';
    bar.dataset.folderPath = folderPath;
    _renderBarContents(bar, folderPath);
    if (!_cache.has(_norm(folderPath)) && window.pywebview?.api?.get_folder_notes) {
      void loadFor(folderPath).then(() => {
        if (bar.isConnected && !bar.querySelector('input')) {
          _renderBarContents(bar, folderPath);
        }
      });
    }
    return bar;
  }

  /** Match query against a folder's description + tags.
   *  Returns { descMatched, matchedTags } or null if the folder does not match. */
  function matchNotes(notes, query) {
    const q = String(query || '').trim().toLowerCase();
    if (!q || !notes) return null;
    const desc = String(notes.description || '');
    const descLc = desc.toLowerCase();
    const tags = Array.isArray(notes.tags) ? notes.tags : [];
    const tokens = q.split(/\s+/).filter(Boolean);
    if (!tokens.length) return null;

    const phraseMatch = descLc.includes(q) || tags.some(t => String(t).toLowerCase().includes(q));
    const allTokensMatch = tokens.every(tok =>
      descLc.includes(tok) || tags.some(t => String(t).toLowerCase().includes(tok))
    );
    if (!phraseMatch && !allTokensMatch) return null;

    const descMatched = !!desc && (descLc.includes(q) || tokens.some(tok => descLc.includes(tok)));
    const matchedTags = tags.filter(t => {
      const tl = String(t).toLowerCase();
      return tl.includes(q) || tokens.some(tok => tl.includes(tok));
    });
    return { descMatched, matchedTags };
  }

  function _firstRowOfFolder(folderRows) {
    const byScene = new Map();
    for (const r of folderRows) {
      const sc = String(r.scene_count ?? '');
      if (!byScene.has(sc)) byScene.set(sc, []);
      byScene.get(sc).push(r);
    }
    const scenesMeta = [];
    for (const [sc, arr] of byScene) {
      let minMs = Infinity;
      for (const r of arr) {
        if (typeof parseCaptureTimeMs === 'function') {
          const ms = parseCaptureTimeMs(r.capture_time);
          if (Number.isFinite(ms) && ms < minMs) minMs = ms;
        }
      }
      const num = typeof parseNumber === 'function' ? parseNumber(sc) : (parseInt(sc, 10) || 0);
      const rep = typeof _pickSceneRepresentative === 'function' ? _pickSceneRepresentative(arr) : arr[0];
      scenesMeta.push({ minMs, num, rep });
    }
    scenesMeta.sort((a, b) => (a.minMs !== b.minMs ? a.minMs - b.minMs : a.num - b.num));
    return {
      sceneCount: byScene.size,
      imageCount: folderRows.length,
      firstRow: scenesMeta[0]?.rep || folderRows[0] || null,
    };
  }

  /** Find every currently-loaded folder whose description or tags match ``query``. */
  function collectLoadedFolderMatches(query) {
    const q = String(query || '').trim();
    if (!q || typeof rows === 'undefined' || !Array.isArray(rows) || !rows.length) return [];
    const byRoot = new Map();
    for (const r of rows) {
      const rp = r?.__rootPath || (typeof rootPath !== 'undefined' ? rootPath : '') || '';
      if (!rp) continue;
      if (!byRoot.has(rp)) byRoot.set(rp, []);
      byRoot.get(rp).push(r);
    }
    const out = [];
    for (const [fp, fRows] of byRoot) {
      const notes = getNotes(fp);
      const m = matchNotes(notes, q);
      if (!m) continue;
      const summary = _firstRowOfFolder(fRows);
      const name = (typeof folderBaseName === 'function' ? folderBaseName(fp) : '') || fp.split(/[\\/]/).filter(Boolean).pop() || fp;
      out.push({
        folderPath: fp,
        folderName: name,
        sceneCount: summary.sceneCount,
        imageCount: summary.imageCount,
        firstRow: summary.firstRow,
        description: notes.description,
        tags: notes.tags,
        descMatched: m.descMatched,
        matchedTags: m.matchedTags,
      });
    }
    return out;
  }

  /** Collapsible panel shown above search results when loaded folders match the query. */
  function buildMatchesPanel(matches, onLoadOnly) {
    const panel = document.createElement('section');
    panel.className = 'folder-matches-panel' + (_matchesCollapsed ? ' collapsed' : '');

    const head = document.createElement('div');
    head.className = 'folder-matches-head';
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'folder-matches-toggle';
    toggle.setAttribute('aria-expanded', _matchesCollapsed ? 'false' : 'true');

    const caret = document.createElement('span');
    caret.className = 'folder-matches-caret';
    caret.textContent = '▼';
    const icon = typeof KestrelIcon?.el === 'function' ? KestrelIcon.el('folder') : document.createElement('span');
    const title = document.createElement('span');
    title.textContent = TEXT.matchedHeading;
    const count = document.createElement('span');
    count.className = 'folder-matches-count';
    count.textContent = String(matches.length);

    toggle.append(caret, icon, title, count);
    toggle.addEventListener('click', () => {
      _matchesCollapsed = !panel.classList.contains('collapsed');
      panel.classList.toggle('collapsed', _matchesCollapsed);
      toggle.setAttribute('aria-expanded', _matchesCollapsed ? 'false' : 'true');
    });
    head.appendChild(toggle);
    panel.appendChild(head);

    const list = document.createElement('div');
    list.className = 'folder-matches-list';

    for (const m of matches) {
      const card = document.createElement('div');
      card.className = 'folder-match-card';

      const thumb = document.createElement('div');
      thumb.className = 'folder-match-thumb';
      if (m.firstRow && typeof getBlobUrlForPath === 'function' && typeof lazyLoadImg === 'function') {
        const img = document.createElement('img');
        img.alt = m.firstRow.filename || m.folderName;
        if (typeof applyThumbnailExposureToImg === 'function') applyThumbnailExposureToImg(img, m.firstRow);
        lazyLoadImg(img, () => getBlobUrlForPath(m.firstRow.export_path || m.firstRow.crop_path, m.folderPath));
        thumb.appendChild(img);
      } else if (typeof KestrelIcon?.el === 'function') {
        thumb.appendChild(KestrelIcon.el('folder'));
      }
      card.appendChild(thumb);

      const info = document.createElement('div');
      info.className = 'folder-match-info';

      const topLine = document.createElement('div');
      topLine.className = 'folder-match-top';
      const nameEl = document.createElement('span');
      nameEl.className = 'folder-match-name';
      nameEl.textContent = m.folderName;
      nameEl.title = m.folderPath;
      const statsEl = document.createElement('span');
      statsEl.className = 'folder-match-stats';
      statsEl.textContent = T.n(m.sceneCount, '{n} scene', '{n} scenes') + ' · ' + T.n(m.imageCount, '{n} image', '{n} images');
      topLine.append(nameEl, statsEl);
      info.appendChild(topLine);

      if (m.description) {
        const descEl = document.createElement('div');
        descEl.className = 'folder-match-desc' + (m.descMatched ? ' is-match' : '');
        descEl.textContent = m.description;
        info.appendChild(descEl);
      }

      if (m.tags && m.tags.length) {
        const matchedSet = new Set((m.matchedTags || []).map(t => t.toLowerCase()));
        const tagsRow = document.createElement('div');
        tagsRow.className = 'folder-match-tags';
        for (const t of m.tags) {
          const pill = document.createElement('span');
          pill.className = 'chip folder-notes-tag' + (matchedSet.has(t.toLowerCase()) ? ' is-match' : '');
          pill.textContent = t;
          tagsRow.appendChild(pill);
        }
        info.appendChild(tagsRow);
      }

      card.appendChild(info);

      const actions = document.createElement('div');
      actions.className = 'folder-match-actions';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'k-btn k-btn--sm folder-match-load-btn';
      btn.textContent = TEXT.loadOnly;
      btn.title = TEXT.loadOnlyTitle;
      btn.addEventListener('click', () => {
        if (typeof onLoadOnly === 'function') void onLoadOnly(m.folderPath);
      });
      actions.appendChild(btn);
      card.appendChild(actions);

      list.appendChild(card);
    }

    panel.appendChild(list);
    return panel;
  }

  window.KestrelFolderNotes = {
    getNotes,
    setCachedNotes,
    loadFor,
    saveFor,
    buildBar,
    matchNotes,
    collectLoadedFolderMatches,
    buildMatchesPanel,
  };
})();
