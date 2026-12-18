// Scene viewer: keep one filmstrip card, the accept/reject controls and the
// star bar in step with a row after a cull or rating change, without
// rebuilding the filmstrip (which would reload every thumbnail).
// Called from scene-dialog.js; uses its globals at call time.
(function () {
  function syncCard(card, r) {
    const cull = getCullStatus(r);
    const cullOrigin = normalizeCullOrigin(r);
    card.classList.toggle('accepted', cull === 'accept');
    card.classList.toggle('rejected', cull === 'reject');
    for (const origin of ['manual', 'verified', 'auto']) {
      card.classList.toggle(origin + '-cull', cullOrigin === origin);
    }
    const meta = card.querySelector('.filmstrip-meta');
    const tip = card.querySelector('.filmstrip-tooltip');
    const rating = getRating(r);
    const origin = getOrigin(r);
    let starHtml = '';
    for (let s = 1; s <= 5; s++) {
      const filled = s <= rating;
      const cls = filled ? (origin === 'manual' ? 'filled manual' : 'filled auto') : '';
      starHtml += `<span class="${cls}">${filled ? '★' : '☆'}</span>`;
    }
    meta.innerHTML = `<span class="filmstrip-stars">${starHtml}</span><span title="${escapeHtml(T('Quality'))}">${fmt3(r.quality)}</span>`;
    tip.innerHTML = [
      `<b>${escapeHtml(r.filename || '')}</b>`,
      _sceneTooltipSpeciesLine(r),
      formatCaptureTime(r.capture_time) ? T('Captured: {time}', { time: formatCaptureTime(r.capture_time) }) : '',
      T('Quality {score}', { score: fmt3(r.quality) }),
      T('Rating: {stars} {source}', { stars: '★'.repeat(rating) + '☆'.repeat(5 - rating), source: origin ? `(${origin})` : '' }).trim(),
      cull ? (cull === 'accept' ? T('Status: ✓ Accepted') : T('Status: ✗ Rejected')) : '',
    ].filter(Boolean).join('<br>');
  }

  function syncCullControls(r) {
    const exportPanel = el('#scenePreviewExport');
    const cropPanel = el('#scenePreviewCrop');
    const cull = getCullStatus(r);
    [exportPanel, cropPanel].forEach(p => {
      if (!p) return;
      p.classList.remove('scene-accepted', 'scene-rejected');
      if (cull === 'accept') p.classList.add('scene-accepted');
      if (cull === 'reject') p.classList.add('scene-rejected');
    });

    const cullToggle = el('#sceneCullToggle');
    if (cullToggle) {
      cullToggle.querySelectorAll('.cull-btn').forEach(btn => {
        const btnCull = btn.dataset.cull;
        btn.classList.toggle('active', btnCull === cull || (btnCull === 'none' && !cull));
        btn.onclick = (ev) => {
          ev.stopPropagation();
          const newCull = btnCull === 'none' ? null : btnCull;
          const currentRaw = getRawCullStatus(r);
          const currentNormalized = currentRaw || null;
          const forceClearAuto = newCull === null && normalizeCullOrigin(r) === 'auto' && currentRaw;
          if (currentNormalized !== newCull || forceClearAuto) {
            setCullStatus(r, newCull);
            _refreshCurrentFilmstripCard(r);
          }
        };
      });
    }
  }

  function syncStarBar(r) {
    const starsEl = el('#sceneInfoStars');
    if (starsEl) {
      starsEl.innerHTML = '';
      starsEl.appendChild(createStarBar(r));
    }
  }

  window.KestrelFilmstripCard = { syncCard, syncCullControls, syncStarBar };
})();
