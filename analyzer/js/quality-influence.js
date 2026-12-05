// Head visibility and occlusion influence on the quality score
// (kestrel_analyzer/quality_adjust.py does the scoring; this file is the UI):
//   * two Settings rows under "Quality scorer" (settings.js reads and saves them)
//   * the scene viewer's (+)/(−)/(~) rows beside the quality score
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

  /**
   * The rows to show for a breakdown: [{ key, sign: '+' | '-' | '~', text,
   * delta }]. ``sign`` is '~' when Kestrel is unsure.
   */
  function factors(b) {
    const out = [];
    if (!b) return out;
    if (b.head) {
      const p = b.head.p;
      const sign = p >= HEAD_SURE ? '+' : p <= HEAD_HIDDEN ? '-' : '~';
      out.push({ key: 'head', sign, text: p >= 0.5 ? FACTOR_TEXT.headShown : FACTOR_TEXT.headHidden, delta: b.head.delta });
    }
    if (b.occ && b.occ.p > OCC_SHOWN) {
      out.push({ key: 'occ', sign: b.occ.p > OCC_SURE ? '-' : '~', text: FACTOR_TEXT.covered, delta: b.occ.delta });
    }
    return out;
  }

  const _signed = d => (d < 0 ? '−' : '+') + Math.abs(d).toFixed(3);
  const SIGN_GLYPH = { '+': '+', '-': '−', '~': '~' };
  const SIGN_CLASS = { '+': 'is-plus', '-': 'is-minus', '~': 'is-unsure' };

  /**
   * Write "Quality 0.620" into `el` and, when the influence settings apply,
   * one row per factor Kestrel noticed: (+) green, (−) red, (~) grey when it
   * is unsure. Hovering a row shows the exact change to the score; clicking
   * it opens the Settings section with the influence rows.
   */
  function renderSceneQuality(el, crop, quality) {
    el.textContent = T('Quality {score}', { score: fmt3(quality) });
    const b = breakdown(crop);
    const rows = factors(b);
    if (!rows.length) return;
    // Shown on hover only, beside the score, so revealing it moves no row.
    const base = document.createElement('span');
    base.className = 'qf-base';
    base.textContent = ` (${T('Sharpness {score}', { score: fmt3(b.base) })})`;
    el.append(base);
    const box = document.createElement('div');
    box.className = 'qf-list';
    for (const f of rows) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `qf ${SIGN_CLASS[f.sign]}`;
      btn.dataset.factor = f.key;
      const sign = document.createElement('span');
      sign.className = 'qf-sign';
      sign.textContent = SIGN_GLYPH[f.sign];
      const text = document.createElement('span');
      text.className = 'qf-text';
      text.textContent = f.text;
      const delta = document.createElement('span');
      delta.className = 'qf-delta';
      delta.textContent = Math.abs(f.delta) < 5e-4 ? FACTOR_TEXT.noEffect : _signed(f.delta);
      btn.append(sign, text, delta);
      btn.title = FACTOR_TEXT.hint;
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (typeof showSettings === 'function') showSettings('ratings');
      });
      box.append(btn);
    }
    el.append(box);
  }

  addSettingsRows();
  window.KestrelQualityInfluence = {
    renderSceneQuality, breakdown, factors, addSettingsRows, scoreWith, rowQualityWith, settingsInfluence, LEVELS,
  };
})();
