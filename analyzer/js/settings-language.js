// Settings > General > Language: the interface language and the bird-name
// language. The page has to reload to change language (js/i18n.js fixes it at
// load), so the folders that were open are reopened after the reload.
(function () {
  'use strict';

  const REOPEN_KEY = 'kestrel-reopen-after-language-change';

  function _option(value, label) {
    const o = document.createElement('option');
    o.value = value;
    o.textContent = label;
    return o;
  }

  /** Fill both menus from the shipped languages and the current settings. */
  async function fill() {
    const ui = document.getElementById('settingsLanguage');
    const birds = document.getElementById('settingsBirdNameLanguage');
    if (!ui || !birds) return;
    ui.replaceChildren(_option('auto', T('Same as my computer')));
    for (const l of T.languages()) {
      ui.appendChild(_option(l.code, l.reviewed ? l.name : T('{name} (not yet reviewed)', { name: l.name })));
    }
    ui.value = getSetting('language', 'auto');
    if (!ui.value) ui.value = 'auto';

    birds.replaceChildren(_option('same', T('Same as the interface')), _option('en', 'English'));
    try {
      const res = await window.pywebview?.api?.get_bird_name_languages?.();
      for (const l of (res && res.languages) || []) birds.appendChild(_option(l.code, l.name_native));
    } catch (e) {
      console.warn('[language] bird-name languages unavailable:', e);
    }
    birds.value = getSetting('bird_name_language', 'same');
    if (!birds.value) birds.value = 'same';
  }

  /** The values to save, or the existing ones when the menus are missing. */
  function read(existing) {
    const ui = document.getElementById('settingsLanguage');
    const birds = document.getElementById('settingsBirdNameLanguage');
    return {
      language: ui ? ui.value : (existing.language || 'auto'),
      bird_name_language: birds ? birds.value : (existing.bird_name_language || 'same'),
    };
  }

  /** After a save: reload into the new language when it is safe to. */
  function applyIfChanged(prev, next) {
    const before = [prev.language || 'auto', prev.bird_name_language || 'same'].join('|');
    if (before === [next.language, next.bird_name_language].join('|')) return;
    if (typeof dirty !== 'undefined' && dirty) {
      showToast(T('The new language appears after you save your changes and reopen Kestrel.'), 6000);
      return;
    }
    const open = [...new Set((typeof rows !== 'undefined' ? rows : []).map(r => r.__rootPath).filter(Boolean))];
    try {
      sessionStorage.setItem(REOPEN_KEY, JSON.stringify(open));
    } catch (e) {
      console.warn('[language] folders will not reopen after the reload:', e);
    }
    T.setLanguage(next.language, next.bird_name_language);
  }

  /** Reopen the folders that were open before a language change. */
  async function reopenFolders() {
    let open = [];
    try {
      open = JSON.parse(sessionStorage.getItem(REOPEN_KEY) || '[]');
      sessionStorage.removeItem(REOPEN_KEY);
    } catch (e) {
      console.warn('[language] could not read the folders to reopen:', e);
    }
    if (!Array.isArray(open) || open.length === 0) return;
    await waitForPywebview();
    if (open.length === 1) await loadFolderFromPath(open[0]);
    else await loadMultipleFolders(open);
  }

  window.KestrelLanguageSettings = { fill, read, applyIfChanged };
  // Bird names arrive from the bridge after the first paint; repaint once they do.
  document.addEventListener('kestrel:bird-names-changed', () => {
    if (typeof rows !== 'undefined' && rows.length > 0 && typeof renderScenes === 'function') {
      renderScenes().catch(e => console.warn('[language] repaint failed:', e));
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    reopenFolders().catch(e => console.warn('[language] reopening folders failed:', e));
  });
})();
