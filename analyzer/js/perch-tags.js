// Species names a folder shares to Perch: the ones the user confirmed, plus
// Kestrel's own names for scenes nobody confirmed. Perch marks the second kind
// as unconfirmed.
//
// The names are worked out here rather than in the uploader because the
// confidence threshold, the secondary-species option and hidden wildlife are
// all applied in the browser: a perch has to show what this window shows.
(function () {
  const TEXT = {
    unconfirmed: T('Not confirmed yet. Perch shows this as a suggestion.'),
    confirmedNow: T('Species confirmed'),
  };

  /** Highest confidence, 0-1, of each species and family named in `tags`. */
  function confidence(sceneRows, tags) {
    const names = new Set([...tags.species, ...tags.families]);
    const out = {};
    const add = (name, score) => {
      const n = Number(score);
      if (names.has(name) && n > 0 && n <= 1) out[name] = Math.max(out[name] || 0, n);
    };
    for (const r of sceneRows) {
      add(r.species, r.species_confidence);
      add(r.family, r.family_confidence);
      for (const s of parseSecondarySpecies(r)) add(s.name, s.score);
      for (const f of parseSecondaryFamilies(r)) add(f.name, f.score);
    }
    return out;
  }

  /** Map of scene id -> { species, families, confidence } for a folder's unconfirmed scenes. */
  function suggested(rootPath, skipRejected) {
    const scenes = _scenedata[rootPath]?.scenes || {};
    const byScene = new Map();
    for (const r of rows) {
      if ((r.__rootPath || '') !== rootPath) continue;
      const id = String(r.scene_count);
      if (scenes[id]?.user_tags?.finalized === true) continue;
      if (skipRejected && getRawCullStatus(r) === 'reject') continue;
      if (!byScene.has(id)) byScene.set(id, []);
      byScene.get(id).push(r);
    }
    const { confThreshold, includeSecondary } = _currentSceneTagSettings();
    const out = {};
    for (const [id, sceneRows] of byScene) {
      const tags = _computeSceneTagsFromRows(sceneRows, confThreshold, includeSecondary, true);
      if (tags.species.length || tags.families.length) out[id] = { ...tags, confidence: confidence(sceneRows, tags) };
    }
    return out;
  }

  /** Give a preflight's unconfirmed scenes the names that will be uploaded. */
  function fillPreflight(preflight, rootPath, skipRejected) {
    const tags = suggested(rootPath, skipRejected);
    for (const s of preflight?.scenes || []) {
      if (s.reviewed) continue;
      const t = tags[String(s.sceneId)];
      s.species = t ? t.species : [];
      s.families = t ? t.families : [];
    }
  }

  /** The chip row of one scene card in the Share dialog, or null with no names. */
  function chipRow(scene) {
    const names = [...(scene.species || []), ...(scene.families || [])];
    if (!names.length) return null;
    const row = document.createElement('div');
    row.className = 'perch-card-chips';
    const shown = names.slice(0, 3);
    for (const name of shown) {
      const chip = document.createElement('span');
      chip.className = 'chip ' + (scene.reviewed ? 'manual-approved' : 'unconfirmed');
      if (!scene.reviewed) chip.title = TEXT.unconfirmed;
      chip.textContent = T.species(name);
      row.appendChild(chip);
    }
    if (names.length > shown.length) {
      const more = document.createElement('span');
      more.className = 'chip more';
      more.textContent = `+${names.length - shown.length}`;
      row.appendChild(more);
    }
    return row;
  }

  /** Preview line for a scene whose only change is that its names were confirmed. */
  function confirmedLine() {
    const line = document.createElement('div');
    line.className = 'perch-tag-sync-diff';
    line.textContent = TEXT.confirmedNow;
    return line;
  }

  window.KestrelPerchTags = { suggested, fillPreflight, chipRow, confirmedLine };
})();
