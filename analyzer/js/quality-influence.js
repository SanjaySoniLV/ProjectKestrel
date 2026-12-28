// Head visibility and occlusion influence on the quality score
// (kestrel_analyzer/quality_adjust.py does the scoring; this file is the UI):
//   * two Settings rows under "Quality scorer" (settings.js reads and saves them)
//   * the scene viewer's (+)/(−)/(~) chips in one slot beside the decision toggle
//   * the scoring helpers Cull mode's influence sliders use.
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

  /** Add the two influence rows after the custom star thresholds (once). */
  function addSettingsRows() {
    if (document.getElementById('settingsHeadInfluence')) return;
    const anchor = document.getElementById('ratingCustomEditor');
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

  /**
   * Score ``base`` with numeric influences (the LEVELS values or anything
   * between, as Cull mode's sliders set them). Same formula as adjust().
   */
  function scoreWith(base, ph, po, headI, occI) {
    const b = Number(base);
    if (!Number.isFinite(b) || b < 0) return b;
    const shift = (ph === null ? 0 : headI * (2 * ph - 1)) - (po === null ? 0 : occI * po);
    return shift === 0 ? b : _shifted(b, shift);
  }

  /** The row's primary crop record, or null (crop-data.js). */
  function _primaryCrop(row) {
    if (typeof getRowCropRecords !== 'function') return null;
    const crops = getRowCropRecords(row);
    return crops.length ? crops[getRowPrimaryCropIndex(row, crops)] || null : null;
  }

  /**
   * The row's Quality with the given influences (numbers), from its primary
   * crop's sharpness score and probabilities. Falls back to the stored
   * Quality when the folder has no influence data.
   */
  function rowQualityWith(row, headI, occI) {
    const stored = Number(row?.quality);
    const c = _primaryCrop(row);
    const base = Number(c?.quality_base);
    if (!c || !Number.isFinite(base) || base < 0 || !(stored >= 0)) return stored;
    return scoreWith(base, _prob(c.head_visible), _prob(c.occluded), headI, occI);
  }

  /** The influence settings as numbers: { head, occ }. */
  function settingsInfluence() {
    return { head: _level('quality_head_influence'), occ: _level('quality_occlusion_influence') };
  }

  // Kestrel calls a factor only when the probe is reasonably sure; between
  // these cut-offs the row shows ~ and is greyed. Occlusion only ever lowers
  // the score, so a clear bird gets no row.
  const HEAD_SURE = 0.75;
  const HEAD_HIDDEN = 0.25;
  const OCC_SURE = 0.5;
  const OCC_SHOWN = 0.25;
  const FACTOR_TEXT = {
    headShown: T('Head and face seem clearly visible'),
    headHidden: T('Head and face seem hidden'),
    covered: T('Leaves or branches seem to cover the bird'),
    hint: T('Click to change how much this counts'),
    noEffect: T('No change to the score'),
  };
  // Short chip labels, keyed by the same variant as the sentence above.
  // Occlusion only ever lowers the score, so it has no clear-view label.
  const FACTOR_LABEL = {
    headShown: T('Head visible'),
    headHidden: T('Head hidden'),
    covered: T('Leaves in front'),
  };

  /**
   * The rows to show for a breakdown: [{ key, sign: '+' | '-' | '~', text,
   * label, delta }]. ``sign`` is '~' when Kestrel is unsure. ``label`` is the
   * short chip text; ``text`` is the full sentence.
   */
  function factors(b) {
    const out = [];
    if (!b) return out;
    if (b.head) {
      const p = b.head.p;
      const sign = p >= HEAD_SURE ? '+' : p <= HEAD_HIDDEN ? '-' : '~';
      const variant = p >= 0.5 ? 'headShown' : 'headHidden';
      out.push({ key: 'head', sign, text: FACTOR_TEXT[variant], label: FACTOR_LABEL[variant], delta: b.head.delta });
    }
    if (b.occ && b.occ.p > OCC_SHOWN) {
      out.push({ key: 'occ', sign: b.occ.p > OCC_SURE ? '-' : '~', text: FACTOR_TEXT.covered, label: FACTOR_LABEL.covered, delta: b.occ.delta });
    }
    return out;
  }

  const _signed = d => (d < 0 ? '−' : '+') + Math.abs(d).toFixed(3);
  const SIGN_GLYPH = { '+': '+', '-': '−', '~': '~' };
  const SIGN_CLASS = { '+': 'is-plus', '-': 'is-minus', '~': 'is-unsure' };

  /**
   * Write "Quality 0.620" and one chip per factor into `el`. The chips stay
   * on one line in the fixed slot beside the decision toggle, so 0–2 factors
   * cannot change that row's height. The factor sentence, the sharpness score
   * and each factor's exact change are in the tooltip; clicking a chip opens
   * the Settings section with the influence rows.
   */
  function renderSceneQuality(el, crop, quality) {
    const score = document.createElement('span');
    score.className = 'qi-score';
    score.textContent = T('Quality {score}', { score: fmt3(quality) });
    const b = breakdown(crop);
    if (b) score.title = T('Sharpness {score}', { score: fmt3(b.base) });
    const box = document.createElement('span');
    box.className = 'qi-factors';
    for (const f of factors(b)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `qi-chip ${SIGN_CLASS[f.sign]}`;
      btn.dataset.factor = f.key;
      const sign = document.createElement('span');
      sign.className = 'qi-sign';
      sign.setAttribute('aria-hidden', 'true');
      sign.textContent = SIGN_GLYPH[f.sign];
      const label = document.createElement('span');
      label.className = 'qi-label';
      label.textContent = f.label;
      const change = Math.abs(f.delta) < 5e-4 ? FACTOR_TEXT.noEffect : _signed(f.delta);
      const tip = T('{factor}: {change}. {sharpness}. {hint}', {
        factor: f.text,
        change,
        sharpness: T('Sharpness {score}', { score: fmt3(b.base) }),
        hint: FACTOR_TEXT.hint,
      });
      btn.title = tip;
      btn.setAttribute('aria-label', tip);
      btn.append(sign, label);
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (typeof showSettings === 'function') showSettings('ratings');
      });
      box.append(btn);
    }
    // Always the same two children, so a photo with no factors still occupies the slot.
    el.replaceChildren(score, box);
  }

  /**
   * Run ``reload`` (which replaces every loaded row), then show the open scene
   * viewer's photo again from the new rows. Without this the viewer keeps the
   * old rows' scores and order until it is reopened.
   */
  async function reloadKeepingSceneViewer(reload) {
    const viewerOpen = () => !!(sceneDlg?.open && _currentScene && !_splitMode);
    const openRow = viewerOpen() ? _currentScene.images?.[currentImageIndex] : null;
    await reload();
    if (openRow && viewerOpen()) await _resortAndFocusSceneImage(openRow, false);
  }

  addSettingsRows();
  window.KestrelQualityInfluence = {
    renderSceneQuality, breakdown, factors, addSettingsRows, scoreWith, rowQualityWith, settingsInfluence, LEVELS,
    reloadKeepingSceneViewer,
  };
})();
