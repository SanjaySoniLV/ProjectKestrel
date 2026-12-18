// Builds the scene grid only near the visible part of the page.
//
// A big library is thousands of cards in hundreds of timeline groups; putting
// all of them on the page made scrolling crawl (layout and paint of every
// element) and every re-render slow. renderScenes lays out only the folder
// headers. Each folder body and each card grid inside it is a "slot": an
// empty box of about the right height until it comes within MOUNT_MARGIN of
// the view, emptied again once it is further than UNMOUNT_MARGIN away.
//   block: a folder body (notes, favorites strip, timeline); its contents
//          register the card-grid slots inside it.
//   grid:  one timeline group's card grid.
//   flat:  an untimed grid. It can't be split without breaking its rows, so it
//          fills progressively as it scrolls in and is only dropped with its block.
(function () {
  'use strict';

  const MOUNT_MARGIN = 1200;      // px beyond the view: build
  const UNMOUNT_MARGIN = 4000;    // px beyond the view: empty again
  const FLAT_CHUNK = 120;         // cards added per step to a flat grid
  const FALLBACK_CARD_H = 260;    // px, until a real card has been measured
  const BLOCK_EXTRA_PER_SCENE = 30; // px, rough timeline overhead per scene

  let slots = new Set();
  let bySceneId = new Map();
  let mountObs = null;
  let unmountObs = null;
  let scrollRoot = null;
  let building = null; // the block slot whose contents are being built
  // Heights of slots already built, so a re-render puts back exact boxes and
  // the scroll position doesn't drift. Only valid for one layout (width/density).
  let heights = new Map();
  let heightsLayout = '';
  let metrics = null; // { cols, rowH, gap, pad } from the last measured grid

  function layoutKey() {
    const grid = document.getElementById('sceneGrid');
    return (grid ? grid.className : '') + '|' + (scrollRoot ? scrollRoot.clientWidth : 0);
  }

  function slotKey(slot) {
    const s = slot.scenes;
    return slot.kind + '|' + (s.length ? String(s[0].id) + '|' + s.length + '|' + String(s[s.length - 1].id) : '');
  }

  function measure(gridEl) {
    const first = gridEl.querySelector(':scope > .card');
    if (!first) return;
    const cs = getComputedStyle(gridEl);
    metrics = {
      cols: String(cs.gridTemplateColumns || '').split(' ').filter(Boolean).length || 1,
      rowH: first.offsetHeight || FALLBACK_CARD_H,
      gap: parseFloat(cs.rowGap) || 0,
      pad: (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0),
    };
  }

  function estimateGrid(count) {
    const m = metrics || { cols: 4, rowH: FALLBACK_CARD_H, gap: 12, pad: 24 };
    const rowsN = Math.ceil(count / m.cols);
    return rowsN * m.rowH + Math.max(0, rowsN - 1) * m.gap + m.pad;
  }

  function estimate(slot, count) {
    if (slot.kind === 'block') return estimateGrid(count) + count * BLOCK_EXTRA_PER_SCENE;
    return estimateGrid(count);
  }

  function placeholderHeight(slot) {
    return heights.get(slotKey(slot)) || estimate(slot, slot.scenes.length);
  }

  function index(slot) {
    for (const s of slot.scenes) bySceneId.set(String(s.id), slot);
  }

  function mount(slot) {
    if (slot.built || slot.ctx.isStale()) return;
    if (slot.kind === 'flat') { growFlat(slot, FLAT_CHUNK); pumpFlat(slot); return; }
    slot.built = true;
    slot.el.style.height = '';
    if (slot.kind === 'block') {
      const prev = building;
      building = slot;
      try { slot.build(slot.el); } finally { building = prev; }
      return;
    }
    slot.build(slot.el, slot.scenes);
    if (!metrics) measure(slot.el);
  }

  function forget(slot) {
    slots.delete(slot);
    mountObs?.unobserve(slot.observed);
    unmountObs?.unobserve(slot.observed);
    for (const child of slot.children) forget(child);
    slot.children = [];
  }

  function unmount(slot) {
    if (!slot.built || slot.kind === 'flat') return;
    // A collapsed folder hides its body (height 0): keep the estimate then.
    const h = slot.el.offsetHeight;
    if (h > 0) heights.set(slotKey(slot), h);
    for (const child of slot.children) forget(child);
    slot.children = [];
    slot.el.replaceChildren();
    slot.el.style.height = (h > 0 ? h : estimate(slot, slot.scenes.length)) + 'px';
    slot.built = false;
    if (slot.kind === 'block') index(slot); // its scenes now point back at the block
  }

  // Flat grid: add up to `n` more cards and shrink the spacer that stands in
  // for the rest.
  function growFlat(slot, n) {
    const next = slot.scenes.slice(slot.done, slot.done + n);
    if (!next.length) return;
    slot.build(slot.el, next);
    slot.done += next.length;
    if (!metrics) measure(slot.el);
    const left = slot.scenes.length - slot.done;
    slot.observed.style.height = left > 0 ? estimateGrid(left) + 'px' : '0px';
    if (left <= 0) {
      slot.built = true;
      mountObs?.unobserve(slot.observed);
    }
  }

  function nearView(el, margin) {
    if (!scrollRoot || !el.isConnected) return false;
    const r = el.getBoundingClientRect();
    if (r.height === 0 && r.width === 0) return false; // hidden (collapsed folder)
    const v = scrollRoot.getBoundingClientRect();
    return r.bottom >= v.top - margin && r.top <= v.bottom + margin;
  }

  // A flat grid's spacer can stay in view after a step (a jump to the end),
  // and the observer only fires on changes, so keep going a frame at a time.
  function pumpFlat(slot) {
    if (slot.built || slot.pumping || slot.ctx.isStale()) return;
    if (!nearView(slot.observed, MOUNT_MARGIN)) return;
    slot.pumping = true;
    requestAnimationFrame(() => {
      slot.pumping = false;
      if (slot.ctx.isStale() || !slots.has(slot) || !nearView(slot.observed, MOUNT_MARGIN)) return;
      growFlat(slot, FLAT_CHUNK);
      pumpFlat(slot);
    });
  }

  function onMount(entries) {
    for (const e of entries) {
      const slot = e.target._lazySlot;
      if (!e.isIntersecting || !slot || !slots.has(slot)) continue;
      slot.pinned = false;
      mount(slot);
    }
  }

  function onUnmount(entries) {
    for (const e of entries) {
      const slot = e.target._lazySlot;
      // A slot built by reveal() is about to be scrolled to; the observer's
      // first report (from before the scroll) must not empty it again.
      if (!e.isIntersecting && slot && slots.has(slot) && !slot.pinned) unmount(slot);
    }
  }

  /** Start a new render: forget the previous render's slots. Call it before
   *  the old grid is cleared so the heights of built slots can be kept. */
  function reset(root) {
    for (const slot of slots) {
      if (!slot.built || slot.kind === 'flat') continue;
      const h = slot.el.offsetHeight;
      if (h > 0) heights.set(slotKey(slot), h);
    }
    mountObs?.disconnect();
    unmountObs?.disconnect();
    slots = new Set();
    bySceneId = new Map();
    building = null;
    scrollRoot = root || document.querySelector('main');
    const key = layoutKey();
    if (key !== heightsLayout) { heights = new Map(); heightsLayout = key; metrics = null; }
    const opts = (m) => ({ root: scrollRoot, rootMargin: `${m}px 0px ${m}px 0px` });
    mountObs = new IntersectionObserver(onMount, opts(MOUNT_MARGIN));
    unmountObs = new IntersectionObserver(onUnmount, opts(UNMOUNT_MARGIN));
  }

  function register(kind, el, scenes, build, ctx) {
    const slot = { kind, el, observed: el, scenes, build, ctx, built: false, done: 0, children: [] };
    slots.add(slot);
    if (building) building.children.push(slot);
    index(slot);
    return slot;
  }

  /** A folder body: `build(el)` fills it, registering its card grids. */
  function attachBlock(el, scenes, build, ctx) {
    const slot = register('block', el, scenes, build, ctx);
    el._lazySlot = slot;
    el.style.height = placeholderHeight(slot) + 'px';
    mountObs.observe(el);
    unmountObs.observe(el);
  }

  /** A card grid: `build(gridEl, scenes)` appends cards for `scenes`. `flat`
   *  grids fill progressively instead of being emptied off screen. */
  function attach(gridEl, scenes, build, ctx, flat) {
    if (flat) {
      const slot = register('flat', gridEl, scenes, build, ctx);
      slot.observed = document.createElement('div');
      slot.observed.className = 'grid-lazy-spacer';
      slot.observed.style.height = estimateGrid(scenes.length) + 'px';
      slot.observed._lazySlot = slot;
      gridEl.after(slot.observed);
      mountObs.observe(slot.observed);
      return;
    }
    const slot = register('grid', gridEl, scenes, build, ctx);
    gridEl._lazySlot = slot;
    gridEl.style.height = placeholderHeight(slot) + 'px';
    mountObs.observe(gridEl);
    unmountObs.observe(gridEl);
  }

  /** Build every slot that is near the view right now (after the render has
   *  restored the scroll position), so a re-render never shows empty boxes. */
  function buildVisible() {
    let more = true;
    while (more) { // building a folder body adds the grid slots inside it
      more = false;
      for (const slot of Array.from(slots)) {
        if (slot.built || !nearView(slot.observed, MOUNT_MARGIN)) continue;
        if (slot.kind === 'block') more = true;
        mount(slot);
      }
    }
  }

  /** Make sure the card for `sceneId` exists, building its folder and grid. */
  function reveal(sceneId) {
    const id = String(sceneId);
    for (let i = 0; i < 3; i++) { // block, then the grid inside it
      const slot = bySceneId.get(id);
      if (!slot) return;
      if (slot.kind === 'flat') {
        const idx = slot.scenes.findIndex(s => String(s.id) === id);
        if (idx >= slot.done) growFlat(slot, idx - slot.done + 1);
        return;
      }
      slot.pinned = true;
      if (slot.built && slot.kind === 'grid') return;
      mount(slot);
    }
  }

  window.addEventListener('resize', () => { heights = new Map(); heightsLayout = ''; metrics = null; });

  window.KestrelGridLazy = { reset, attach, attachBlock, buildVisible, reveal };
})();
