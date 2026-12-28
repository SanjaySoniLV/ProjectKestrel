// Queue panel: what a running folder shows while photos are still being copied
// into it. The backend (queue_manager.py, folder_watch.py) decides when the copy
// has ended; this only words it and offers to stop waiting.
//
// Exposes window.KestrelCopyStatus.
(function () {
  'use strict';

  const TEXT = {
    count: (processed, total) => T('{processed} of {total}', { processed, total }),
    countSoFar: (processed, total) => T('{processed} of {total} so far', { processed, total }),
    copying: T('Photos are still being copied here. Kestrel analyzes them as they arrive.'),
    waiting: T('Waiting for more photos'),
    waitingFor: n => T.n(n, 'Waiting for more photos. Finishing in {n} second.', 'Waiting for more photos. Finishing in {n} seconds.'),
    finish: T('Finish now'),
    finishTip: T('Stop waiting. Photos copied later can be added by analyzing this folder again.'),
    finishFailed: T('Kestrel could not finish this folder. Please try again.'),
  };
  // With a slow card there is a short wait before every photo. Counting down
  // each time would flicker, so the countdown starts once the folder is quiet.
  const COUNTDOWN_FROM = 20;

  function count(item) {
    return (item.copying ? TEXT.countSoFar : TEXT.count)(item.processed, item.total);
  }

  /** What Kestrel is waiting for, or '' while there are photos to analyze. */
  function waitingText(item) {
    if (!item.copying || !item.copy_waiting) return '';
    const left = item.copy_seconds_left;
    if (left == null) return TEXT.waiting;
    return left <= COUNTDOWN_FROM ? TEXT.waitingFor(left) : '';
  }

  function create() {
    const box = document.createElement('div');
    box.className = 'queue-copy-status';
    const text = document.createElement('span');
    text.className = 'queue-copy-text';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'k-btn--sm';
    btn.textContent = TEXT.finish;
    btn.title = TEXT.finishTip;
    btn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      btn.disabled = true;
      let ok = false;
      try {
        ok = !!(await window.pywebview.api.finish_copy_wait())?.success;
      } catch (e) {
        console.warn('[copy-status] finish_copy_wait failed', e);
      }
      if (!ok) { btn.disabled = false; showToast(TEXT.finishFailed, 5000); }
    });
    box.append(KestrelIcon.el('copy'), text, btn);
    return box;
  }

  /** Show, update or remove the copy line of one queue row. */
  function render(row, item) {
    let box = row.querySelector('.queue-copy-status');
    if (item.status !== 'running' || !item.copying || item.is_paused) { if (box) box.remove(); return; }
    if (!box) {
      box = create();
      row.querySelector('.queue-item-eta').after(box);
    }
    const waiting = waitingText(item);
    box.querySelector('.queue-copy-text').textContent = waiting || TEXT.copying;
    box.querySelector('button').hidden = !waiting;
  }

  window.KestrelCopyStatus = { count, waitingText, render };
})();
