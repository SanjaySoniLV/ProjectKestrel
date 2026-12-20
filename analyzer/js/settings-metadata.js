// Settings > Metadata export: default XMP fields and optional family-grouped
// species keyword hierarchy for Lightroom Classic.
(function () {
  'use strict';

  const DEFAULT_FIELDS = {
    rating: true,
    label: true,
    species: true,
    family: true,
    quality: true,
    favorite: true,
  };

  const FIELD_DEFS = [
    ['rating', T('Star Rating'), T('xmp:Rating (0–5 stars).')],
    ['label', T('Color Label'), T('xmp:Label — Green/Red for Accept/Reject.')],
    ['species', T('Species Tag'), T('kestrel:Species + species keyword.')],
    ['family', T('Family Tag'), T('kestrel:Family + family keyword.')],
    ['quality', T('Quality Score'), T('kestrel:QualityScore (0–1).')],
    ['favorite', T('Favorite'), T('kestrel:Favorite + Kestrel|Favorite keyword, and Kestrel|Favorite|Best for best photos.')],
  ];

  const TEXT = {
    title: T('Metadata export'),
    intro: T('Defaults for Write Photo Metadata and Cull mode. Existing files are never changed until you write metadata.'),
    hierarchyLabel: T('Species keyword layout'),
    hierarchyHint: T('Separate branches write Kestrel|Species|… and Kestrel|Family|… in flat keywords. Grouped by family writes one tree for Lightroom Classic and keeps flat names in dc:subject.'),
    optSeparate: T('Separate branches (default)'),
    optFamily: T('Grouped by family'),
    topLevelLabel: T('Top-level keyword'),
    topLevelHint: T('Parent folder above each bird family. Leave blank to start directly with family names.'),
    topLevelPlaceholder: T('None (start with family)'),
    fieldsHeading: T('Default fields to write'),
    fieldsHint: T('Preselected in Write Photo Metadata and used when finishing a Cull mode pass.'),
    languageLabel: T('Species name language'),
    languageHint: T('Language for species keywords. Family names and Kestrel\'s own species field stay in English.'),
    optEnglish: T('English (default)'),
    optSameAsApp: T('Same as bird names in the app'),
    exampleSeparate: T('Example: {path}', { path: 'Kestrel|Species|Atlantic Puffin, Kestrel|Family|Alcidae' }),
  };

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function cleanTopLevel(raw) {
    if (typeof raw !== 'string') return '';
    return raw
      .replace(/[\x00-\x1f\x7f]+/g, '')
      .split('|')
      .map(s => s.trim())
      .filter(Boolean)
      .join('|')
      .slice(0, 64)
      .replace(/\|+$/, '')
      .trim();
  }

  function formatPreview(mode, topRaw) {
    if (mode !== 'family') return TEXT.exampleSeparate;
    const top = cleanTopLevel(topRaw);
    const parts = top ? [...top.split('|'), 'Alcidae', 'Atlantic Puffin'] : ['Alcidae', 'Atlantic Puffin'];
    return T('Example: {path}', { path: parts.join(' › ') });
  }

  function updateVisibilityAndPreview() {
    const sel = document.getElementById('xmpSpeciesHierarchy');
    const topRow = document.getElementById('xmpTopLevelRow');
    const topInput = document.getElementById('xmpSpeciesTopLevel');
    const preview = document.getElementById('xmpHierarchyPreview');
    if (!sel) return;
    const isFamily = sel.value === 'family';
    if (topRow) topRow.classList.toggle('hidden', !isFamily);
    if (preview) preview.textContent = formatPreview(sel.value, topInput ? topInput.value : '');
  }

  function buildOption(value, label) {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = label;
    return opt;
  }

  // Bird-name language code for species keywords, or '' for English.
  function speciesLanguage() {
    if (getSetting('xmp_species_language', 'en') !== 'app') return '';
    const code = typeof T.birdNameLanguage === 'function' ? T.birdNameLanguage() : 'en';
    return code && code !== 'en' ? code : '';
  }

  function buildLabelWithHint(forId, title, hint) {
    const lbl = el('label', 'k-row-label', title);
    if (forId) lbl.setAttribute('for', forId);
    lbl.appendChild(el('span', 'k-row-hint', hint));
    return lbl;
  }

  function open() {
    const pane = document.getElementById('metadataPane');
    if (!pane) return;

    const mode = getSetting('xmp_species_hierarchy', 'separate') === 'family' ? 'family' : 'separate';
    const rawTop = getSetting('xmp_species_top_level', 'Birds');
    const topLevel = typeof rawTop === 'string' ? rawTop : 'Birds';
    const savedFields = getSetting('xmp_fields', DEFAULT_FIELDS);
    const fields = { ...DEFAULT_FIELDS, ...(savedFields && typeof savedFields === 'object' ? savedFields : {}) };

    pane.replaceChildren();
    pane.appendChild(el('h4', 'settings-pane-title', TEXT.title));
    pane.appendChild(el('p', 'settings-pane-intro', TEXT.intro));

    // Species keyword hierarchy mode
    const modeRow = el('div', 'k-row');
    modeRow.appendChild(buildLabelWithHint('xmpSpeciesHierarchy', TEXT.hierarchyLabel, TEXT.hierarchyHint));
    const sel = document.createElement('select');
    sel.id = 'xmpSpeciesHierarchy';
    sel.appendChild(buildOption('separate', TEXT.optSeparate));
    sel.appendChild(buildOption('family', TEXT.optFamily));
    sel.value = mode;
    sel.addEventListener('change', updateVisibilityAndPreview);
    modeRow.appendChild(sel);
    pane.appendChild(modeRow);

    // Configurable top-level parent keyword (empty = start with family)
    const topRow = el('div', 'k-row');
    topRow.id = 'xmpTopLevelRow';
    topRow.appendChild(buildLabelWithHint('xmpSpeciesTopLevel', TEXT.topLevelLabel, TEXT.topLevelHint));
    const topInput = document.createElement('input');
    topInput.id = 'xmpSpeciesTopLevel';
    topInput.type = 'text';
    topInput.className = 'settings-path';
    topInput.maxLength = 64;
    topInput.placeholder = TEXT.topLevelPlaceholder;
    topInput.value = topLevel;
    topInput.addEventListener('input', updateVisibilityAndPreview);
    topRow.appendChild(topInput);
    pane.appendChild(topRow);

    const langRow = el('div', 'k-row');
    langRow.appendChild(buildLabelWithHint('xmpSpeciesLanguage', TEXT.languageLabel, TEXT.languageHint));
    const langSel = document.createElement('select');
    langSel.id = 'xmpSpeciesLanguage';
    langSel.appendChild(buildOption('en', TEXT.optEnglish));
    langSel.appendChild(buildOption('app', TEXT.optSameAsApp));
    langSel.value = getSetting('xmp_species_language', 'en') === 'app' ? 'app' : 'en';
    langRow.appendChild(langSel);
    pane.appendChild(langRow);

    const preview = el('div', 'settings-metadata-preview', '');
    preview.id = 'xmpHierarchyPreview';
    pane.appendChild(preview);

    // Default fields to write
    const fieldsCard = el('div', 'settings-card');
    const fieldsHeader = el('div', 'settings-metadata-fields-head');
    fieldsHeader.appendChild(el('div', 'k-row-label', TEXT.fieldsHeading));
    fieldsHeader.appendChild(el('div', 'k-row-hint', TEXT.fieldsHint));
    fieldsCard.appendChild(fieldsHeader);

    for (const [key, title, desc] of FIELD_DEFS) {
      const id = `settingsXmpField_${key}`;
      const row = el('div', 'k-row');
      row.appendChild(buildLabelWithHint(id, title, desc));
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.className = 'k-switch';
      cb.id = id;
      cb.dataset.settingsXmpField = key;
      cb.checked = !!fields[key];
      row.appendChild(cb);
      fieldsCard.appendChild(row);
    }
    pane.appendChild(fieldsCard);

    updateVisibilityAndPreview();
  }

  function read(existing) {
    const base = existing && typeof existing === 'object' ? existing : {};
    const sel = document.getElementById('xmpSpeciesHierarchy');
    const topInput = document.getElementById('xmpSpeciesTopLevel');
    const langSel = document.getElementById('xmpSpeciesLanguage');
    const pane = document.getElementById('metadataPane');
    if (!sel || !pane || !pane.hasChildNodes()) {
      return {
        xmp_species_hierarchy: base.xmp_species_hierarchy === 'family' ? 'family' : 'separate',
        xmp_species_top_level: typeof base.xmp_species_top_level === 'string' ? base.xmp_species_top_level : 'Birds',
        xmp_species_language: base.xmp_species_language === 'app' ? 'app' : 'en',
        xmp_fields: { ...DEFAULT_FIELDS, ...(base.xmp_fields || {}) },
      };
    }
    const xmpFields = { ...DEFAULT_FIELDS };
    pane.querySelectorAll('input[data-settings-xmp-field]').forEach(cb => {
      xmpFields[cb.dataset.settingsXmpField] = !!cb.checked;
    });
    return {
      xmp_species_hierarchy: sel.value === 'family' ? 'family' : 'separate',
      xmp_species_top_level: topInput ? cleanTopLevel(topInput.value) : 'Birds',
      xmp_species_language: langSel && langSel.value === 'app' ? 'app' : 'en',
      xmp_fields: xmpFields,
    };
  }

  window.KestrelMetadataSettings = { open, read, speciesLanguage };
})();
