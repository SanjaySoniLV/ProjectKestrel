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
  };
  const CARD_W = 1080;
  const CARD_H = 1350;

  let cached = null;
  let folders = [];
  let topMode = 'photos';
  let cardKind = 'overview';

  async function load() {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.get_photo_stats) return null;
    try {
      const res = await api.get_photo_stats();
      cached = (res && res.success && res.stats) ? res.stats : null;
      folders = (res && Array.isArray(res.folders)) ? res.folders : [];
    } catch (e) {
      console.warn('[stats] could not load stats:', e);
      cached = null;
    }
    return cached;
  }

  const fmt = (n) => Number(n || 0).toLocaleString();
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
    const out = [{ key: 'burst', label: TEXT.burst, value: Number(s.avg_burst || 0).toLocaleString() }];
    if (s.avg_shoot > 0) out.push({ key: 'shoot', label: TEXT.shoot, value: fmt(s.avg_shoot) });
    if (s.compute_hours > 0) out.push({ key: 'hours', label: TEXT.hours, value: Number(s.compute_hours).toLocaleString() });
    if (year(s.first_taken)) out.push({ key: 'since', label: TEXT.since, value: year(s.first_taken) });
    return out;
  }

  /** The four tiles on the overview card: species, then the most telling culling number. */
  function overviewTiles(s) {
    const out = [{ label: TEXT.species, value: fmt(s.species_count) }];
    const cull = culling(s).filter(t => t.key !== 'editor');
    const rej = cull.find(t => t.key === 'rejected');
    if (rej) out.push({ label: TEXT.rejected, value: T('{pct}%', { pct: pct(s.rejected, s.photos) }) });
    const fav = cull.find(t => t.key === 'favorites');
    if (fav) out.push({ label: TEXT.favorites, value: fav.value });
    out.push({ label: TEXT.burst, value: Number(s.avg_burst || 0).toLocaleString() });
    if (out.length < 4 && s.birds_detected > 0) out.splice(1, 0, { label: TEXT.birdsDetected, value: fmt(s.birds_detected) });
    return out.slice(0, 4);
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

  function renderPane(pane, s) {
    pane.replaceChildren(h('h4', 'settings-pane-title', TEXT.title), h('p', 'settings-pane-intro', TEXT.intro));
    if (!s || !(s.photos > 0 || s.processed > 0)) {
      pane.append(h('p', 'stats-empty', TEXT.empty));
      if (folders.length) pane.append(folderList());
      return;
    }
    const hero = h('div', 'stats-hero');
    hero.append(h('span', 'stats-hero-lead', TEXT.processedLead), h('span', 'stats-hero-num', fmt(s.processed || s.photos)),
      h('span', 'stats-hero-unit', T.n(s.processed || s.photos, 'photo', 'photos')));
    if (s.compute_hours > 0) {
      hero.append(h('span', 'stats-hero-sub', T('{hours} hours of analysis on your computer', { hours: Number(s.compute_hours).toLocaleString() })));
    }
    pane.append(hero);
    const cull = culling(s);
    if (cull.length) section(pane, TEXT.culling, tiles(cull));
    const foundSec = [tiles(found(s))];
    if ((s.top_by_photos || []).length) foundSec.push(topList(s));
    section(pane, TEXT.found, ...foundSec);
    section(pane, TEXT.habits, tiles(habits(s)));
    if (s.bird_photos > 0) section(pane, TEXT.share, shareBlock(s));
    pane.append(folderList());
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
    const pad = 72;
    const top = s.top_by_photos || [];
    let y = pad;
    if (crops[0]) { _cover(ctx, crops[0], pad, y, CARD_W - 2 * pad, 340, 28); y += 340 + 44; } else y += 120;
    ctx.fillStyle = c('--muted');
    ctx.font = `500 38px ${font}`;
    ctx.fillText(TEXT.cardLead, pad, y + 30);
    ctx.fillStyle = c('--text');
    ctx.font = `700 120px ${font}`;
    const num = fmt(s.bird_photos);
    ctx.fillText(num, pad - 4, y + 150);
    const numW = ctx.measureText(num).width;
    ctx.font = `500 44px ${font}`;
    ctx.fillStyle = c('--text-2');
    ctx.fillText(_fit(ctx, T.n(s.bird_photos, 'bird photo', 'bird photos'), CARD_W - 2 * pad - numW - 24), pad + numW + 20, y + 150);
    y += 190;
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

  function _drawTop(ctx, c, font, s, crops) {
    const pad = 72;
    ctx.fillStyle = c('--text');
    _fitText(ctx, TEXT.cardTopTitle, pad, pad + 56, CARD_W - 2 * pad, 56, 700, font);
    const row = 196, gap = 22;
    let y = pad + 104;
    (s.top_by_photos || []).forEach((sp, i) => {
      ctx.fillStyle = c('--card');
      ctx.beginPath(); ctx.roundRect(pad, y, CARD_W - 2 * pad, row, 28); ctx.fill();
      if (crops[i]) _cover(ctx, crops[i], pad + 16, y + 16, row - 32, row - 32, 22);
      const tx = pad + row + 12;
      ctx.fillStyle = c('--brand');
      ctx.font = `700 44px ${font}`;
      ctx.fillText(`#${i + 1}`, tx, y + 76);
      ctx.fillStyle = c('--text');
      _fitText(ctx, T.species(sp.name), tx + 86, y + 76, CARD_W - pad - tx - 110, 44, 700, font);
      ctx.fillStyle = c('--text-2');
      ctx.font = `500 36px ${font}`;
      ctx.fillText(T.n(sp.count, '{n} photo', '{n} photos'), tx, y + 140);
      y += row + gap;
    });
  }

  /** Draw a share card on `canvas` (1080 × 1350, the portrait size social apps use). */
  async function drawCard(canvas, s, kind) {
    const css = getComputedStyle(document.documentElement);
    const c = (name) => css.getPropertyValue(name).trim();
    const font = getComputedStyle(document.body).fontFamily || 'sans-serif';
    canvas.width = CARD_W;
    canvas.height = CARD_H;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = c('--bg');
    ctx.fillRect(0, 0, CARD_W, CARD_H);
    ctx.textBaseline = 'alphabetic';
    const crops = await Promise.all((s.top_by_photos || []).slice(0, 5).map(sp => _img(sp.crop)));
    const logo = await _img('logo.png');
    if (kind === 'top') _drawTop(ctx, c, font, s, crops); else _drawOverview(ctx, c, font, s, crops);
    _footer(ctx, c, font, logo);
  }

  async function saveCard(canvas) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.save_stats_card) return;
    try {
      const res = await api.save_stats_card(canvas.toDataURL('image/png'));
      if (res && res.success) showToast(T('Saved {name}.', { name: res.name }));
      else if (!(res && res.cancelled)) showToast(TEXT.saveFailed);
    } catch (e) {
      console.warn('[stats] save failed:', e);
      showToast(TEXT.saveFailed);
    }
  }

  window.KestrelStats = { load, open, culling, found, habits, overviewTiles, drawCard, current: () => cached };
})();
