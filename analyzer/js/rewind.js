// Kestrel Rewind: one year of the user's photography as a set of share cards
// (1080 × 1350 PNGs), opened from Settings > Stats or the December prompt.
// The numbers come from rewind.py; card drawing reuses KestrelStats.card.
//
// Exposes window.KestrelRewind. panels() and monthName() read only their
// arguments, so they can be tested under Node.
(function () {
  'use strict';

  const TEXT = {
    title: T('Kestrel Rewind'),
    entryLead: T('Your year in birds, ready to share.'),
    open: T('Open your Rewind'),
    build: T('Add folders'),
    buildHint: T('Photo stats are new in this version, so Kestrel counts a folder once you open it. Your Rewind includes every folder you have opened since the update. To add many at once, choose a folder that holds them.'),
    counting: T('Counting folders…'),
    prev: T('Previous card'),
    next: T('Next card'),
    save: T('Save image'),
    saveAll: T('Save all'),
    close: T('Close'),
    empty: T('No bird photos from this year yet. Open the folders you took this year and Kestrel adds them to your Rewind.'),
    noticeBody: T('See statistics for this year: which birds you photographed the most, how you culled, and more.'),
    noticeOpen: T('Open Kestrel Rewind'),
    saveFailed: T('The images could not be saved.'),
    birdPhotos: T('Bird photos'),
    photosTaken: T('Photos taken'),
    species: T('Species seen'),
    daysOut: T('Days out'),
    topMonth: T('Busiest month'),
    mostPhotographed: T('Most photographed'),
    kept: T('Kept'),
    rejected: T('Rejected'),
    favorites: T('Favorites'),
  };
  const DISMISSED_KEY = 'rewind_prompt_dismissed_year';
  const OPENED_KEY = 'rewind_opened_year';

  let data = null;        // the get_rewind result
  let index = 0;
  let dlg = null;
  let preview = null;
  let crops = [];
  let sceneCrops = [];

  const h = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const fmt = (n) => T.number(Number(n || 0));
  const pct = (part, whole) => (whole > 0 && part > 0 ? Math.max(1, Math.round((100 * part) / whole)) : 0);
  const api = () => window.pywebview && window.pywebview.api;

  function monthName(m, style) {
    try {
      return new Intl.DateTimeFormat(T.lang || 'en', { month: style || 'long', timeZone: 'UTC' })
        .format(new Date(Date.UTC(2001, m - 1, 1)));
    } catch (e) {
      return String(m);
    }
  }

  function dayName(iso) {
    try {
      const [y, m, d] = iso.split('-').map(Number);
      return new Intl.DateTimeFormat(T.lang || 'en', { month: 'long', day: 'numeric', timeZone: 'UTC' })
        .format(new Date(Date.UTC(y, m - 1, d)));
    } catch (e) {
      return iso;
    }
  }

  /** The cards a year gets, in order. A card with nothing to say is left out. */
  function panels(r) {
    if (!r || !(r.bird_photos > 0)) return [];
    const out = ['intro'];
    if (r.species_count > 0 && (r.top_by_photos || []).length) out.push('species');
    if ((r.top_by_scenes || []).length) out.push('scenes');
    if (r.top_month > 0) out.push('months');
    if (r.days_out > 0) out.push('days');
    if (r.accepted > 0 || r.rejected > 0 || r.favorites > 0) out.push('culling');
    out.push('summary');
    return out;
  }

  // ── Cards ────────────────────────────────────────────────────────────────

  function _tile(K, ctx, c, font, t, x, y, w, hgt) {
    ctx.fillStyle = c('--card');
    ctx.beginPath(); ctx.roundRect(x, y, w, hgt, 22); ctx.fill();
    ctx.fillStyle = c('--brand');
    K.fitText(ctx, t.value, x + 26, y + hgt / 2 + 6, w - 48, 58, 700, font);
    ctx.fillStyle = c('--muted');
    K.fitText(ctx, t.label, x + 26, y + hgt / 2 + 50, w - 48, 28, 500, font);
  }

  function _tiles(K, ctx, c, font, list, y, hgt) {
    const pad = 72, gap = 20;
    const tw = (K.W - 2 * pad - gap * (list.length - 1)) / list.length;
    list.forEach((t, i) => _tile(K, ctx, c, font, t, pad + i * (tw + gap), y, tw, hgt));
  }

  /** Tiles stacked in one column of the given box. */
  function _tileColumn(K, ctx, c, font, list, x, y, w, hgt) {
    const gap = 20;
    const th = (hgt - gap * (list.length - 1)) / list.length;
    list.forEach((t, i) => _tile(K, ctx, c, font, t, x, y + i * (th + gap), w, th));
  }

  function _bigNumber(K, ctx, c, font, value, unit, y) {
    const pad = 72;
    ctx.fillStyle = c('--text');
    ctx.font = `700 150px ${font}`;
    ctx.fillText(value, pad - 6, y);
    const w = ctx.measureText(value).width;
    ctx.fillStyle = c('--text-2');
    ctx.font = `500 46px ${font}`;
    ctx.fillText(K.fit(ctx, unit, K.W - 2 * pad - w - 24), pad + w + 20, y);
  }

  function _intro(K, ctx, c, font, r) {
    const pad = 72, side = 700, gap = 24;
    const tiles = [
      { value: fmt(r.photos), label: TEXT.photosTaken },
      // Species are counted from the model's IDs, so the count is approximate.
      { value: T('~{n}', { n: fmt(r.species_count) }), label: TEXT.species },
      { value: fmt(r.days_out), label: TEXT.daysOut },
    ];
    let y = pad;
    // crops[0] is the stored thumbnail of the year's most-photographed species.
    // A square frame keeps the whole bird; the tiles stand beside it.
    if (crops[0]) {
      K.cover(ctx, crops[0], pad, y, side, side, 32);
      _tileColumn(K, ctx, c, font, tiles, pad + side + gap, y, K.W - 2 * pad - side - gap, side);
      y += side + 92;
    } else {
      y += 48;
    }
    ctx.fillStyle = c('--muted');
    K.fitText(ctx, T('My {year} in birds', { year: r.year }), pad, y, K.W - 2 * pad, 52, 600, font);
    _bigNumber(K, ctx, c, font, fmt(r.bird_photos), T.n(r.bird_photos, 'bird photo', 'bird photos'), y + 165);
    if (!crops[0]) _tiles(K, ctx, c, font, tiles, y + 225, 160);
  }

  function _species(K, ctx, c, font, r) {
    K.speciesGrid(ctx, c, font, T('My top species of {year}', { year: r.year }),
      T.n(r.species_count, 'About {n} species in all', 'About {n} species in all'), r.top_by_photos || [], crops);
  }

  function _scenes(K, ctx, c, font, r) {
    K.speciesGrid(ctx, c, font, T('The species I saw most often in {year}', { year: r.year }),
      '', r.top_by_scenes || [], sceneCrops, (n) => T.n(n, '{n} scene', '{n} scenes'));
  }

  function _months(K, ctx, c, font, r) {
    const pad = 72;
    const top = r.top_month;
    ctx.fillStyle = c('--text');
    K.fitText(ctx, T('My busiest month was {month}', { month: monthName(top) }), pad, pad + 56, K.W - 2 * pad, 56, 700, font);
    ctx.fillStyle = c('--muted');
    K.fitText(ctx, T.n(r.months[top - 1], '{n} bird photo that month', '{n} bird photos that month'),
      pad, pad + 108, K.W - 2 * pad, 34, 500, font);
    const max = Math.max(...r.months, 1);
    const gap = 14, base = 1130, chartH = 820;
    const bw = (K.W - 2 * pad - 11 * gap) / 12;
    r.months.forEach((n, i) => {
      const x = pad + i * (bw + gap);
      const bh = n > 0 ? Math.max(10, (chartH * n) / max) : 4;
      ctx.globalAlpha = i === top - 1 ? 1 : 0.28;
      ctx.fillStyle = i === top - 1 ? c('--brand') : c('--text-2');
      ctx.beginPath(); ctx.roundRect(x, base - bh, bw, bh, 12); ctx.fill();
      ctx.globalAlpha = 1;
      ctx.textAlign = 'center';
      ctx.fillStyle = i === top - 1 ? c('--text') : c('--muted');
      ctx.font = `600 28px ${font}`;
      ctx.fillText(monthName(i + 1, 'narrow'), x + bw / 2, base + 44);
      ctx.textAlign = 'left';
    });
  }

  /** One row per month, one square per day; brighter squares had more bird photos. */
  function _calendar(K, ctx, c, font, r, y) {
    const pad = 72, gap = 5, label = 44;
    const cell = (K.W - 2 * pad - label - 30 * gap) / 31;
    const counts = r.days || {};
    const max = Math.max(1, ...Object.values(counts));
    for (let m = 1; m <= 12; m++) {
      const yy = y + (m - 1) * (cell + gap);
      ctx.fillStyle = c('--muted');
      ctx.font = `600 ${Math.round(cell * 0.8)}px ${font}`;
      ctx.fillText(monthName(m, 'narrow'), pad, yy + cell * 0.82);
      const len = new Date(Date.UTC(Number(r.year), m, 0)).getUTCDate();
      for (let d = 1; d <= len; d++) {
        const n = counts[`${r.year}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`] || 0;
        ctx.globalAlpha = n ? 0.35 + 0.65 * Math.sqrt(n / max) : 1;
        ctx.fillStyle = n ? c('--brand') : c('--card');
        ctx.beginPath(); ctx.roundRect(pad + label + (d - 1) * (cell + gap), yy, cell, cell, 4); ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
    return y + 12 * (cell + gap);
  }

  function _days(K, ctx, c, font, r) {
    const pad = 72;
    ctx.fillStyle = c('--text');
    K.fitText(ctx, T.n(r.days_out, 'I went out birding on {n} day', 'I went out birding on {n} days'),
      pad, pad + 56, K.W - 2 * pad, 56, 700, font);
    const below = _calendar(K, ctx, c, font, r, pad + 110);
    const rows = [];
    if (r.biggest_day) {
      rows.push([dayName(r.biggest_day.date),
        T.n(r.biggest_day.bird_photos, 'My biggest day: {n} bird photo', 'My biggest day: {n} bird photos')]);
    }
    if (r.longest_streak > 1) {
      rows.push([T.n(r.longest_streak, '{n} day', '{n} days'), T('My longest run of days in a row')]);
    }
    rows.push([fmt(Math.round(r.bird_photos / Math.max(1, r.days_out))), T('Bird photos per day out')]);
    let y = below + 130;
    for (const [value, label] of rows) {
      ctx.fillStyle = c('--brand');
      K.fitText(ctx, value, pad, y, K.W - 2 * pad, 84, 700, font);
      ctx.fillStyle = c('--text-2');
      K.fitText(ctx, label, pad, y + 50, K.W - 2 * pad, 34, 500, font);
      y += 175;
    }
  }

  function _culling(K, ctx, c, font, r) {
    const pad = 72;
    ctx.fillStyle = c('--text');
    K.fitText(ctx, T('How I culled in {year}', { year: r.year }), pad, pad + 56, K.W - 2 * pad, 56, 700, font);
    const rows = [];
    if (r.accepted > 0) rows.push([TEXT.kept, r.accepted]);
    if (r.rejected > 0) rows.push([TEXT.rejected, r.rejected]);
    if (r.favorites > 0) rows.push([TEXT.favorites, r.favorites]);
    let y = 300;
    for (const [label, n] of rows) {
      ctx.fillStyle = c('--card');
      ctx.beginPath(); ctx.roundRect(pad, y - 120, K.W - 2 * pad, 220, 28); ctx.fill();
      ctx.fillStyle = c('--brand');
      K.fitText(ctx, fmt(n), pad + 40, y, 520, 110, 700, font);
      ctx.fillStyle = c('--text');
      K.fitText(ctx, label, pad + 40, y + 60, 520, 40, 600, font);
      ctx.fillStyle = c('--muted');
      ctx.textAlign = 'right';
      K.fitText(ctx, T('{pct}% of my photos', { pct: pct(n, r.photos) }), K.W - pad - 40, y, 360, 40, 500, font);
      ctx.textAlign = 'left';
      y += 260;
    }
  }

  function _summary(K, ctx, c, font, r) {
    const pad = 72;
    ctx.fillStyle = c('--text');
    K.fitText(ctx, T('My {year} in birds', { year: r.year }), pad, pad + 64, K.W - 2 * pad, 72, 700, font);
    _tiles(K, ctx, c, font, [
      { value: fmt(r.bird_photos), label: TEXT.birdPhotos },
      { value: fmt(r.species_count), label: TEXT.species },
    ], pad + 120, 190);
    _tiles(K, ctx, c, font, [
      { value: fmt(r.days_out), label: TEXT.daysOut },
      { value: r.top_month ? monthName(r.top_month) : '–', label: TEXT.topMonth },
    ], pad + 330, 190);
    const first = (r.top_by_photos || [])[0];
    if (!first) return;
    const y = pad + 580, side = 440;
    ctx.fillStyle = c('--muted');
    K.fitText(ctx, TEXT.mostPhotographed, pad, y, K.W - 2 * pad, 34, 600, font);
    if (crops[0]) K.cover(ctx, crops[0], pad, y + 30, side, side, 28);
    const tx = crops[0] ? pad + side + 40 : pad;
    ctx.fillStyle = c('--text');
    ctx.font = `700 56px ${font}`;
    const lines = K.wrapName(ctx, T.species(first.name), K.W - pad - tx);
    let ty = y + 30 + side / 2 - (lines.length - 1) * 33;
    for (const line of lines) {
      ctx.fillText(line, tx, ty);
      ty += 66;
    }
    ctx.fillStyle = c('--muted');
    ctx.font = `500 34px ${font}`;
    ctx.fillText(T.n(first.count, '{n} photo', '{n} photos'), tx, ty - 8);
  }

  const DRAW = { intro: _intro, species: _species, scenes: _scenes, months: _months, days: _days, culling: _culling, summary: _summary };

  /** Each card gets its own colours (tokens in css/base.css); the shared
   *  drawing helpers read them through the same names they always use. */
  function _palette(kind) {
    // Card colours are the tokens in base.css. The scene card shares the species pair.
    return kind === 'scenes' ? 'species' : kind;
  }

  function _theme(base, kind) {
    const tone = _palette(kind);
    const map = {
      '--brand': `--rewind-${tone}-accent`, '--card': '--rewind-tile', '--text': '--rewind-text',
      '--text-2': '--rewind-text-2', '--muted': '--rewind-muted',
    };
    return (name) => base(map[name] || name);
  }

  function _backdrop(K, ctx, c, kind) {
    const tone = _palette(kind);
    const g = ctx.createLinearGradient(0, 0, K.W, K.H);
    g.addColorStop(0, c(`--rewind-${tone}-a`));
    g.addColorStop(1, c(`--rewind-${tone}-b`));
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, K.W, K.H);
    // A few soft rings, placed the same way each time so a card always looks alike.
    ctx.save();
    ctx.globalAlpha = 0.10;
    ctx.strokeStyle = c('--rewind-text');
    ctx.lineWidth = 46;
    const seed = tone.length * 97;
    for (let i = 0; i < 3; i++) {
      const x = ((seed * (i + 3) * 131) % K.W);
      const y = ((seed * (i + 5) * 71) % K.H);
      ctx.beginPath(); ctx.arc(x, y, 180 + i * 110, 0, Math.PI * 2); ctx.stroke();
    }
    ctx.restore();
  }

  async function draw(canvas, r, kind) {
    const K = window.KestrelStats.card;
    const begun = K.begin(canvas);
    const { ctx, font } = begun;
    const c = _theme(begun.c, kind);
    _backdrop(K, ctx, begun.c, kind);
    DRAW[kind](K, ctx, c, font, r);
    K.footer(ctx, c, font, await K.img('logo.png'));
    ctx.fillStyle = c('--muted');
    ctx.font = `500 28px ${font}`;
    ctx.textAlign = 'right';
    ctx.fillText(T('Kestrel Rewind {year}', { year: r.year }), K.W - 72, K.H - 56);
    ctx.textAlign = 'left';
  }

  // ── Viewer ───────────────────────────────────────────────────────────────

  async function load(year) {
    const a = api();
    if (!a || !a.get_rewind) return null;
    try {
      const res = await a.get_rewind(year || null);
      data = res && res.success ? res : null;
    } catch (e) {
      console.warn('[rewind] could not load:', e);
      data = null;
    }
    const r = data && data.rewind;
    const img = (sp) => window.KestrelStats.card.img(sp.crop);
    crops = await Promise.all(((r && r.top_by_photos) || []).slice(0, 5).map(img));
    sceneCrops = await Promise.all(((r && r.top_by_scenes) || []).slice(0, 5).map(img));
    return data;
  }

  function _ensureDialog() {
    if (dlg) return dlg;
    dlg = h('dialog', 'kdlg kdlg--flex rewind-dlg');
    dlg.tabIndex = -1;
    dlg.setAttribute('aria-label', TEXT.title);
    dlg.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
      if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
    });
    document.body.append(dlg);
    return dlg;
  }

  function render() {
    const r = data && data.rewind;
    const list = panels(r);
    const head = h('div', 'rewind-head');
    head.append(h('h3', '', TEXT.title));
    const years = (data && data.years) || [];
    if (years.length > 1) {
      const sel = h('select', 'rewind-year');
      for (const y of years) {
        const o = h('option', '', y);
        o.value = y;
        o.selected = r && r.year === y;
        sel.append(o);
      }
      sel.addEventListener('change', async () => { await load(sel.value); index = 0; render(); });
      head.append(sel);
    }
    const x = h('button', 'k-btn--icon rewind-x');
    x.type = 'button';
    x.title = TEXT.close;
    x.setAttribute('aria-label', TEXT.close);
    x.append(Object.assign(h('i', 'k-icon k-icon--x'), { ariaHidden: 'true' }));
    x.addEventListener('click', () => dlg.close());
    head.append(x);
    const body = h('div', 'rewind-body');
    if (!list.length) {
      body.append(h('p', 'stats-empty', TEXT.empty));
      dlg.replaceChildren(head, body);
      return;
    }
    index = Math.min(index, list.length - 1);
    const count = h('p', 'rewind-count', T('{i} of {n}', { i: index + 1, n: list.length }));
    const coverage = h('p', 'k-row-hint rewind-coverage', T.n(
      Number(r.folders) || 0,
      'This Rewind reflects data from {n} folder with images taken in {year}.',
      'This Rewind reflects data from {n} folders with images taken in {year}.',
      { year: r.year }));
    const stage = h('div', 'rewind-stage');
    const prev = h('button', 'rewind-arrow', '<');
    const next = h('button', 'rewind-arrow', '>');
    prev.type = next.type = 'button';
    prev.setAttribute('aria-label', TEXT.prev);
    next.setAttribute('aria-label', TEXT.next);
    prev.disabled = index === 0;
    next.disabled = index === list.length - 1;
    prev.addEventListener('click', () => step(-1));
    next.addEventListener('click', () => step(1));
    preview = h('canvas', 'rewind-card');
    stage.append(prev, preview, next);
    const actions = h('div', 'rewind-actions');
    const save = h('button', 'primary', TEXT.save);
    save.type = 'button';
    save.addEventListener('click', () => window.KestrelStats.card.save(preview, `kestrel-rewind-${r.year}-${index + 1}.png`));
    const all = h('button', '', TEXT.saveAll);
    all.type = 'button';
    all.addEventListener('click', () => { void saveAll(r, list); });
    actions.append(save, all);
    body.append(count, coverage, stage, actions);
    dlg.replaceChildren(head, body);
    void draw(preview, r, list[index]);
    if (dlg.open) dlg.focus();
  }

  function step(d) {
    const list = panels(data && data.rewind);
    const i = index + d;
    if (i < 0 || i >= list.length) return;
    index = i;
    render();
  }

  async function saveAll(r, list) {
    const a = api();
    if (!a || !a.save_rewind_cards) return;
    const urls = [];
    for (const kind of list) {
      const cv = document.createElement('canvas');
      await draw(cv, r, kind);
      urls.push(cv.toDataURL('image/png'));
    }
    try {
      const res = await a.save_rewind_cards(urls, r.year);
      if (res && res.success) showToast(T.n(res.count, 'Saved {n} image.', 'Saved {n} images.'));
      else if (!(res && res.cancelled)) showToast(TEXT.saveFailed);
    } catch (e) {
      console.warn('[rewind] save all failed:', e);
      showToast(TEXT.saveFailed);
    }
  }

  async function open(year) {
    const prompted = promptYear(new Date());
    if (prompted) _remember(OPENED_KEY, prompted);
    _hideNotice();
    await load(year);
    index = 0;
    _ensureDialog();
    render();
    if (!dlg.open) dlg.showModal();
  }

  // ── Counting a library ───────────────────────────────────────────────────

  /** Pick a folder, count every analyzed folder in it, then open the Rewind.
   *  `status` (optional) is an element that shows the progress. */
  async function build(status) {
    const a = api();
    if (!a || !a.choose_directory || !a.build_rewind) return;
    const path = await a.choose_directory();
    if (!path) return;
    const res = await a.build_rewind(path);
    if (!res || !res.success) { showToast(TEXT.saveFailed); return; }
    const show = (b) => {
      if (!status) return;
      status.textContent = b.found ? T('{done} of {found} folders counted', { done: fmt(b.done), found: fmt(b.found) }) : TEXT.counting;
    };
    for (;;) {
      const st = await a.get_rewind_build_status();
      const b = (st && st.build) || {};
      show(b);
      if (!b.running) {
        if (status) status.textContent = '';
        showToast(T.n(b.found || 0, 'Counted {n} analyzed folder.', 'Counted {n} analyzed folders.'));
        break;
      }
      await new Promise(res2 => setTimeout(res2, 700));
    }
    if (window.KestrelStats) await window.KestrelStats.load();
    await open();
  }

  /** The Rewind block at the top of Settings > Stats. */
  function entry(year) {
    const wrap = h('div', 'rewind-entry');
    const text = h('div', 'rewind-entry-text');
    text.append(h('strong', '', year ? T('Kestrel Rewind {year}', { year }) : TEXT.title),
      h('span', 'k-row-hint', TEXT.entryLead));
    const btns = h('div', 'rewind-entry-btns');
    const openBtn = h('button', 'primary', TEXT.open);
    openBtn.type = 'button';
    openBtn.addEventListener('click', () => { void open(); });
    const buildBtn = h('button', 'k-btn--quiet', TEXT.build);
    buildBtn.type = 'button';
    buildBtn.title = TEXT.buildHint;
    const status = h('span', 'k-row-hint rewind-status');
    buildBtn.addEventListener('click', () => { void build(status); });
    btns.append(openBtn, buildBtn);
    wrap.append(text, btns, status);
    return wrap;
  }

  // ── December prompt ──────────────────────────────────────────────────────

  /** The year a prompt today is about: December looks at this year, early
   *  January at the one that just ended. Other dates get no prompt. */
  function promptYear(now) {
    const m = now.getMonth(), d = now.getDate();
    if (m === 11) return String(now.getFullYear());
    if (m === 0 && d <= 15) return String(now.getFullYear() - 1);
    return '';
  }

  /** True while this year's notice should still appear. Showing it does not count. */
  function noticeDue(year, dismissed, opened) {
    return !!(year && dismissed !== year && opened !== year);
  }

  function _remember(key, year) {
    const s = loadSettings();
    s[key] = year;
    saveSettings(s);
    const a = api();
    if (!a || !a.save_settings_data) return;
    Promise.resolve(a.save_settings_data(s)).catch((e) => console.warn('[rewind] could not save the notice:', e));
  }

  let noticeEl = null;
  let noticeTimer = 0;

  function _hideNotice() {
    if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = 0; }
    if (noticeEl) {
      if (noticeEl._toastObs) noticeEl._toastObs.disconnect();
      noticeEl.remove();
      noticeEl = null;
    }
  }

  /** Bottom-right, just above #toastContainer, so a toast does not cover it.
   *  Dialogs stay above this (z-index 9000 vs 11000). */
  function _liftNotice(el) {
    const place = () => {
      const stack = document.getElementById('toastContainer');
      let bottom = 18;
      if (stack && stack.children.length) {
        const top = stack.getBoundingClientRect().top;
        if (top < window.innerHeight) bottom = Math.max(18, Math.round(window.innerHeight - top) + 8);
      }
      el.style.bottom = bottom + 'px';
    };
    place();
    const stack = document.getElementById('toastContainer');
    if (!stack || typeof MutationObserver === 'undefined') return;
    const obs = new MutationObserver(place);
    obs.observe(stack, { childList: true });
    el._toastObs = obs;
  }

  function showNotice(year) {
    _hideNotice();
    const el = h('div', 'rewind-notice');
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    const top = h('div', 'rewind-notice-top');
    top.append(h('strong', '', T('View your {year} Kestrel Rewind!', { year })));
    const close = h('button', 'k-btn--icon');
    close.type = 'button';
    close.setAttribute('aria-label', TEXT.close);
    close.append(Object.assign(h('i', 'k-icon k-icon--x'), { ariaHidden: 'true' }));
    close.addEventListener('click', () => { _hideNotice(); _remember(DISMISSED_KEY, year); });
    top.append(close);
    const openBtn = h('button', 'primary', TEXT.noticeOpen);
    openBtn.type = 'button';
    openBtn.addEventListener('click', () => {
      _hideNotice();
      _remember(OPENED_KEY, year);
      if (typeof showSettings === 'function') showSettings('stats');
    });
    el.append(top, h('p', '', TEXT.noticeBody), openBtn);
    document.body.append(el);
    _liftNotice(el);
    noticeEl = el;
    noticeTimer = setTimeout(() => _hideNotice(), 5000);
  }

  async function maybePrompt() {
    const year = promptYear(new Date());
    if (!noticeDue(year, getSetting(DISMISSED_KEY, ''), getSetting(OPENED_KEY, ''))) return;
    if (document.querySelector('dialog[open]')) return;
    const stats = window.KestrelStats ? await window.KestrelStats.load() : null;
    if (!stats || !(stats.bird_photos > 0)) return;
    if (!noticeDue(year, getSetting(DISMISSED_KEY, ''), getSetting(OPENED_KEY, ''))) return;
    showNotice(year);
  }

  setTimeout(() => { void maybePrompt(); }, 5000);

  window.KestrelRewind = { open, build, entry, panels, monthName, promptYear, draw, maybePrompt, noticeDue };
})();
