// Videos on the timeline. A video that sits beside a folder's photos shows up
// as a "video scene" card at its capture time, and opens full screen in its
// own viewer. Videos are read-only: Kestrel never moves, renames or writes
// metadata to them, and they are not part of `rows`, so Cull mode, ratings,
// exports and metadata writes never see them. A favorite is kept in
// .kestrel/kestrel_videos.json through the bridge (video_bridge.py), not in
// the file.
//
// The bridge lists each folder's videos (list_folder_videos) and issues a
// local /media/<token> URL to play one (video_stream_url). Card thumbnails
// are the paused video element, since Kestrel has no video decoder of its
// own.
(function () {
  const TEXT = {
    video: () => T('Video'),
    count: (n) => T.n(n, '{n} video', '{n} videos'),
    show: () => T('Show videos'),
    showTitle: () => T('Show the videos in your folders on the timeline. Kestrel only shows them and never changes them.'),
    close: () => T('Close'),
    prev: () => T('Previous video'),
    next: () => T('Next video'),
    cantPlay: () => T('This video format can’t play inside Kestrel.'),
    openPlayer: () => T('Open in your video player'),
    openFailed: () => T('Could not open the video.'),
    gone: () => T('This video is no longer in the folder.'),
    readOnly: () => T('Kestrel shows your videos but never changes, moves or tags them.'),
    feedback: () => T('Ideas for how Kestrel should handle videos? Send feedback'),
    feedbackPrefill: () => T('An idea for videos: '),
    favFailed: () => T('Could not save the favorite. Check that Kestrel can write to this folder.'),
  };
  const SHOW_KEY = 'showVideos';
  const RESCAN_MS = 5 * 60 * 1000;
  // A load failure lists the folder again, but not more often than this, so a
  // file that exists and still fails (an unsupported codec) can't loop.
  const RECHECK_MIN_MS = 10 * 1000;

  const api = () => (typeof hasPywebviewApi !== 'undefined' && hasPywebviewApi ? window.pywebview?.api : null);
  const _byRoot = new Map(); // root -> { at, videos, pending }
  const _streams = new Map(); // key -> Promise<url | null>

  function enabled() {
    const cb = document.getElementById('showVideos');
    return cb ? cb.checked : !!getSetting(SHOW_KEY, true);
  }

  /** The folder's videos as last listed; starts a (re)scan when due. */
  function listFor(root) {
    const bridge = api();
    if (!root || !bridge?.list_folder_videos) return [];
    let e = _byRoot.get(root);
    if (!e) { e = { at: 0, videos: [], pending: null, ok: false }; _byRoot.set(root, e); }
    if (!e.pending && Date.now() - e.at > RESCAN_MS) {
      e.pending = Promise.resolve(bridge.list_folder_videos(root))
        .then((res) => {
          const next = res?.success ? (res.videos || []) : [];
          e.ok = !!res?.success;
          const changed = JSON.stringify(next) !== JSON.stringify(e.videos);
          e.videos = next;
          if (changed && typeof renderScenes === 'function') renderScenes();
        })
        .catch((err) => { console.warn('[videos] listing failed', root, err); })
        .finally(() => { e.at = Date.now(); e.pending = null; });
    }
    return e.videos;
  }

  /**
   * A video failed to load: list its folder again now rather than at the next
   * rescan, so a video deleted outside Kestrel leaves the timeline. Videos have
   * no database rows, so there is nothing to repair beyond dropping the card,
   * which listFor's re-render does. Resolves true only when a successful
   * listing lacks the file.
   */
  function recheck(item) {
    const e = _byRoot.get(item.root);
    if (!e) return Promise.resolve(false);
    if (!e.pending && Date.now() - e.at > RECHECK_MIN_MS) { e.at = 0; listFor(item.root); }
    return Promise.resolve(e.pending).then(() => {
      const gone = e.ok && !e.videos.some(v => v.filename === item.video.filename);
      if (gone) _streams.delete(item.key);
      return gone;
    });
  }

  function wrap(root, v) {
    return {
      isVideo: true,
      id: `video:${v.filename}`,
      key: `${root}\n${v.filename}`,
      root,
      video: v,
      captureTimeMs: parseCaptureTimeMs(v.capture_time),
      imageCount: 0,
    };
  }

  function rootsOf(fd) {
    if (fd.folderPath) return [fd.folderPath];
    return [...new Set((fd.scenes || []).map(s => s.representative?.__rootPath).filter(Boolean))];
  }

  function allFor(fd) {
    if (!enabled()) return [];
    const out = [];
    for (const root of rootsOf(fd)) for (const v of listFor(root)) out.push(wrap(root, v));
    return out;
  }

  /** Videos have no review state, so only "All" shows them; the favorites filter keeps favorite ones. */
  function filtersAllow(item) {
    const review = document.getElementById('filterSceneReviewState')?.value || getSetting('sceneReviewFilter', 'all');
    if (review !== 'all') return false;
    const favOnly = document.getElementById('onlyFavoriteScenes')?.checked ?? !!getSetting('onlyFavoriteScenes', false);
    return !favOnly || !!item.video.favorite;
  }

  /**
   * ``fd.scenes`` with the folder's videos added, for the timeline (which
   * orders by time itself) or a grid sorted by capture time. Any other sort
   * has nothing to rank a video by, so it shows photos only.
   */
  function withVideos(fd, { groupByTime, sortBy }) {
    if (!groupByTime && sortBy !== 'captureTime') return fd.scenes;
    const vids = allFor(fd).filter(filtersAllow);
    if (!vids.length) return fd.scenes;
    if (groupByTime) return fd.scenes.concat(vids);
    return mergeByTime(fd.scenes, vids);
  }

  /** Insert each video before the first scene that starts after it. */
  function mergeByTime(sceneList, vids) {
    const t = (s) => (Number.isFinite(s.captureTimeMs) ? s.captureTimeMs : Number.POSITIVE_INFINITY);
    const sorted = vids.slice().sort((a, b) => t(a) - t(b));
    const out = [];
    let vi = 0;
    for (const s of sceneList) {
      while (vi < sorted.length && t(sorted[vi]) < t(s)) out.push(sorted[vi++]);
      out.push(s);
    }
    while (vi < sorted.length) out.push(sorted[vi++]);
    return out;
  }

  /** Favorite videos of a folder group, for the Favorites strip (ignores filters). */
  function favoritesFor(fd) {
    return allFor(fd).filter(item => item.video.favorite);
  }

  function formatDuration(sec) {
    if (!Number.isFinite(sec) || sec <= 0) return '';
    const s = Math.round(sec);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return h ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`;
  }

  function streamUrl(item) {
    if (_streams.has(item.key)) return _streams.get(item.key);
    const p = Promise.resolve(api()?.video_stream_url?.(item.root, item.video.filename))
      .then(res => (res?.success ? res.url : null))
      .catch((err) => { console.warn('[videos] stream url failed', err); return null; });
    // A failure is retried next time rather than cached.
    p.then((url) => { if (!url) _streams.delete(item.key); });
    _streams.set(item.key, p);
    return p;
  }

  // Thumbnails are the video element itself, paused on a frame near the
  // start (#t= media fragment), not a frame copied to a canvas: WebView2
  // decodes camera H.264/HEVC on the GPU, and a canvas copy of a
  // GPU-decoded frame comes back black.
  const POSTER_AT_S = 0.5;
  const _posterObserver = typeof IntersectionObserver === 'function'
    ? new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        _posterObserver.unobserve(en.target);
        en.target._loadPoster?.();
      }
    }, { rootMargin: '300px' })
    : null;

  function posterVideo(item) {
    const v = document.createElement('video');
    v.className = 'video-poster';
    v.muted = true;
    v.playsInline = true;
    v.preload = 'none';
    v.disablePictureInPicture = true;
    v.setAttribute('aria-hidden', 'true');
    v.tabIndex = -1;
    v.addEventListener('loadeddata', () => v.classList.add('ready'));
    v.addEventListener('error', () => { if (v.src) void recheck(item); });
    v._loadPoster = async () => {
      const url = await streamUrl(item);
      if (!url || !v.isConnected) return;
      v.preload = 'metadata';
      v.src = `${url}#t=${POSTER_AT_S}`;
    };
    if (_posterObserver) _posterObserver.observe(v); else void v._loadPoster();
    return v;
  }

  // ── Cards ──

  function heartButton(item) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'fav-heart';
    syncHeart(btn, item);
    btn.addEventListener('mousedown', ev => ev.stopPropagation());
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
      void setFavorite(item, !item.video.favorite);
    });
    return btn;
  }

  function syncHeart(btn, item, withLabel = false) {
    KestrelFavorites.syncButton(btn, { [KestrelFavorites.COL]: item.video.favorite ? '1' : '' }, withLabel);
  }

  function thumb(item, className) {
    const th = document.createElement('div');
    th.className = className;
    th.appendChild(KestrelIcon.el('video'));
    if (item.video.playable) th.appendChild(posterVideo(item));
    const badge = document.createElement('span');
    badge.className = 'video-badge';
    badge.append(KestrelIcon.el('play'));
    const dur = formatDuration(item.video.duration);
    if (dur) badge.append(document.createTextNode(dur));
    th.appendChild(badge);
    return th;
  }

  /** A timeline card for one video. Not a scene: no selection, no keyboard focus. */
  function buildCard(item) {
    const card = document.createElement('article');
    card.className = 'card video-card' + (item.video.favorite ? ' is-favorite' : '');
    card.dataset.videoKey = item.key;
    card.title = item.video.filename;
    const th = thumb(item, 'thumb video-thumb');
    th.appendChild(heartButton(item));
    card.appendChild(th);
    const body = document.createElement('div');
    body.className = 'body';
    const name = document.createElement('div');
    name.className = 'video-card-name';
    name.textContent = item.video.filename;
    body.appendChild(name);
    card.appendChild(body);
    card.addEventListener('click', () => open(item));
    return card;
  }

  /** A Favorites strip card for a favorite video. */
  function buildStripCard(item) {
    const card = thumb(item, 'fav-strip-card fav-strip-video');
    card.dataset.videoKey = item.key;
    card.title = item.video.filename;
    card.appendChild(heartButton(item));
    card.addEventListener('click', () => open(item));
    return card;
  }

  async function setFavorite(item, on) {
    const prev = !!item.video.favorite;
    item.video.favorite = on;
    syncViewer();
    let ok = false;
    try {
      const res = await api()?.set_video_favorite?.(item.root, item.video.filename, on);
      ok = !!res?.success;
      if (!ok) console.warn('[videos] favorite not saved', res?.error);
    } catch (e) {
      console.warn('[videos] favorite not saved', e);
    }
    if (!ok) {
      item.video.favorite = prev;
      syncViewer();
      showToast(TEXT.favFailed(), 6000);
    }
    // The strip and the favorites filter both follow hearts.
    renderScenes();
  }

  // ── Full-screen viewer ──
  const V = { dlg: null, item: null, list: [] };

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function buildViewer() {
    const dlg = el('dialog', 'video-viewer');
    dlg.setAttribute('aria-label', TEXT.video());

    const top = el('div', 'vv-top');
    const titleBox = el('div', 'vv-title');
    V.name = el('span', 'vv-name');
    V.when = el('span', 'vv-when');
    titleBox.append(V.name, V.when);
    V.fav = el('button', 'scene-info-fav-btn vv-fav');
    V.fav.type = 'button';
    V.fav.addEventListener('click', () => { if (V.item) void setFavorite(V.item, !V.item.video.favorite); });
    const closeBtn = el('button', 'vv-close');
    closeBtn.type = 'button';
    closeBtn.title = TEXT.close() + (window.KestrelKeys ? KestrelKeys.titleSuffix('close') : '');
    closeBtn.setAttribute('aria-label', TEXT.close());
    closeBtn.appendChild(KestrelIcon.el('x'));
    closeBtn.addEventListener('click', () => dlg.close());
    top.append(titleBox, V.fav, closeBtn);

    const stage = el('div', 'vv-stage');
    V.prev = navButton('‹', TEXT.prev(), -1);
    V.next = navButton('›', TEXT.next(), 1);
    V.player = el('video', 'vv-player');
    V.player.controls = true;
    V.player.playsInline = true;
    V.player.addEventListener('error', () => { if (V.player.getAttribute('src')) void onLoadFailed(V.item); });
    V.unplayable = el('div', 'vv-unplayable hidden');
    const openBtn = el('button', 'k-btn', TEXT.openPlayer());
    openBtn.type = 'button';
    openBtn.addEventListener('click', openInPlayer);
    V.unplayable.append(el('p', '', TEXT.cantPlay()), openBtn);
    stage.append(V.prev, V.player, V.unplayable, V.next);

    const foot = el('div', 'vv-foot');
    const fb = el('button', 'vv-feedback', TEXT.feedback());
    fb.type = 'button';
    fb.addEventListener('click', () => {
      V.player.pause();
      if (typeof window.openFeedbackWithPrefill === 'function') window.openFeedbackWithPrefill('suggestion', TEXT.feedbackPrefill(), false);
    });
    foot.append(el('span', 'vv-readonly', TEXT.readOnly()), fb);

    dlg.append(top, stage, foot);
    dlg.addEventListener('keydown', onKey, true);
    dlg.addEventListener('close', () => {
      V.player.pause();
      V.player.removeAttribute('src');
      V.player.load();
      V.item = null;
    });
    document.body.appendChild(dlg);
    V.dlg = dlg;
  }

  function navButton(glyph, label, dir) {
    const b = el('button', 'vv-nav', glyph);
    b.type = 'button';
    b.title = label;
    b.setAttribute('aria-label', label);
    b.addEventListener('click', () => step(dir));
    return b;
  }

  function onKey(e) {
    if (e.target.closest?.('input, textarea, select')) return;
    if (e.code === 'Space' && e.target !== V.player) {
      e.preventDefault();
      if (V.player.paused) void V.player.play().catch(() => { /* refused play: the controls still work */ }); else V.player.pause();
      return;
    }
    const act = window.KestrelKeys ? KestrelKeys.resolve('viewer', e) : null;
    if (!act) return;
    if (act.id === 'favorite') { if (V.item) void setFavorite(V.item, !V.item.video.favorite); }
    else if (act.id === 'prevPhoto') step(-1);
    else if (act.id === 'nextPhoto') step(1);
    else if (act.id === 'close') { if (e.key === 'Escape') return; V.dlg.close(); }
    else return;
    e.preventDefault();
    e.stopPropagation();
  }

  function showUnplayable(on) {
    V.unplayable.classList.toggle('hidden', !on);
    V.player.classList.toggle('hidden', on);
  }

  function syncViewer() {
    for (const c of document.querySelectorAll('[data-video-key]')) {
      const item = V.item && c.dataset.videoKey === V.item.key ? V.item : null;
      if (!item) continue;
      c.classList.toggle('is-favorite', !!item.video.favorite);
      const h = c.querySelector('.fav-heart');
      if (h) syncHeart(h, item);
    }
    if (V.dlg && V.item) syncHeart(V.fav, V.item, true);
  }

  async function show(item) {
    V.item = item;
    V.name.textContent = item.video.filename;
    const ms = item.captureTimeMs;
    V.when.textContent = Number.isFinite(ms)
      ? new Date(ms).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
      : '';
    const i = V.list.findIndex(x => x.key === item.key);
    V.prev.disabled = i <= 0;
    V.next.disabled = i < 0 || i >= V.list.length - 1;
    syncHeart(V.fav, item, true);
    V.player.pause();
    V.player.removeAttribute('src');
    showUnplayable(!item.video.playable);
    if (!item.video.playable) { V.player.load(); return; }
    const url = await streamUrl(item);
    if (V.item !== item) return;
    if (!url) { void onLoadFailed(item); return; }
    V.player.src = url;
    void V.player.play().catch(() => { /* autoplay can be refused; the controls still work */ });
  }

  /** Close the viewer if the video was deleted; otherwise offer the system player. */
  async function onLoadFailed(item) {
    if (!item) return;
    const gone = await recheck(item);
    if (V.item !== item) return;
    if (!gone) { showUnplayable(true); return; }
    V.dlg.close();
    showToast(TEXT.gone(), 5000);
  }

  function step(dir) {
    const i = V.list.findIndex(x => x.key === V.item?.key);
    const next = V.list[i + dir];
    if (next) void show(next);
  }

  async function openInPlayer() {
    if (!V.item) return;
    try {
      const res = await api()?.open_video_in_player?.(V.item.root, V.item.video.filename);
      if (!res?.success) showToast(TEXT.openFailed(), 5000);
    } catch (e) {
      console.warn('[videos] open in player failed', e);
      showToast(TEXT.openFailed(), 5000);
    }
  }

  /** Open a video full screen; ← → step through the folder's videos in time order. */
  function open(item) {
    if (!V.dlg) buildViewer();
    const t = (x) => (Number.isFinite(x.captureTimeMs) ? x.captureTimeMs : Number.POSITIVE_INFINITY);
    V.list = listFor(item.root).map(v => wrap(item.root, v)).sort((a, b) => t(a) - t(b));
    const fresh = V.list.find(x => x.key === item.key);
    if (fresh) fresh.video = item.video;
    if (!V.dlg.open) V.dlg.showModal();
    void show(fresh || item);
  }

  // View menu: "Show videos".
  function wireToggle() {
    const cb = document.getElementById('showVideos');
    if (!cb) return;
    cb.checked = !!getSetting(SHOW_KEY, true);
    const row = cb.closest('label');
    if (row) row.title = TEXT.showTitle();
    cb.addEventListener('change', () => { mergeSetting(SHOW_KEY, !!cb.checked); renderScenes(); });
  }
  wireToggle();

  window.KestrelVideos = {
    withVideos, mergeByTime, favoritesFor, buildCard, buildStripCard, open,
    countText: (n) => TEXT.count(n), formatDuration,
  };
})();
