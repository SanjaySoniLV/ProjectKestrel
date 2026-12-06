// Scene grid layout density: Relaxed (the default) or Compact, picked in the
// View menu. A class on #sceneGrid switches the spacing tokens in css/base.css,
// so changing it needs no re-render. The choice is the gridDensity setting.
(function () {
  'use strict';

  const KEY = 'gridDensity';
  const MODES = ['relaxed', 'compact'];
  const DEFAULT_MODE = 'relaxed';

  function normalize(mode) {
    return MODES.includes(mode) ? mode : DEFAULT_MODE;
  }

  function current() {
    return normalize(getSetting(KEY, DEFAULT_MODE));
  }

  /** Put the density class on the grid and mark the matching View-menu button. */
  function apply(mode) {
    const m = normalize(mode === undefined ? current() : mode);
    const grid = document.getElementById('sceneGrid');
    if (grid) {
      for (const x of MODES) grid.classList.toggle('density-' + x, x === m);
    }
    const seg = document.getElementById('gridDensitySeg');
    if (seg) {
      seg.querySelectorAll('button[data-value]').forEach((b) => {
        const on = b.dataset.value === m;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    return m;
  }

  /** Apply a density and save it (mergeSetting also writes the backend settings file). */
  function set(mode) {
    const m = apply(mode);
    mergeSetting(KEY, m);
    return m;
  }

  document.getElementById('gridDensitySeg')?.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-value]');
    if (b) set(b.dataset.value);
  });
  apply();

  window.KestrelGridDensity = { MODES, normalize, current, apply, set };
})();
