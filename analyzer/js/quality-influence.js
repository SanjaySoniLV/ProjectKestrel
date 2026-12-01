// Head visibility and occlusion influence on the quality score
// (kestrel_analyzer/quality_adjust.py does the scoring; this file is the UI):
//   * two Settings rows under "Quality scorer" (settings.js reads and saves them)
//   * the scene viewer's "Why this quality?" note beside the quality score.
// Each crop carries `quality_base` (the sharpness score before the influence),
// `head_visible` and `occluded` (0-1 probabilities) once its folder has been
// opened by a build that applies the influence.
(function () {
  'use strict';

  // Below this change in the 0-1 score the influence is not worth explaining.
  const MIN_SHOWN_CHANGE = 0.01;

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

  /** Plain-language reasons for one crop, or [] when nothing is known. */
  function reasons(crop) {
    const out = [];
    const ph = _prob(crop?.head_visible);
    const po = _prob(crop?.occluded);
    if (ph !== null) {
      if (ph >= 0.65) out.push({ up: true, text: T('Head is visible') });
      else if (ph <= 0.35) out.push({ up: false, text: T('Head is hidden') });
    }
    if (po !== null) {
      if (po >= 0.6) out.push({ up: false, text: T('Leaves or branches in front of the bird') });
      else if (po <= 0.3) out.push({ up: true, text: T('Clear view of the bird') });
    }
    return out;
  }

  /**
   * Write "Quality 0.62" into `el` and, when head visibility or occlusion
   * moved the score, a "Why this quality?" link whose tooltip gives the
   * reasons; clicking it opens the Settings section with the influence rows.
   */
  function renderSceneQuality(el, crop, quality) {
    el.textContent = T('Quality {score}', { score: fmt3(quality) });
    const base = Number(crop?.quality_base);
    const q = Number(quality);
    if (!Number.isFinite(base) || base < 0 || !Number.isFinite(q) || Math.abs(q - base) < MIN_SHOWN_CHANGE) return;
    const why = reasons(crop).filter(r => r.up === (q > base));
    if (!why.length) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'quality-why';
    btn.textContent = T('Why this quality?');
    btn.title = [
      T('Sharpness alone: {score}', { score: fmt3(base) }),
      ...why.map(r => (r.up ? '+ ' : '− ') + r.text),
      T('Click to change how much these count.'),
    ].join('\n');
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      if (typeof showSettings === 'function') showSettings('ratings');
    });
    el.append(' ', btn);
  }

  addSettingsRows();
  window.KestrelQualityInfluence = { renderSceneQuality, reasons, addSettingsRows };
})();
