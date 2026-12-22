// The card in the bottom-right corner that asks or offers something without
// blocking the app (Kestrel Rewind, js/asks.js). One at a time.
//
// Exposes window.KestrelNotice.
(function () {
  'use strict';

  let current = null;   // { el, observer, timer }

  function h(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }

  function isOpen() { return !!current; }

  function hide() {
    if (!current) return;
    clearTimeout(current.timer);
    if (current.observer) current.observer.disconnect();
    current.el.remove();
    current = null;
  }

  /** Keep the card just above #toastContainer, so a toast does not cover it. */
  function _liftAboveToasts(el) {
    const stack = document.getElementById('toastContainer');
    if (!stack) return null;
    const place = () => {
      let bottom = 18;
      if (stack.children.length) {
        const top = stack.getBoundingClientRect().top;
        if (top < window.innerHeight) bottom = Math.max(18, Math.round(window.innerHeight - top) + 8);
      }
      el.style.bottom = bottom + 'px';
    };
    place();
    const observer = new MutationObserver(place);
    observer.observe(stack, { childList: true });
    return observer;
  }

  /** Show a card and return true, or return false when one is already open.
   *  opts: { title, body, media, buttons: [{ label, primary, cls, onClick }], onClose, timeoutMs }.
   *  media is an optional element shown between the title and the body.
   *  A button closes the card before its onClick runs. onClose runs only for the ×. */
  function show(opts) {
    if (current) return false;
    const el = h('div', 'corner-notice');
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    const top = h('div', 'corner-notice-top');
    const close = h('button', 'k-btn--icon');
    close.type = 'button';
    close.setAttribute('aria-label', T('Close'));
    const x = h('i', 'k-icon k-icon--x');
    x.setAttribute('aria-hidden', 'true');
    close.append(x);
    close.addEventListener('click', () => { hide(); if (opts.onClose) opts.onClose(); });
    top.append(h('strong', '', opts.title), close);
    const actions = h('div', 'corner-notice-actions');
    for (const b of opts.buttons) {
      const btn = h('button', b.primary ? 'primary' : 'k-btn--quiet', b.label);
      if (b.cls) btn.classList.add(b.cls);
      btn.type = 'button';
      btn.addEventListener('click', () => { hide(); b.onClick(); });
      actions.append(btn);
    }
    el.append(top, ...(opts.media ? [opts.media] : []), h('p', '', opts.body), actions);
    document.body.append(el);
    current = {
      el,
      observer: _liftAboveToasts(el),
      timer: opts.timeoutMs ? setTimeout(hide, opts.timeoutMs) : 0,
    };
    return true;
  }

  window.KestrelNotice = { show, hide, isOpen };
})();
