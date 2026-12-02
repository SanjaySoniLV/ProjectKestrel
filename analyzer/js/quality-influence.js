// Head visibility and occlusion influence on the quality score
// (kestrel_analyzer/quality_adjust.py does the scoring; this file is the UI):
//   * two Settings rows under "Quality scorer" (settings.js reads and saves them)
//   * the scene viewer's breakdown of the quality score beside it.
// Each crop carries `quality_base` (the sharpness score before the influence),
// `head_visible` and `occluded` (0-1 probabilities) once its folder has been
// opened by a build that applies the influence.
(function () {
  'use strict';

  // Static markup (no untrusted text). It lives here rather than in
  // visualizer.html, which is over the size limit and may not grow.
  const OPTIONS = `<option data-i18n value="none">None</option>
    <option data-i18n value="slight">Slight (default)</option>
    <option data-i18n value="moderate">Moderate</option>
    <option data-i18n value="strong">Strong</option>`;
  const ROWS_HTML = `<div class="k-row">
      <label data-i18n class="k-row-label" for="settingsHeadInfluence">Head visibility influence
        <span data-i18n class="k-row-hint">How much a visible head raises the quality score and a hidden head lowers it. Sharpness always counts most.</span></label>
      <select id="settingsHeadInfluence">${OPTIONS}</select>
    </div>
    <div class="k-row">
      <label data-i18n class="k-row-label" for="settingsOcclusionInfluence">Occlusion influence
        <span data-i18n class="k-row-hint">How much leaves, twigs or branches in front of the bird lower the quality score.</span></label>
      <select id="settingsOcclusionInfluence">${OPTIONS}</select>
    </div>`;

  /** Add the two influence rows after the Quality scorer row (once). */
  function addSettingsRows() {
    if (document.getElementById('settingsHeadInfluence')) return;
    const anchor = document.getElementById('settingsQualityModel')?.closest('.k-row');
    if (!anchor) return;
    const tpl = document.createElement('template');
    tpl.innerHTML = ROWS_HTML;
    const rows = Array.from(tpl.content.children);
    anchor.after(...rows);
    if (typeof T === 'function' && T.apply) rows.forEach(r => T.apply(r));
  }

  function _prob(v) {
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 && n <= 1 ? n : null;
  }

  // Mirrors INFLUENCE_LEVELS and adjust() in kestrel_analyzer/quality_adjust.py,
  // so the viewer can split the stored change into each factor's share.
  const LEVELS = { none: 0, slight: 0.3, moderate: 0.8, strong: 1.6 };
  const EPS = 1e-4;

  function _level(key) {
    const v = typeof getSetting === 'function' ? getSetting(key, 'slight') : 'slight';
    return LEVELS[v] ?? LEVELS.slight;
  }

  function _shifted(q, shift) {
    const qc = Math.min(1 - EPS, Math.max(EPS, q));
    return 1 / (1 + Math.exp(-(Math.log(qc / (1 - qc)) + shift)));
  }

  /**
   * Each factor's probability and its share of the score change:
   * { base, head: {p, delta} | null, occ: {p, delta} | null }.
   */
  function breakdown(crop) {
    const base = Number(crop?.quality_base);
    if (!Number.isFinite(base) || base < 0) return null;
    const ph = _prob(crop?.head_visible);
    const po = _prob(crop?.occluded);
    const sHead = ph === null ? 0 : _level('quality_head_influence') * (2 * ph - 1);
    const sOcc = po === null ? 0 : -_level('quality_occlusion_influence') * po;
    const afterHead = _shifted(base, sHead);
    return {
      base,
      head: ph === null ? null : { p: ph, delta: afterHead - base },
      occ: po === null ? null : { p: po, delta: _shifted(base, sHead + sOcc) - afterHead },
    };
  }

  const _pct = p => `${Math.round(p * 100)}%`;
  const _signed = d => (d < 0 ? '−' : '+') + Math.abs(d).toFixed(3);

  /**
   * Write "Quality 0.620" into `el` and, when the influence settings apply,
   * a breakdown: the sharpness score, how sure the probes are that the head
   * is visible and that the bird is covered, and how much each moved the
   * score. Clicking the breakdown opens the Settings section with the
   * influence rows.
   */
  function renderSceneQuality(el, crop, quality) {
    el.textContent = T('Quality {score}', { score: fmt3(quality) });
    const b = breakdown(crop);
    if (!b || (!b.head && !b.occ)) return;
    const parts = [T('Sharpness {score}', { score: fmt3(b.base) })];
    if (b.head) parts.push(T('Head visible {pct} ({delta})', { pct: _pct(b.head.p), delta: _signed(b.head.delta) }));
    if (b.occ) parts.push(T('Occluded {pct} ({delta})', { pct: _pct(b.occ.p), delta: _signed(b.occ.delta) }));
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'quality-why';
    btn.textContent = parts.join(' · ');
    btn.title = T('How sure Kestrel is that the head is visible and that leaves or branches cover the bird, and how much each changed the score. Click to change how much these count.');
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      if (typeof showSettings === 'function') showSettings('ratings');
    });
    el.append(' ', btn);
  }

  addSettingsRows();
  window.KestrelQualityInfluence = { renderSceneQuality, breakdown, addSettingsRows };
})();
