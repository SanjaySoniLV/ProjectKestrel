// Settings > Stats: lifetime numbers across every folder the user has opened,
// and the share card (a PNG drawn on a canvas, saved through the bridge).
// The numbers come from photo_stats.py; folders are added as they are opened
// or analyzed, so the pane says how many folders it covers.
//
// Exposes window.KestrelStats. featureStat() and cardLines() are pure so they
// can be tested under Node.
(function () {
  'use strict';

  const TEXT = {
    title: T('Stats'),
    intro: T('Your bird photography across every folder you have opened in Kestrel. Share it as a picture.'),
    empty: T('Open or analyze a folder to see your stats here.'),
    loading: T('Loading…'),
    heroLead: T('You’ve taken'),
    species: T('Species'),
    scenes: T('Scenes'),
    burst: T('Photos per burst'),
    since: T('Photographing since'),
    top: T('Your most photographed birds'),
    save: T('Save image'),
    saveFailed: T('The image could not be saved.'),
    shareHint: T('The picture shows your numbers and species only, never where your photos are.'),
    cardLead: T('I’ve taken'),
    cardTop: T('Most photographed'),
  };
  const APP_NAME = 'Project Kestrel';
  const CARD_W = 1080;
  const CARD_H = 1350;

  let cached = null;

  async function load() {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.get_photo_stats) return null;
    try {
      const res = await api.get_photo_stats();
      cached = (res && res.success && res.stats) ? res.stats : null;
    } catch (e) {
      console.warn('[stats] could not load stats:', e);
      cached = null;
    }
    return cached;
  }

  const fmt = (n) => Number(n || 0).toLocaleString();
  const pct = (part, whole) => (whole > 0 ? Math.max(1, Math.round((100 * part) / whole)) : 0);

  /** One stat about how the user works, chosen by the features they use:
   *  favorites first, then culling, then star ratings. null when none apply. */
  function featureStat(s) {
    if (!s) return null;
    const birds = Number(s.bird_photos) || 0;
    const fav = Number(s.favorites) || 0;
    const acc = Number(s.accepted) || 0;
    const rej = Number(s.rejected) || 0;
    const rated = Number(s.rated) || 0;
    if (fav > 0 && birds > 0) {
      return { label: T('Favorited'), value: T('{pct}%', { pct: pct(fav, birds) }) };
    }
    if (acc > 0 && acc + rej >= 20) {
      return { label: T('Kept after culling'), value: T('1 in {n}', { n: Math.max(1, Math.round((acc + rej) / acc)) }) };
    }
    if (rated > 0 && birds > 0) {
      return { label: T('Rated'), value: T('{pct}%', { pct: pct(rated, birds) }) };
    }
    return null;
  }

  const year = (iso) => (/^\d{4}/.test(iso || '') ? iso.slice(0, 4) : '');

  /** The tiles shown in the pane and on the card, in order. */
  function cardLines(s) {
    const out = [
      { label: TEXT.species, value: fmt(s.species_count) },
      { label: TEXT.scenes, value: fmt(s.scenes) },
      { label: TEXT.burst, value: Number(s.avg_burst || 0).toLocaleString() },
    ];
    const f = featureStat(s);
    if (f) out.push(f);
    else if (year(s.first_taken)) out.push({ label: TEXT.since, value: year(s.first_taken) });
    return out;
  }

  // ── Pane ─────────────────────────────────────────────────────────────────

  const h = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  function renderPane(pane, s) {
    pane.replaceChildren(h('h4', 'settings-pane-title', TEXT.title), h('p', 'settings-pane-intro', TEXT.intro));
    if (!s || !(s.bird_photos > 0)) {
      pane.append(h('p', 'stats-empty', TEXT.empty));
      return;
    }
    const hero = h('div', 'stats-hero');
    hero.append(h('span', 'stats-hero-lead', TEXT.heroLead), h('span', 'stats-hero-num', fmt(s.bird_photos)),
      h('span', 'stats-hero-unit', T.n(s.bird_photos, 'bird photo', 'bird photos')));
    const tiles = h('div', 'stats-tiles');
    for (const t of cardLines(s)) {
      const tile = h('div', 'stats-tile');
      tile.append(h('span', 'stats-tile-value', t.value), h('span', 'stats-tile-label', t.label));
      tiles.append(tile);
    }
    pane.append(hero, tiles);
    if (s.top_species && s.top_species.length) {
      const list = h('ol', 'stats-top');
      for (const sp of s.top_species) {
        const li = h('li', 'stats-top-item');
        const img = h('img', 'stats-top-crop');
        img.alt = '';
        if (sp.crop) img.src = sp.crop; else img.classList.add('stats-top-crop--none');
        li.append(img, h('span', 'stats-top-name', T.species(sp.name)),
          h('span', 'stats-top-count', T.n(sp.scenes, '{n} scene', '{n} scenes')));
        list.append(li);
      }
      pane.append(h('h5', 'stats-subtitle', TEXT.top), list);
    }
    const share = h('div', 'stats-share');
    const preview = h('canvas', 'stats-card-preview');
    const side = h('div', 'stats-share-side');
    const btn = h('button', 'primary', TEXT.save);
    btn.type = 'button';
    btn.addEventListener('click', () => { void saveCard(preview); });
    side.append(btn, h('p', 'k-row-hint', TEXT.shareHint),
      h('p', 'k-row-hint', T.n(s.folders, 'Counts {n} folder. Open an older folder once to add it.', 'Counts {n} folders. Open an older folder once to add it.')));
    share.append(preview, side);
    pane.append(share);
    void drawCard(preview, s);
  }

  async function open() {
    const pane = document.getElementById('statsPane');
    if (!pane) return;
    pane.replaceChildren(h('h4', 'settings-pane-title', TEXT.title), h('p', 'stats-empty', TEXT.loading));
    renderPane(pane, await load());
  }

  // ── Share card ───────────────────────────────────────────────────────────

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

  /** Draw the share card on `canvas` (1080 × 1350, the portrait size social apps use). */
  async function drawCard(canvas, s) {
    const css = getComputedStyle(document.documentElement);
    const c = (name) => css.getPropertyValue(name).trim();
    const font = getComputedStyle(document.body).fontFamily || 'sans-serif';
    canvas.width = CARD_W;
    canvas.height = CARD_H;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = c('--bg');
    ctx.fillRect(0, 0, CARD_W, CARD_H);
    const pad = 72;
    const top = (s.top_species || []).slice(0, 5);
    const crops = await Promise.all(top.map(sp => _img(sp.crop)));
    const logo = await _img('logo.png');

    let y = pad;
    if (crops[0]) { _cover(ctx, crops[0], pad, y, CARD_W - 2 * pad, 340, 28); y += 340 + 44; } else y += 120;

    ctx.textBaseline = 'alphabetic';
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

    const tiles = cardLines(s);
    const gap = 20;
    const tw = (CARD_W - 2 * pad - gap * (tiles.length - 1)) / tiles.length;
    tiles.forEach((t, i) => {
      const x = pad + i * (tw + gap);
      ctx.fillStyle = c('--card');
      ctx.beginPath(); ctx.roundRect(x, y, tw, 130, 22); ctx.fill();
      ctx.fillStyle = c('--brand');
      _fitText(ctx, t.value, x + 24, y + 62, tw - 44, 50, 700, font);
      ctx.fillStyle = c('--muted');
      _fitText(ctx, t.label, x + 24, y + 104, tw - 44, 28, 500, font);
    });
    y += 130 + 44;

    if (top.length) {
      ctx.fillStyle = c('--muted');
      ctx.font = `600 30px ${font}`;
      ctx.fillText(TEXT.cardTop, pad, y + 24);
      y += 46;
      const row = 56;
      top.forEach((sp, i) => {
        const ry = y + i * (row + 10);
        if (crops[i]) _cover(ctx, crops[i], pad, ry, row, row, row / 2);
        ctx.fillStyle = c('--text');
        ctx.font = `600 34px ${font}`;
        ctx.fillText(_fit(ctx, `${i + 1}. ${T.species(sp.name)}`, CARD_W - 2 * pad - row - 260), pad + row + 24, ry + 40);
        ctx.fillStyle = c('--muted');
        ctx.font = `500 28px ${font}`;
        const n = T.n(sp.scenes, '{n} scene', '{n} scenes');
        ctx.fillText(n, CARD_W - pad - ctx.measureText(n).width, ry + 40);
      });
    }

    const fy = CARD_H - 56;
    if (logo) ctx.drawImage(logo, pad, fy - 44, 52, 52);
    ctx.fillStyle = c('--text-2');
    ctx.font = `600 32px ${font}`;
    ctx.fillText(APP_NAME, pad + (logo ? 68 : 0), fy);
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

  window.KestrelStats = { load, open, featureStat, cardLines, drawCard, current: () => cached };
})();
