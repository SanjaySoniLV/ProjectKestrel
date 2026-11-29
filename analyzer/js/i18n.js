// Interface translations and translated bird names. Exposes one global, `T`.
//
// The English text is the key. Markup marks text with `data-i18n` (the
// element's own English text is the key) and attributes with
// `data-i18n-attr="title aria-label placeholder"`; code calls T('Open folder')
// or T.n(count, '{n} photo', '{n} photos'). A language file maps English to
// the translation and anything it lacks shows in English, so new or changed
// English text never breaks the UI. tools/i18n_check.py lists what is missing.
//
// The language is fixed for the life of the page: visualizer.py puts it in the
// start URL (?lang=) because pywebview's private-mode localStorage is empty on
// every launch, and changing it reloads the page. That is why the language
// file is read synchronously here, before any other script renders text.
//
// Bird names are a separate map loaded from the bridge once it is ready. They
// are display-only: species stay in English in the CSV, scene JSON and XMP.
(function () {
  'use strict';

  // Interface languages that ship. Adding one is a new i18n/<code>.json plus
  // a line here. `reviewed: false` marks text no native speaker has checked.
  const LANGUAGES = [
    { code: 'en', name: 'English', reviewed: true },
    { code: 'de', name: 'Deutsch', reviewed: false },
    { code: 'fr', name: 'Français', reviewed: false },
    { code: 'es', name: 'Español', reviewed: false },
    { code: 'pt', name: 'Português (Brasil)', reviewed: false },
    { code: 'ru', name: 'Русский', reviewed: false },
    { code: 'ja', name: '日本語', reviewed: false },
    { code: 'zh', name: '简体中文', reviewed: false },
    { code: 'hi', name: 'हिन्दी', reviewed: false },
    { code: 'bn', name: 'বাংলা', reviewed: false },
    { code: 'ta', name: 'தமிழ்', reviewed: false },
    { code: 'ml', name: 'മലയാളം', reviewed: false },
    { code: 'id', name: 'Bahasa Indonesia', reviewed: false },
    { code: 'th', name: 'ไทย', reviewed: false },
    { code: 'vi', name: 'Tiếng Việt', reviewed: false },
    { code: 'sw', name: 'Kiswahili', reviewed: false },
  ];
  const SETTINGS_KEY = 'kestrel-webviz-settings-v1';
  const CODE_RE = /^[a-z]{2}(-[a-z]{2})?$/;
  const ATTR_NAMES = ['title', 'aria-label', 'placeholder', 'data-tip', 'alt'];

  function _interpolate(text, vars) {
    if (!vars) return text;
    return String(text).replace(/\{(\w+)\}/g, (m, k) => (vars[k] != null ? String(vars[k]) : m));
  }

  /** Build a translator for `lang` over `dict` ({english: translation}). */
  function create(lang, dict) {
    const strings = (dict && typeof dict === 'object') ? dict : {};
    const locale = lang || 'en';
    let plurals = null;
    try { plurals = new Intl.PluralRules(locale); } catch (e) { plurals = new Intl.PluralRules('en'); }
    let numbers = null;
    try { numbers = new Intl.NumberFormat(locale); } catch (e) { numbers = new Intl.NumberFormat('en'); }

    function lookup(key) {
      const v = Object.prototype.hasOwnProperty.call(strings, key) ? strings[key] : null;
      if (typeof v === 'string' && v) return v;
      if (v && typeof v === 'object' && typeof v.other === 'string') return v.other;
      return key;
    }

    function tr(text, vars) {
      return _interpolate(lookup(String(text)), vars);
    }

    /** Plural text: English `one` / `other` forms; {n} is the formatted count. */
    tr.n = function (count, one, other, vars) {
      const n = Number(count) || 0;
      const all = Object.assign({ n: numbers.format(n) }, vars || {});
      const entry = strings[other];
      if (entry && typeof entry === 'object') {
        const form = entry[plurals.select(n)] || entry.other;
        if (typeof form === 'string' && form) return _interpolate(form, all);
      } else if (typeof entry === 'string' && entry) {
        return _interpolate(entry, all);
      }
      return _interpolate(n === 1 ? one : other, all);
    };

    tr.lang = locale;
    tr.number = (v, opts) => {
      try { return new Intl.NumberFormat(locale, opts).format(v); } catch (e) { return String(v); }
    };
    return tr;
  }

  // ── Choosing the language ────────────────────────────────────────────────

  function _storedSetting(key) {
    try {
      const s = JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}');
      return s && typeof s[key] === 'string' ? s[key] : '';
    } catch (e) {
      return '';  // storage blocked or corrupt: fall back to the defaults below
    }
  }

  /** Best shipped match for `wanted` ('auto' uses the system languages). */
  function resolveLanguage(wanted, systemLanguages, shipped) {
    const codes = (shipped || LANGUAGES).map(l => l.code);
    const pick = (raw) => {
      const c = String(raw || '').toLowerCase();
      if (codes.includes(c)) return c;
      const base = c.split('-')[0];
      return codes.includes(base) ? base : '';
    };
    if (wanted && wanted !== 'auto') return pick(wanted) || 'en';
    for (const sys of systemLanguages || []) {
      const hit = pick(sys);
      if (hit) return hit;
    }
    return 'en';
  }

  function _readDictSync(lang) {
    if (lang === 'en') return {};
    try {
      const xhr = new XMLHttpRequest();
      xhr.open('GET', `i18n/${lang}.json`, false);
      xhr.send(null);
      if (xhr.status !== 200) throw new Error(`HTTP ${xhr.status}`);
      const data = JSON.parse(xhr.responseText);
      return (data && typeof data.strings === 'object') ? data.strings : {};
    } catch (e) {
      console.warn(`[i18n] could not load ${lang}, showing English:`, e);
      return {};
    }
  }

  // ── Markup ───────────────────────────────────────────────────────────────

  // `data-i18n="Key"` replaces the whole text. A bare `data-i18n` translates
  // each of the element's own text nodes, so a label can keep child elements
  // (a hint, an icon) that are marked separately.
  function _applyTo(tr, el) {
    if (el.hasAttribute('data-i18n')) {
      const key = el.getAttribute('data-i18n');
      if (key) {
        const v = tr(key);
        if (el.textContent !== v) el.textContent = v;
      } else {
        for (const node of el.childNodes) {
          if (node.nodeType !== 3) continue;
          if (node.__i18nKey == null) {
            const text = node.nodeValue.replace(/\s+/g, ' ').trim();
            if (!text) continue;
            node.__i18nKey = text;
            node.__i18nPad = [/^\s/.test(node.nodeValue) ? ' ' : '', /\s$/.test(node.nodeValue) ? ' ' : ''];
          }
          const v = node.__i18nPad[0] + tr(node.__i18nKey) + node.__i18nPad[1];
          if (node.nodeValue !== v) node.nodeValue = v;
        }
      }
    }
    const attrs = el.getAttribute('data-i18n-attr');
    if (attrs) {
      for (const name of attrs.split(/\s+/)) {
        if (!ATTR_NAMES.includes(name)) continue;
        // Keep the English value so a repeat pass looks up the same key.
        const srcName = `data-i18n-src-${name}`;
        let key = el.getAttribute(srcName);
        if (key == null) {
          key = el.getAttribute(name);
          if (key == null) continue;
          el.setAttribute(srcName, key);
        }
        el.setAttribute(name, tr(key));
      }
    }
  }

  // `data-i18n-rich` is for a sentence with inline elements, such as
  // "Press <kbd>F</kbd> to favorite". The key keeps each child as a bare tag
  // around its text; the translation may move those tags, and the original
  // elements (with their attributes and ids) are reused in the new order.
  function richKey(el) {
    let key = '';
    for (const node of el.childNodes) {
      if (node.nodeType === 3) key += node.nodeValue;
      else if (node.nodeType === 1) {
        const tag = node.tagName.toLowerCase();
        key += tag === 'br' ? '<br>' : `<${tag}>${node.textContent}</${tag}>`;
      }
    }
    return key.replace(/\s+/g, ' ').trim();
  }

  function _applyRich(tr, el) {
    if (el.__i18nRich == null) el.__i18nRich = richKey(el);
    const key = el.__i18nRich;
    const text = tr(key);
    if (!key || text === key) return;
    const pool = Array.from(el.children);
    const take = (tag) => {
      const i = pool.findIndex(c => c.tagName.toLowerCase() === tag);
      return i < 0 ? null : pool.splice(i, 1)[0];
    };
    const out = [];
    for (const m of text.matchAll(/<br\s*\/?>|<([a-z]+)>([^<]*)<\/\1>|[^<]+|</gi)) {
      if (/^<br/i.test(m[0])) out.push(take('br') || document.createElement('br'));
      else if (m[1]) {
        const child = take(m[1].toLowerCase());
        if (!child) { out.push(document.createTextNode(m[2])); continue; }
        if (child.textContent) child.textContent = m[2];
        out.push(child);
      } else out.push(document.createTextNode(m[0]));
    }
    el.replaceChildren(...out, ...pool);  // elements the translation dropped stay, at the end
  }

  /** Translate every marked element under `root` (default: the document). */
  function apply(tr, root) {
    const scope = root || document;
    if (scope.nodeType === 1) _applyTo(tr, scope);
    if (scope.nodeType === 1 && scope.hasAttribute('data-i18n-rich')) _applyRich(tr, scope);
    if (!scope.querySelectorAll) return;
    scope.querySelectorAll('[data-i18n],[data-i18n-attr]').forEach(el => _applyTo(tr, el));
    scope.querySelectorAll('[data-i18n-rich]').forEach(el => _applyRich(tr, el));
  }

  // ── Bird names ───────────────────────────────────────────────────────────

  let _birdNames = null;  // null: show the stored English names

  function birdNameLanguage(uiLang) {
    const v = params.get('birds') || _storedSetting('bird_name_language') || 'same';
    if (v === 'same') return uiLang;
    return CODE_RE.test(v) ? v : 'en';
  }

  async function loadBirdNames(lang) {
    _birdNames = null;
    if (!lang || lang === 'en') return;
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.get_bird_name_translations) return;
    try {
      const res = await api.get_bird_name_translations(lang);
      if (res && res.success && res.map) _birdNames = res.map;
      else console.warn('[i18n] bird names unavailable:', res && res.error);
    } catch (e) {
      console.warn('[i18n] bird names failed to load:', e);
    }
    document.dispatchEvent(new CustomEvent('kestrel:bird-names-changed', { detail: { lang } }));
  }

  // ── Wiring ───────────────────────────────────────────────────────────────

  const params = new URLSearchParams(window.location ? window.location.search : '');
  const wanted = params.get('lang') || _storedSetting('language') || 'auto';
  const lang = resolveLanguage(wanted, (typeof navigator !== 'undefined' && navigator.languages) || []);
  const T = create(lang, _readDictSync(lang));  // eslint-disable-line no-restricted-syntax -- the one definition

  T.create = create;
  T.resolveLanguage = resolveLanguage;
  T.languages = () => LANGUAGES.slice();
  T.apply = (root) => apply(T, root);
  T.richKey = richKey;
  /** Display name for a stored (English) species label. */
  T.species = (name) => (_birdNames && name && _birdNames[name]) || name;
  T.birdNameLanguage = () => birdNameLanguage(lang);
  T.reloadBirdNames = () => loadBirdNames(birdNameLanguage(lang));

  /** Switch languages: the page reloads with the new choice in its URL. */
  T.setLanguage = function (code, birds) {
    const url = new URL(window.location.href);
    url.searchParams.set('lang', code === 'auto' || CODE_RE.test(code) ? code : 'auto');
    url.searchParams.set('birds', birds === 'same' || CODE_RE.test(birds || '') ? birds : 'same');
    window.location.replace(url.toString());
  };

  window.T = T;

  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.lang = lang;
    if (lang !== 'en') {
      // Hidden until translated, so the English markup never flashes up.
      // This file loads in <head>, before the body has been parsed.
      const root = document.documentElement;
      root.style.visibility = 'hidden';
      const reveal = setTimeout(() => { root.style.visibility = ''; }, 3000);
      document.addEventListener('DOMContentLoaded', () => {
        try {
          apply(T, document);
        } finally {
          clearTimeout(reveal);
          root.style.visibility = '';
        }
        // Markup that scripts add later (dialogs, templates) is translated as it arrives.
        new MutationObserver((records) => {
          for (const r of records) {
            for (const node of r.addedNodes) if (node.nodeType === 1) apply(T, node);
          }
        }).observe(document.body, { childList: true, subtree: true });
      });
    }
    if (window.pywebview && window.pywebview.api) T.reloadBirdNames();
    else window.addEventListener('pywebviewready', () => { T.reloadBirdNames(); });
  }
})();
