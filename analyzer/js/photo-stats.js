// Settings > Stats: lifetime numbers across every folder the user has opened,
// the list of folders they come from, and share cards (PNG images drawn on a
// canvas and saved through the bridge). The numbers come from photo_stats.py.
//
// Exposes window.KestrelStats. culling(), found(), habits() and the card
// layouts read only the stats object, so they can be tested under Node.
(function () {
  'use strict';

  // Counting that started with this release (editor opens, folder list).
  const SINCE_VERSION = '7.4.0';
  const APP_NAME = 'Project Kestrel';
  const TEXT = {
    title: T('Stats'),
    intro: T('Your photography across every folder you have opened in Kestrel.'),
    empty: T('Open or analyze a folder to see your stats here.'),
    loading: T('Loading…'),
    processedLead: T('Kestrel has processed'),
    culling: T('Culling'),
    accepted: T('Kept'),
    rejected: T('Rejected'),
    favorites: T('Favorites'),
    editor: T('Opened in your editor'),
    found: T('Birds and wildlife'),
    birdPhotos: T('Bird photos'),
    birdsDetected: T('Birds detected'),
    daysOut: T('Days out'),
    animalPhotos: T('Wildlife photos'),
    animalsDetected: T('Animals detected'),
    species: T('Species'),
    topTitle: T('Your top 5 species'),
    byScenes: T('By scenes'),
    byPhotos: T('By photos'),
    habits: T('How you photograph'),
    burst: T('Photos per burst'),
    shoot: T('Photos per day out'),
    hours: T('Hours of analysis'),
    since: T('Photographing since'),
    folders: T('Folders in your stats'),
    remove: T('Remove'),
    addBack: T('Add back'),
    removed: T('Removed from your stats'),
    share: T('Share your stats'),
    cardOverview: T('Overview'),
    cardTop: T('Top 5 species'),
    save: T('Save image'),
    saveFailed: T('The image could not be saved.'),
    shareHint: T('The picture shows your numbers and species only, never where your photos are. Bird thumbnails stay on this computer.'),
    cardLead: T('I’ve taken'),
    cardTopTitle: T('My top 5 species by photos'),
    cardMost: T('Most photographed'),
    syncTitle: T('Your account'),
    syncLabel: T('Sync my stats to my account'),
    syncHint: T('Only counts, capture dates and species names are synced, so your stats follow you to other computers. Bird thumbnails, file names and folder locations stay on this computer.'),
    syncSignIn: T('Sign in to keep your stats with your Kestrel account.'),
    syncDelete: T('Delete synced stats'),
    syncDeleted: T('Your synced stats were deleted.'),
    syncFailed: T('That didn’t work. Check your connection and try again.'),
  };
  const CARD_W = 1080;
  const CARD_H = 1350;

  let cached = null;
  let folders = [];
  let topMode = 'photos';
  let cardKind = 'overview';
  let scrollToShare = false;
  let sync = null;

  async function load() {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.get_photo_stats) return null;
    try {
      const res = await api.get_photo_stats();
      cached = (res && res.success && res.stats) ? res.stats : null;
      folders = (res && Array.isArray(res.folders)) ? res.folders : [];
      sync = (res && res.sync) || null;
    } catch (e) {
      console.warn('[stats] could not load stats:', e);
      cached = null;
    }
    return cached;
  }

  const fmt = (n) => T.number(Number(n || 0));
  const pct = (part, whole) => (whole > 0 && part > 0 ? Math.max(1, Math.round((100 * part) / whole)) : 0);
  const year = (iso) => (/^\d{4}/.test(iso || '') ? iso.slice(0, 4) : '');

  /** Culling tiles: only features the user has used, each against all photos. */
  function culling(s) {
    const total = Number(s.photos) || 0;
    const tile = (key, label, n) => ({ key, label, value: fmt(n), sub: T('{pct}% of {total} photos', { pct: pct(n, total), total: fmt(total) }) });
    const out = [];
    if (s.accepted > 0) out.push(tile('accepted', TEXT.accepted, s.accepted));
    if (s.rejected > 0) out.push(tile('rejected', TEXT.rejected, s.rejected));
    if (s.favorites > 0) out.push(tile('favorites', TEXT.favorites, s.favorites));
    if (s.editor_opens > 0) {
      out.push({ key: 'editor', label: TEXT.editor, value: fmt(s.editor_opens), sub: T('Since Project Kestrel v{version}', { version: SINCE_VERSION }) });
    }
    return out;
  }

  /** What the models found. Wildlife tiles appear once there is any wildlife. */
  function found(s) {
    const out = [
      { key: 'bird_photos', label: TEXT.birdPhotos, value: fmt(s.bird_photos) },
      { key: 'birds', label: TEXT.birdsDetected, value: fmt(s.birds_detected) },
      { key: 'species', label: TEXT.species, value: fmt(s.species_count) },
    ];
    if (s.animal_photos > 0) {
      out.push({ key: 'animal_photos', label: TEXT.animalPhotos, value: fmt(s.animal_photos) });
      out.push({ key: 'animals', label: TEXT.animalsDetected, value: fmt(s.animals_detected) });
    }
    return out;
  }

  function habits(s) {
    const out = [{ key: 'burst', label: TEXT.burst, value: T.number(Number(s.avg_burst || 0)) }];
    if (s.avg_shoot > 0) out.push({ key: 'shoot', label: TEXT.shoot, value: fmt(s.avg_shoot) });
    if (s.compute_hours > 0) out.push({ key: 'hours', label: TEXT.hours, value: T.number(Number(s.compute_hours)) });
    if (year(s.first_taken)) out.push({ key: 'since', label: TEXT.since, value: year(s.first_taken) });
    return out;
  }

  /** The four tiles on the overview card: species, then the most telling culling number. */
  function overviewTiles(s) {
    // Species are counted from the model's IDs, so the count is approximate.
    const out = [{ label: TEXT.species, value: T('~{n}', { n: fmt(s.species_count) }) }];
    if (s.birds_detected > 0) out.push({ label: TEXT.birdsDetected, value: fmt(s.birds_detected) });
    if (s.days_out > 0) out.push({ label: TEXT.daysOut, value: fmt(s.days_out) });
    out.push({ label: TEXT.burst, value: T.number(Number(s.avg_burst || 0)) });
    return out;
  }

  /** Culling numbers for the milestone prompt: kept and rejected as a share of
   *  all photos, favorites as a count. At most three, editor opens left out. */
  function milestoneCull(s) {
    return culling(s).filter(t => t.key !== 'editor').map(t => (t.key === 'favorites'
      ? { key: t.key, label: t.label, value: t.value }
      : { key: t.key, label: t.label, value: T('{pct}%', { pct: pct(s[t.key], s.photos) }) }));
  }

  // ── Pane ─────────────────────────────────────────────────────────────────

  const h = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  function tiles(list) {
    const wrap = h('div', 'stats-tiles');
    for (const t of list) {
      const tile = h('div', 'stats-tile');
      tile.append(h('span', 'stats-tile-value', t.value), h('span', 'stats-tile-label', t.label));
      if (t.sub) tile.append(h('span', 'stats-tile-sub', t.sub));
      wrap.append(tile);
    }
    return wrap;
  }

  function section(pane, title, ...children) {
    const sec = h('section', 'stats-section');
    sec.append(h('h5', 'stats-subtitle', title), ...children);
    pane.append(sec);
  }

  function topList(s) {
    const wrap = h('div', 'stats-top-wrap');
    const seg = h('div', 'k-seg stats-top-seg');
    seg.setAttribute('role', 'group');
    const list = h('ol', 'stats-top');
    const draw = () => {
      const items = topMode === 'scenes' ? s.top_by_scenes : s.top_by_photos;
      list.replaceChildren(...(items || []).map(sp => {
        const li = h('li', 'stats-top-item');
        const img = h('img', 'stats-top-crop');
        img.alt = '';
        if (sp.crop) img.src = sp.crop; else img.classList.add('stats-top-crop--none');
        li.append(img, h('span', 'stats-top-name', T.species(sp.name)),
          h('span', 'stats-top-count', topMode === 'scenes'
            ? T.n(sp.count, '{n} scene', '{n} scenes') : T.n(sp.count, '{n} photo', '{n} photos')));
        return li;
      }));
      seg.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.mode === topMode));
    };
    for (const [mode, label] of [['photos', TEXT.byPhotos], ['scenes', TEXT.byScenes]]) {
      const b = h('button', '', label);
      b.type = 'button';
      b.dataset.mode = mode;
      b.addEventListener('click', () => { topMode = mode; draw(); });
      seg.append(b);
    }
    const head = h('div', 'stats-top-head');
    head.append(h('span', 'stats-top-title', TEXT.topTitle), seg);
    wrap.append(head, list);
    draw();
    return wrap;
  }

  /** Stats block for the milestone prompt: top 3 species, then culling numbers. */
  function milestoneBlock(s) {
    const wrap = h('div', 'donate-dlg-stats-inner');
    const top = (s.top_by_photos || []).slice(0, 3);
    if (top.length) {
      const row = h('div', 'donate-dlg-species');
      for (const sp of top) {
        const cell = h('div', 'donate-dlg-sp');
        const img = h('img');
        img.alt = '';
        if (sp.crop) img.src = sp.crop;
        cell.append(img, h('span', 'donate-dlg-sp-name', T.species(sp.name)),
          h('span', 'donate-dlg-sp-count', T.n(sp.count, '{n} photo', '{n} photos')));
        row.append(cell);
      }
      wrap.append(row);
    }
    const cull = milestoneCull(s);
    if (cull.length) {
      const row = h('div', 'donate-dlg-cull');
      for (const t of cull) {
        const cell = h('div');
        cell.append(h('span', 'donate-dlg-cull-value', t.value), h('span', 'donate-dlg-cull-label', t.label));
        row.append(cell);
      }
      wrap.append(row);
    }
    return wrap;
  }

  /** Opt-in account sync: a switch when signed in, a sign-in hint otherwise. */
  function syncStatus(st) {
    if (!st || !st.enabled) return '';
    if (st.pending > 0) return T.n(st.pending, '{n} folder waiting to sync', '{n} folders waiting to sync');
    return T.n(st.synced, '{n} folder synced', '{n} folders synced');
  }

  function syncBlock(st) {
    const wrap = h('div', 'stats-sync');
    if (!st || !st.signed_in) {
      wrap.append(h('p', 'k-row-hint', TEXT.syncSignIn));
      return wrap;
    }
    const row = h('div', 'k-row');
    const label = h('label', 'k-row-label', TEXT.syncLabel);
    label.htmlFor = 'statsSyncSwitch';
    label.append(h('span', 'k-row-hint', TEXT.syncHint));
    const sw = h('input', 'k-switch');
    sw.type = 'checkbox';
    sw.id = 'statsSyncSwitch';
    sw.checked = !!st.enabled;
    sw.addEventListener('change', () => { void setSync(sw.checked); });
    row.append(label, sw);
    wrap.append(row);
    const foot = h('div', 'stats-sync-foot');
    foot.append(h('span', 'k-row-hint', syncStatus(st)));
    if (st.synced > 0) {
      const del = h('button', 'k-btn--sm k-btn--quiet', TEXT.syncDelete);
      del.type = 'button';
      del.addEventListener('click', () => { void deleteSynced(); });
      foot.append(del);
    }
    wrap.append(foot);
    return wrap;
  }

  async function setSync(enabled) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.set_stats_sync) return;
    try {
      const res = await api.set_stats_sync(enabled);
      if (res && res.sync) sync = res.sync;
    } catch (e) {
      console.warn('[stats] could not change sync:', e);
    }
    await open();
  }

  async function deleteSynced() {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.delete_synced_stats) return;
    try {
      const res = await api.delete_synced_stats();
      showToast(res && res.success ? TEXT.syncDeleted : TEXT.syncFailed);
    } catch (e) {
      console.warn('[stats] could not delete synced stats:', e);
      showToast(TEXT.syncFailed);
    }
    await open();
  }

  function folderList() {
    const det = h('details', 'stats-folders');
    det.append(h('summary', '', `${TEXT.folders} (${fmt(folders.filter(f => !f.excluded).length)})`));
    det.append(h('p', 'k-row-hint', T('Stats count every folder you have opened since Project Kestrel v{version}. Open an older folder once to add it.', { version: SINCE_VERSION })));
    const list = h('ul', 'stats-folder-list');
    for (const f of folders) {
      const li = h('li', 'stats-folder' + (f.excluded ? ' stats-folder--removed' : ''));
      const text = h('div', 'stats-folder-text');
      const name = h('span', 'stats-folder-name', f.name || f.path);
      name.title = f.path;
      const when = f.updated ? new Date(f.updated * 1000).toLocaleDateString() : '';
      text.append(name, h('span', 'k-row-hint', f.excluded ? TEXT.removed
        : T.n(f.photos, '{n} photo, updated {date}', '{n} photos, updated {date}', { date: when })));
      const btn = h('button', 'k-btn--sm k-btn--quiet', f.excluded ? TEXT.addBack : TEXT.remove);
      btn.type = 'button';
      btn.addEventListener('click', () => { void setExcluded(f.id, !f.excluded); });
      li.append(text, btn);
      list.append(li);
    }
    det.append(list);
    return det;
  }

  function shareBlock(s) {
    const share = h('div', 'stats-share');
    const preview = h('canvas', 'stats-card-preview');
    const side = h('div', 'stats-share-side');
    const seg = h('div', 'k-seg');
    seg.setAttribute('role', 'group');
    for (const [kind, label] of [['overview', TEXT.cardOverview], ['top', TEXT.cardTop]]) {
      const b = h('button', kind === cardKind ? 'on' : '', label);
      b.type = 'button';
      b.addEventListener('click', () => {
        cardKind = kind;
        seg.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
        void drawCard(preview, s, cardKind);
      });
      seg.append(b);
    }
    const btn = h('button', 'primary', TEXT.save);
    btn.type = 'button';
    btn.addEventListener('click', () => { void saveCard(preview); });
    side.append(seg, btn, h('p', 'k-row-hint', TEXT.shareHint));
    share.append(preview, side);
    void drawCard(preview, s, cardKind);
    return share;
  }

  function countedFolders(s) {
    if (s && typeof s.folders === 'number') return s.folders;
    return folders.filter((f) => !f.excluded).length;
  }

  function statsNote(s) {
    const box = h('div', 'stats-since');
    const n = countedFolders(s);
    box.append(
      h('p', '', T('Statistics are new in Kestrel v{version}! Kestrel collects stats every time a folder is loaded. To get accurate statistics for this year, load every folder you have analyzed at least once into Kestrel.', { version: SINCE_VERSION })),
      h('p', 'stats-since-count', T.n(n, 'So far, Kestrel has collected statistics from {n} folder.', 'So far, Kestrel has collected statistics from {n} folders.')),
    );
    return box;
  }

  function renderPane(pane, s) {
    pane.replaceChildren(h('h4', 'settings-pane-title', TEXT.title), h('p', 'settings-pane-intro', TEXT.intro));
    if (!s || !(s.photos > 0 || s.processed > 0)) {
      pane.append(statsNote(s));
      pane.append(h('p', 'stats-empty', TEXT.empty));
      if (folders.length) pane.append(folderList());
      return;
    }
    const hero = h('div', 'stats-hero');
    hero.append(h('span', 'stats-hero-lead', TEXT.processedLead), h('span', 'stats-hero-num', fmt(s.processed || s.photos)),
      h('span', 'stats-hero-unit', T.n(s.processed || s.photos, 'photo', 'photos')));
    if (s.compute_hours > 0) {
      hero.append(h('span', 'stats-hero-sub', T('{hours} hours of analysis on your computer', { hours: T.number(Number(s.compute_hours)) })));
    }
    pane.append(hero);
    pane.append(statsNote(s));
    if (window.KestrelRewind && s.bird_photos > 0) pane.append(window.KestrelRewind.entry());
    // Species lead: they say more about the photographer than the counts below.
    if ((s.top_by_photos || []).length) {
      const sec = h('section', 'stats-section');
      sec.append(topList(s));
      pane.append(sec);
    }
    const cull = culling(s);
    if (cull.length) section(pane, TEXT.culling, tiles(cull));
    section(pane, TEXT.found, tiles(found(s)));
    section(pane, TEXT.habits, tiles(habits(s)));
    if (s.bird_photos > 0) section(pane, TEXT.share, shareBlock(s));
    section(pane, TEXT.syncTitle, syncBlock(sync));
    pane.append(folderList());
    if (scrollToShare) {
      scrollToShare = false;
      pane.querySelector('.stats-share')?.scrollIntoView({ block: 'center' });
    }
  }

  /** Open the pane at the share cards (the milestone prompt's Share button). */
  function openAtShare() {
    scrollToShare = true;
  }

  async function open() {
    const pane = document.getElementById('statsPane');
    if (!pane) return;
    pane.replaceChildren(h('h4', 'settings-pane-title', TEXT.title), h('p', 'stats-empty', TEXT.loading));
    renderPane(pane, await load());
  }

  async function setExcluded(id, excluded) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.set_stats_folder_excluded) return;
    try {
      await api.set_stats_folder_excluded(id, excluded);
    } catch (e) {
      console.warn('[stats] could not change the folder:', e);
    }
    const det = document.querySelector('#statsPane .stats-folders');
    const wasOpen = !!(det && det.open);
    await open();
    const again = document.querySelector('#statsPane .stats-folders');
    if (again) again.open = wasOpen;
  }

  // ── Share cards ──────────────────────────────────────────────────────────

  function _img(src) {
    return new Promise((resolve) => {
      if (!src) { resolve(null); return; }
      const im = new Image();
      im.onload = () => resolve(im);
      im.onerror = () => resolve(null);
      im.src = src;
    });
  }

  function _cover(ctx, im, x, y, w, hgt, r) {
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x, y, w, hgt, r);
    ctx.clip();
    const scale = Math.max(w / im.width, hgt / im.height);
    const dw = im.width * scale, dh = im.height * scale;
    // Birds sit low in a crop's frame more often than high, so keep the top third.
    ctx.drawImage(im, x + (w - dw) / 2, y + (hgt - dh) * 0.3, dw, dh);
    ctx.restore();
  }

  function _fit(ctx, text, maxW) {
    let t = String(text);
    while (t.length > 1 && ctx.measureText(t).width > maxW) t = t.slice(0, -2) + '…';
    return t;
  }

  /** Draw text at the largest size up to `px` that fits `maxW` (translations run long). */
  function _fitText(ctx, text, x, y, maxW, px, weight, font) {
    let size = px;
    ctx.font = `${weight} ${size}px ${font}`;
    while (size > px * 0.6 && ctx.measureText(text).width > maxW) {
      size -= 2;
      ctx.font = `${weight} ${size}px ${font}`;
    }
    ctx.fillText(_fit(ctx, text, maxW), x, y);
  }

  function _footer(ctx, c, font, logo) {
    const pad = 72, fy = CARD_H - 56;
    if (logo) ctx.drawImage(logo, pad, fy - 44, 52, 52);
    ctx.fillStyle = c('--text-2');
    ctx.font = `600 32px ${font}`;
    ctx.fillText(APP_NAME, pad + (logo ? 68 : 0), fy);
  }

  function _drawOverview(ctx, c, font, s, crops) {
    const pad = 72, side = 440;
    const top = s.top_by_photos || [];
    let y = pad;
    // A square frame keeps the whole bird; the headline stacks beside it.
    const textW = crops[0] ? CARD_W - 2 * pad - side - 40 : CARD_W - 2 * pad;
    if (crops[0]) _cover(ctx, crops[0], CARD_W - pad - side, y, side, side, 28);
    const lead = crops[0] ? y + side / 2 - 85 : y + 30;
    ctx.fillStyle = c('--muted');
    _fitText(ctx, TEXT.cardLead, pad, lead, textW, 38, 500, font);
    ctx.fillStyle = c('--text');
    _fitText(ctx, fmt(s.bird_photos), pad - 4, lead + 135, textW, 120, 700, font);
    ctx.fillStyle = c('--text-2');
    _fitText(ctx, T.n(s.bird_photos, 'bird photo', 'bird photos'), pad, lead + 201, textW, 44, 500, font);
    y = crops[0] ? y + side + 44 : lead + 250;
    const list = overviewTiles(s);
    const gap = 20;
    const tw = (CARD_W - 2 * pad - gap * (list.length - 1)) / list.length;
    list.forEach((t, i) => {
      const x = pad + i * (tw + gap);
      ctx.fillStyle = c('--card');
      ctx.beginPath(); ctx.roundRect(x, y, tw, 130, 22); ctx.fill();
      ctx.fillStyle = c('--brand');
      _fitText(ctx, t.value, x + 24, y + 62, tw - 44, 50, 700, font);
      ctx.fillStyle = c('--muted');
      _fitText(ctx, t.label, x + 24, y + 104, tw - 44, 28, 500, font);
    });
    y += 130 + 44;
    if (!top.length) return;
    ctx.fillStyle = c('--muted');
    ctx.font = `600 30px ${font}`;
    ctx.fillText(TEXT.cardMost, pad, y + 24);
    y += 46;
    const row = 56;
    top.forEach((sp, i) => {
      const ry = y + i * (row + 10);
      if (crops[i]) _cover(ctx, crops[i], pad, ry, row, row, row / 2);
      ctx.fillStyle = c('--text');
      ctx.font = `600 34px ${font}`;
      ctx.fillText(_fit(ctx, `${i + 1}. ${T.species(sp.name)}`, CARD_W - 2 * pad - row - 280), pad + row + 24, ry + 40);
      ctx.fillStyle = c('--muted');
      ctx.font = `500 28px ${font}`;
      const n = T.n(sp.count, '{n} photo', '{n} photos');
      ctx.fillText(n, CARD_W - pad - ctx.measureText(n).width, ry + 40);
    });
  }

  function _readPx(ctx) {
    const m = /(\d+(?:\.\d+)?)px/.exec(ctx.font || '');
    return m ? Number(m[1]) : 34;
  }

  function _setPx(ctx, px) {
    ctx.font = String(ctx.font || '').replace(/(\d+(?:\.\d+)?)px/, px + 'px');
  }

  /** Pieces that can end a line: the space or hyphen stays on the left piece. */
  function _chunks(text) {
    const out = [];
    let buf = '';
    for (const ch of String(text)) {
      buf += ch;
      if (ch === ' ' || ch === '-') {
        out.push(buf);
        buf = '';
      }
    }
    if (buf) out.push(buf);
    return out;
  }

  /** One line, or two that both fit. A space break wins over a hyphen break. */
  function _splitTwo(ctx, text, maxW) {
    if (ctx.measureText(text).width <= maxW) return [text];
    let best = null;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch !== ' ' && ch !== '-') continue;
      const left = text.slice(0, i + 1).replace(/\s+$/, '');
      const right = text.slice(i + 1).replace(/^\s+/, '');
      if (!left || !right) continue;
      const lw = ctx.measureText(left).width;
      const rw = ctx.measureText(right).width;
      if (lw > maxW || rw > maxW) continue;
      const score = (ch === ' ' ? 0 : 1e9) + Math.abs(lw - rw);
      if (!best || score < best.score) best = { lines: [left, right], score };
    }
    return best ? best.lines : null;
  }

  /** Two lines, then an ellipsis for whatever still does not fit.
   *  The packed line keeps its trailing space until the overflow is joined,
   *  so a break between words does not disappear into the ellipsis. */
  function _ellipsisTwo(ctx, text, maxW) {
    const chunks = _chunks(text);
    const lines = [];
    const raw = [];
    let i = 0;
    while (lines.length < 2 && i < chunks.length) {
      let cur = '';
      while (i < chunks.length) {
        const piece = chunks[i].replace(/\s+$/, '');
        const shown = (cur + chunks[i]).replace(/\s+$/, '');
        if (!cur && ctx.measureText(piece).width > maxW) {
          cur = _fit(ctx, piece, maxW);
          i += 1;
          break;
        }
        if (cur && ctx.measureText(shown).width > maxW) break;
        cur += chunks[i];
        i += 1;
      }
      if (cur) {
        raw.push(cur);
        lines.push(cur.replace(/\s+$/, ''));
      }
    }
    if (i < chunks.length && raw.length) {
      const rest = raw[raw.length - 1] + chunks.slice(i).join('');
      lines[lines.length - 1] = _fit(ctx, rest.replace(/\s+$/g, ''), maxW);
    }
    return lines.length ? lines : [_fit(ctx, text, maxW)];
  }

  /** At most two lines, breaking after a space or a hyphen. A piece that is
   *  still wider than maxW is drawn a little smaller (down to 85% of the
   *  current size). Only text that still needs a third line is ellipsized.
   *  Leaves ctx.font at the size the returned lines were measured with. */
  function _wrap2(ctx, text, maxW) {
    const start = _readPx(ctx);
    const floor = Math.max(1, Math.round(start * 0.85));
    let px = start;
    for (;;) {
      _setPx(ctx, px);
      const lines = _splitTwo(ctx, text, maxW);
      if (lines) return lines;
      if (px <= floor) break;
      px = Math.max(floor, px - 2);
    }
    return _ellipsisTwo(ctx, text, maxW);
  }

  /** Top 5 card: three photos on the first row, two centred below, each with
   *  its name and photo count underneath, so the birds get most of the card.
   *  Names wrap to two lines; a single too-wide word shrinks slightly. */
  function _drawTop(ctx, c, font, s, crops) {
    _speciesGrid(ctx, c, font, TEXT.cardTopTitle, '', s.top_by_photos || [], crops);
  }

  /** Up to five species: three on the first row, two centred below. A subtitle
   *  under the title makes the photos a little shorter so the grid still fits. */
  function _speciesGrid(ctx, c, font, title, subtitle, list, crops, countLabel) {
    const pad = 72, gap = 28;
    ctx.fillStyle = c('--text');
    _fitText(ctx, title, pad, pad + 56, CARD_W - 2 * pad, 56, 700, font);
    let top0 = pad + 110;
    if (subtitle) {
      ctx.fillStyle = c('--muted');
      _fitText(ctx, subtitle, pad, pad + 108, CARD_W - 2 * pad, 34, 500, font);
      top0 += 40;
    }
    const w = (CARD_W - 2 * pad - 2 * gap) / 3;
    const imgH = Math.round(w * (subtitle ? 1.08 : 1.2));
    const cellH = imgH + 150;
    const top = list.slice(0, 5);
    top.forEach((sp, i) => {
      const row = i < 3 ? 0 : 1;
      const inRow = row === 0 ? Math.min(3, top.length) : top.length - 3;
      const col = row === 0 ? i : i - 3;
      const left = (CARD_W - (inRow * w + (inRow - 1) * gap)) / 2;
      const x = left + col * (w + gap);
      const y = top0 + row * (cellH + 24);
      if (crops[i]) _cover(ctx, crops[i], x, y, w, imgH, 24);
      else {
        ctx.fillStyle = c('--card');
        ctx.beginPath(); ctx.roundRect(x, y, w, imgH, 24); ctx.fill();
      }
      ctx.textAlign = 'center';
      ctx.fillStyle = c('--text');
      ctx.font = `700 34px ${font}`;
      let ty = y + imgH + 48;
      for (const line of _wrap2(ctx, T.species(sp.name), w - 8)) {
        ctx.fillText(line, x + w / 2, ty);
        ty += 40;
      }
      ctx.fillStyle = c('--muted');
      ctx.font = `500 28px ${font}`;
      const countText = countLabel ? countLabel(sp.count) : T.n(sp.count, '{n} photo', '{n} photos');
      ctx.fillText(countText, x + w / 2, ty + 2);
      ctx.textAlign = 'left';
    });
  }

  /** A blank card on `canvas`: the context, a CSS-colour reader and the UI font. */
  function _begin(canvas) {
    const css = getComputedStyle(document.documentElement);
    const c = (name) => css.getPropertyValue(name).trim();
    const font = getComputedStyle(document.body).fontFamily || 'sans-serif';
    canvas.width = CARD_W;
    canvas.height = CARD_H;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = c('--bg');
    ctx.fillRect(0, 0, CARD_W, CARD_H);
    ctx.textBaseline = 'alphabetic';
    return { ctx, c, font };
  }

  /** Draw a share card on `canvas` (1080 × 1350, the portrait size social apps use). */
  async function drawCard(canvas, s, kind) {
    const { ctx, c, font } = _begin(canvas);
    const crops = await Promise.all((s.top_by_photos || []).slice(0, 5).map(sp => _img(sp.crop)));
    const logo = await _img('logo.png');
    if (kind === 'top') _drawTop(ctx, c, font, s, crops); else _drawOverview(ctx, c, font, s, crops);
    _footer(ctx, c, font, logo);
  }

  async function saveCard(canvas, name) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.save_stats_card) return;
    try {
      const res = await api.save_stats_card(canvas.toDataURL('image/png'), name || null);
      if (res && res.success) showToast(T('Saved {name}.', { name: res.name }));
      else if (!(res && res.cancelled)) showToast(TEXT.saveFailed);
    } catch (e) {
      console.warn('[stats] save failed:', e);
      showToast(TEXT.saveFailed);
    }
  }

  window.KestrelStats = { load, open, culling, found, habits, overviewTiles, drawCard, milestoneCull, milestoneBlock, openAtShare, syncStatus, current: () => cached,
    // Drawing helpers shared with the Kestrel Rewind cards (js/rewind.js).
    card: { W: CARD_W, H: CARD_H, begin: _begin, img: _img, cover: _cover, fit: _fit, fitText: _fitText,
      footer: _footer, speciesGrid: _speciesGrid, wrapName: _wrap2, save: saveCard },
  };
})();
