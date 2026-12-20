// Key hints on screen: tap Alt in the scene viewer or Cull mode and every
// control that has a shortcut shows its key in a small badge on top of it;
// tap Alt again to hide them. Keys come from KestrelKeys, so custom bindings
// show as the user set them. Navigation keys sit on what they lead to (the
// next photo's card, the next scene), so the badges move as you go.
(function () {
  let shown = false;
  let altAlone = false;
  let layer = null;
  let frame = 0;

  const $ = (root, sel) => (root ? root.querySelector(sel) : null);
  const sibling = (cur, dir) => (cur ? (dir > 0 ? cur.nextElementSibling : cur.previousElementSibling) : null);

  const ends = (card, cur) => (card && card !== cur && card !== sibling(cur, -1) && card !== sibling(cur, 1) ? card : null);

  function sceneRoot() {
    const dlg = document.getElementById('sceneDlg');
    return dlg && dlg.open ? dlg : null;
  }
  function cullRoot() { return document.getElementById('cullMode'); }

  /** [actionId, element, {prefix, at}] for every hint that has a target right now. */
  function viewerTargets(root) {
    const cur = $(root, '#imageGrid .filmstrip-card.active');
    const cards = root.querySelectorAll('#imageGrid .filmstrip-card');
    const sp = $(root, '.sp-row');
    const out = [
      ['prevPhoto', sibling(cur, -1)], ['nextPhoto', sibling(cur, 1)],
      // Home/End only where ← → don't already sit on that card.
      ['firstPhoto', ends(cards[0], cur)], ['lastPhoto', ends(cards[cards.length - 1], cur)],
      ['nextScene', $(root, '.scene-filmstrip-wrap'), { at: 'right' }],
      ['prevScene', $(root, '.scene-filmstrip-wrap'), { at: 'left', prefix: 'Shift', key: 'nextScene' }],
      ['prevBird', $(root, '#sceneInfoCropPrev')], ['nextBird', $(root, '#sceneInfoCropNext')],
      ['accept', $(root, '#sceneCullToggle [data-cull="accept"]')],
      ['clear', $(root, '#sceneCullToggle [data-cull="none"]')],
      ['reject', $(root, '#sceneCullToggle [data-cull="reject"]')],
      ['favorite', $(root, '#sceneInfoFavBtn')],
      ['openEditor', $(root, '#sceneInfoEditorBtn')],
      ['speciesTag', $(sp, '.sp-chip.is-sel') || $(sp, '.sp-chip') || $(sp, '.sp-add')],
      ['close', $(root, '#closeDlg')],
    ];
    const stars = $(root, '#sceneInfoStars');
    if (stars) {
      const s = stars.querySelectorAll('.stars > *');
      for (let n = 1; n <= 5; n++) if (s[n - 1]) out.push([`rate${n}`, s[n - 1], { at: 'below' }]);
    }
    return out;
  }

  function cullTargets(root) {
    const cur = $(root, '.cm-card.is-sel');
    const sc = $(root, '.cm-rail .cm-sc.is-cur');
    const sp = $(root, '.sp-row');
    return [
      ['prevPhoto', sibling(cur, -1)], ['nextPhoto', sibling(cur, 1)],
      ['nextScene', $(root, '[data-act="skip"]')],
      ['prevScene', sibling(sc, -1), { prefix: 'Shift', key: 'nextScene' }],
      ['confirmNext', $(root, '[data-act="next"]')],
      ['accept', $(root, '.cm-dec [data-v="accept"]')],
      ['reject', $(root, '.cm-dec [data-v="reject"]')],
      ['acceptAll', $(root, '[data-act="all"][data-v="accept"]'), { prefix: 'Shift', key: 'accept' }],
      ['rejectAll', $(root, '[data-act="all"][data-v="reject"]'), { prefix: 'Shift', key: 'reject' }],
      ['rejectUndecided', $(root, '[data-act="all"][data-v="undecided"]')],
      ['favorite', $(root, '.scene-info-fav-btn')],
      ['speciesTag', $(sp, '.sp-chip.is-sel') || $(sp, '.sp-chip') || $(sp, '.sp-add')],
      ['close', $(root, '[data-act="exit"]')],
    ];
  }

  function visible(el) {
    if (!el || !el.isConnected) return null;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return null;
    return r;
  }

  function badge(html, r, at) {
    const b = document.createElement('span');
    b.className = 'key-hint';
    b.innerHTML = html;
    if (at === 'right') { b.style.left = `${r.right - 6}px`; b.style.top = `${r.top + r.height / 2}px`; b.classList.add('key-hint--end'); }
    else if (at === 'left') { b.style.left = `${r.left + 6}px`; b.style.top = `${r.top + r.height / 2}px`; b.classList.add('key-hint--mid'); }
    else if (at === 'below') { b.style.left = `${r.left + r.width / 2}px`; b.style.top = `${r.bottom + 2}px`; b.classList.add('key-hint--below'); }
    else { b.style.left = `${r.left}px`; b.style.top = `${r.top}px`; b.classList.add('key-hint--corner'); }
    return b;
  }

  function render() {
    frame = 0;
    if (!shown) return;
    const scene = sceneRoot();
    const cull = scene ? null : cullRoot();
    const root = scene || cull;
    if (!root) { hide(); return; }
    if (!layer) {
      layer = document.createElement('div');
      layer.className = 'key-hints';
      layer.setAttribute('aria-hidden', 'true');
    }
    // Inside the open dialog so the badges sit in its top layer.
    if (layer.parentNode !== root) root.appendChild(layer);
    layer.replaceChildren();
    const targets = scene ? viewerTargets(scene) : cullTargets(cull);
    for (const [id, el, opts = {}] of targets) {
      const r = visible(el);
      if (!r) continue;
      const html = KestrelKeys.hint(opts.key || id, { first: true, prefix: opts.prefix || '' });
      if (html) layer.appendChild(badge(html, r, opts.at));
    }
  }

  function schedule() { if (shown && !frame) frame = requestAnimationFrame(render); }

  // Images, filmstrips and the species row re-render after async loads; the
  // badge layer's own changes are ignored so a render can't trigger the next.
  const ours = (m) => layer && (layer.contains(m.target)
    || (m.type === 'childList' && [...m.addedNodes, ...m.removedNodes].every(n => n === layer)));
  const observer = new MutationObserver((muts) => { if (muts.some(m => !ours(m))) schedule(); });

  function show() {
    shown = true;
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'open'] });
    schedule();
  }

  function hide() {
    shown = false;
    observer.disconnect();
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    layer?.remove();
  }

  function toggle() { if (shown) hide(); else if (sceneRoot() || cullRoot()) show(); }

  // A tap of Alt on its own toggles; Alt held with another key does not.
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Alt') { if (!e.repeat) altAlone = true; e.preventDefault(); return; }
    altAlone = false;
    if (shown) setTimeout(schedule, 0);
  }, true);
  document.addEventListener('keyup', (e) => {
    if (e.key !== 'Alt') return;
    e.preventDefault();
    if (altAlone) toggle();
    altAlone = false;
  }, true);
  // Alt+click is its own gesture, not a tap of Alt.
  addEventListener('pointerdown', () => { altAlone = false; }, true);
  addEventListener('blur', () => { altAlone = false; });
  for (const ev of ['click', 'resize', 'scroll', 'wheel']) addEventListener(ev, schedule, true);

  window.KestrelKeyHints = { toggle, show, hide, isShown: () => shown };
})();
