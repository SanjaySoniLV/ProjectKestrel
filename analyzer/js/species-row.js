// Species row: one chip per species on a scene (with Kestrel's confidence),
// an add button and Confirm, plus the picker that changes one chip. Shared by
// the scene viewer's top bar and Cull mode's header.
//
// A scene stores one species list and one "confirmed" flag in
// kestrel_scenedata.json (user_tags), and each bird crop keeps its own
// species. Changing a chip replaces that one species in the scene's list and
// confirms the scene; the crops' own predictions are never rewritten.
(function () {
  const HIGH = 0.8;
  const MID = 0.5;
  const RECENT_MAX = 6;
  const SEARCH_MAX = 8;

  const TEXT = {
    noSpecies: T('No species'),
    add: T('Add species'),
    confirmOne: T('✓ Confirm species'),
    confirmed: T('✓ Species confirmed'),
    confirmedToast: T('Species confirmed'),
    change: T('Change species'),
    addTitle: T('Add a species to this scene'),
    placeholder: T('Type a species…'),
    guesses: T("Kestrel's guesses"),
    outside: T("Outside this folder's regions"),
    outsideTip: T('Add a region in Folder settings to have Kestrel suggest these on its own.'),
    recent: T('Recent'),
    matches: T('Matches'),
    wildlife: T('Other wildlife'),
    loading: T('Looking at the birds…'),
    noGuesses: T('No saved species data for these birds. Type a name.'),
    remove: T('Remove from scene'),
    hintSwitch: T('Left / Right: other species'),
    hint: T('1–9 picks · Esc closes'),
  };

  const recent = [];
  let _open = null;

  function band(conf) {
    if (conf == null || !Number.isFinite(conf)) return 'none';
    if (conf >= HIGH) return 'high';
    return conf >= MID ? 'mid' : 'low';
  }

  function pct(p) { return `${Math.round(p * 100)}%`; }

  function familyOf(name) {
    const hit = typeof _lookupFamilyForSpecies === 'function' ? _lookupFamilyForSpecies(name) : null;
    return hit ? hit.family : '';
  }

  /** Visible bird crops of a scene grouped by species: Map name -> { conf, crops }. */
  function cropsBySpecies(rows) {
    const map = new Map();
    for (const r of rows || []) {
      if (rowHasOnlyHiddenCrops(r)) continue;
      for (const c of getRowCropRecords(r)) {
        const name = c.species;
        if (!_isMeaningfulSpeciesLabel(name) || isHiddenWildlifeLabel(r, name)) continue;
        const e = map.get(name) || { conf: 0, crops: [] };
        e.conf = Math.max(e.conf, Number(c.species_confidence) || 0);
        e.crops.push({ filename: r.filename, crop_index: c.crop_index });
        map.set(name, e);
      }
    }
    return map;
  }

  function computedTags(rows) {
    const { confThreshold, includeSecondary } = _currentSceneTagSettings();
    return _computeSceneTagsFromRows(rows || [], confThreshold, includeSecondary, true);
  }

  /** { chips: [{ name, conf, crops }], approved } for a scene's rows and scenedata entry. */
  function chipsFor(rows, entry) {
    const approved = entry?.user_tags?.finalized === true;
    const by = cropsBySpecies(rows);
    const names = approved ? (entry.user_tags.species || []) : computedTags(rows).species;
    const chips = [...new Set(names.map(String).filter(Boolean))].map(name => {
      const e = by.get(name);
      return { name, conf: e ? e.conf : null, crops: e ? e.crops : [] };
    });
    chips.sort((a, b) => (b.conf ?? -1) - (a.conf ?? -1) || a.name.localeCompare(b.name));
    return { chips, approved };
  }

  /**
   * The one species that names a scene (Cull mode's By species groups): the
   * first confirmed species, else the top chip the row shows, else ''. A guess
   * below the scene-tag threshold names nothing, so the group and the header
   * chips agree.
   */
  function sceneLabel(rows, entry) {
    const { chips, approved } = chipsFor(rows, entry);
    if (approved && entry.user_tags.species?.length) return String(entry.user_tags.species[0]);
    return chips[0]?.name || '';
  }

  /** True when a scene still needs a look: not confirmed, and some species is below the high band. */
  function needsCheck(rows, entry) {
    const { chips, approved } = chipsFor(rows, entry);
    if (approved) return false;
    return !chips.length || chips.some(c => band(c.conf) !== 'high');
  }

  /** Lowest-confidence chip's band, for the Cull mode rail dot. */
  function sceneBand(rows, entry) {
    const { chips, approved } = chipsFor(rows, entry);
    if (approved) return 'high';
    const confs = chips.map(c => c.conf ?? 0);
    return confs.length ? band(Math.min(...confs)) : 'none';
  }

  /** Write the scene's species list (and the families they imply) and mark it confirmed. */
  function writeScene(ctx, species, removed = []) {
    const entry = ctx.entry(true);
    if (!entry) return false;
    const before = entry.user_tags?.finalized === true ? entry.user_tags : computedTags(ctx.rows);
    const keep = new Set(species.map(familyOf).filter(Boolean));
    const gone = new Set(removed.map(familyOf).filter(Boolean));
    const families = [...new Set([...(before.families || []).filter(f => !gone.has(f) || keep.has(f)), ...keep])].sort();
    entry.image_filenames = ctx.rows.map(r => r.filename || '').filter(Boolean);
    entry.status = 'accepted';
    entry.user_tags = { ...(entry.user_tags || {}), species: [...new Set(species)].sort(), families, finalized: true };
    markDirty(ctx.root);
    return true;
  }

  function confirm(host) {
    const ctx = host && host.__spCtx;
    if (!ctx) return false;
    const { chips } = chipsFor(ctx.rows, ctx.entry(false));
    if (!writeScene(ctx, chips.map(c => c.name))) return false;
    showToast(TEXT.confirmedToast, 1600);
    ctx.onChanged();
    return true;
  }

  function apply(ctx, from, to) {
    const { chips } = chipsFor(ctx.rows, ctx.entry(false));
    let names = chips.map(c => c.name);
    if (from) names = names.filter(n => n !== from);
    if (to) names.push(to);
    writeScene(ctx, names, from && from !== to ? [from] : []);
    if (to) {
      const i = recent.indexOf(to);
      if (i >= 0) recent.splice(i, 1);
      recent.unshift(to);
      recent.length = Math.min(recent.length, RECENT_MAX);
    }
    ctx.onChanged();
  }

  // ── Row ───────────────────────────────────────────────────────────────────

  function span(cls, text) {
    const s = document.createElement('span');
    s.className = cls;
    if (text != null) s.textContent = text;
    return s;
  }

  /**
   * What a key in the picker's empty search box does beyond typing: Delete
   * removes the chip being changed; Left / Right move to the previous / next
   * chip of the scene (wrapping). Returns { remove: true }, { switchTo: name }
   * or null. Backspace is left out on purpose: holding it to clear the search
   * must never also delete the species.
   */
  function pickerKey(key, hasText, chipNames, current) {
    if (hasText || !current) return null;
    if (key === 'Delete') return { remove: true };
    if ((key === 'ArrowLeft' || key === 'ArrowRight') && chipNames.length > 1) {
      const i = Math.max(0, chipNames.indexOf(current));
      const n = chipNames.length;
      return { switchTo: chipNames[(i + (key === 'ArrowRight' ? 1 : -1) + n) % n] };
    }
    return null;
  }

  function kbd(actionId) {
    const k = KestrelKeys.primaryKey(actionId);
    if (!k) return null;
    const node = document.createElement('kbd');
    node.textContent = KestrelKeys.label(k);
    return node;
  }

  /**
   * Fill host with the row. ctx: { rows, root, entry(create) -> scenedata
   * entry, selected: species of the selected bird, onChanged() }.
   */
  function render(host, ctx) {
    if (!host) return;
    host.__spCtx = ctx;
    host.classList.add('sp-row');
    host.replaceChildren();
    const { chips, approved } = chipsFor(ctx.rows, ctx.entry(false));
    for (const chip of chips) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'k-btn--sm sp-chip' + (approved ? ' manual-approved' : '') + (chip.name === ctx.selected ? ' is-sel' : '');
      b.dataset.species = chip.name;
      const fam = familyOf(chip.name);
      b.title = TEXT.change + KestrelKeys.titleSuffix('speciesTag') + (fam ? ` · ${T.species(fam)}` : '');
      b.append(span(`sp-dot sp-dot--${band(chip.conf)}`), span('sp-name', T.species(chip.name)));
      if (chip.conf != null) b.append(span('sp-conf', pct(chip.conf)));
      b.append(span('sp-caret', '▾'));
      b.addEventListener('click', () => openPicker(b, ctx, chip));
      host.appendChild(b);
    }
    if (!chips.length) host.appendChild(span('sp-none', TEXT.noSpecies));
    const add = document.createElement('button');
    add.type = 'button';
    add.className = 'k-btn--sm sp-add';
    add.textContent = '+';
    add.title = TEXT.addTitle;
    add.setAttribute('aria-label', TEXT.add);
    add.addEventListener('click', () => openPicker(add, ctx, null));
    host.appendChild(add);
    if (approved) {
      host.appendChild(span('sp-done', TEXT.confirmed));
    } else if (chips.length) {
      const c = document.createElement('button');
      c.type = 'button';
      c.className = 'primary k-btn--sm sp-confirm';
      c.textContent = chips.length > 1 ? T.n(chips.length, 'Confirm {n} species', 'Confirm {n} species') : TEXT.confirmOne;
      const k = kbd('confirmSpecies');
      if (k) c.appendChild(k);
      c.addEventListener('click', () => confirm(host));
      host.appendChild(c);
    }
  }

  /** Outline the chip of the selected bird without re-rendering the row. */
  function select(host, name) {
    if (!host || !host.__spCtx) return;
    host.__spCtx.selected = name;
    host.querySelectorAll('.sp-chip').forEach(b => b.classList.toggle('is-sel', b.dataset.species === name));
  }

  /** Open the picker on the selected bird's chip (or the first chip, or Add). */
  function openForSelected(host) {
    const ctx = host && host.__spCtx;
    if (!ctx) return false;
    const { chips } = chipsFor(ctx.rows, ctx.entry(false));
    const chip = chips.find(c => c.name === ctx.selected) || chips[0] || null;
    const anchor = (chip && host.querySelector(`.sp-chip[data-species="${CSS.escape(chip.name)}"]`)) || host.querySelector('.sp-add') || host;
    openPicker(anchor, ctx, chip);
    return true;
  }

  // ── Picker ────────────────────────────────────────────────────────────────

  function close() {
    if (!_open) return;
    const o = _open;
    _open = null;
    document.removeEventListener('mousedown', o.outside, true);
    o.pop.remove();
    if (o.anchor && o.anchor.isConnected) o.anchor.focus({ preventScroll: true });
  }

  function isOpen() { return !!_open; }

  function place(pop, anchor) {
    const r = anchor.getBoundingClientRect();
    const w = pop.offsetWidth || 360;
    pop.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left))}px`;
    const below = r.bottom + 6;
    const h = pop.offsetHeight || 300;
    pop.style.top = `${below + h > window.innerHeight - 8 ? Math.max(8, r.top - h - 6) : below}px`;
  }

  function folderRegionsFallback() {
    return typeof _getCurrentBirdRegions === 'function' ? _getCurrentBirdRegions() : ['NA'];
  }

  function openPicker(anchor, ctx, chip) {
    close();
    const pop = document.createElement('div');
    pop.className = 'sp-pick';
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', chip ? TEXT.change : TEXT.add);
    const head = span('sp-pick-head');
    head.style.display = 'block';
    const id = 'spPickInput';
    const lab = document.createElement('label');
    lab.htmlFor = id;
    lab.textContent = chip ? T('Change {species} to', { species: T.species(chip.name) }) : TEXT.addTitle;
    const inp = document.createElement('input');
    inp.id = id;
    inp.className = 'sp-pick-input';
    inp.type = 'text';
    inp.autocomplete = 'off';
    inp.placeholder = TEXT.placeholder;
    head.append(lab, inp);
    const list = document.createElement('div');
    list.className = 'sp-pick-list';
    list.setAttribute('role', 'listbox');
    const foot = document.createElement('div');
    foot.className = 'sp-pick-foot';
    const remove = () => { close(); apply(ctx, chip.name, null); };
    const host = anchor.closest('.sp-row');
    const chipNames = chip && host ? chipsFor(ctx.rows, ctx.entry(false)).chips.map(c => c.name) : [];
    if (chip) {
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'sp-pick-remove';
      rm.textContent = TEXT.remove;
      const del = document.createElement('kbd');
      del.textContent = KestrelKeys.label('Delete');
      rm.appendChild(del);
      rm.addEventListener('click', remove);
      foot.appendChild(rm);
    }
    foot.appendChild(span('sp-pick-hint', chipNames.length > 1 ? `${TEXT.hintSwitch} · ${TEXT.hint}` : TEXT.hint));
    pop.append(head, list, foot);
    (anchor.closest('dialog') || document.body).appendChild(pop);

    const st = { items: [], hi: 0, guesses: null, regions: null, seq: 0 };
    const pick = (name) => {
      if (!name) return;
      close();
      if (chip && name === chip.name) { confirm(anchor.closest('.sp-row')); return; }
      apply(ctx, chip ? chip.name : null, name);
    };

    const item = (entry, n, opts = {}) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'sp-pick-item' + (opts.out ? ' is-out' : '');
      b.setAttribute('role', 'option');
      b.append(span('sp-pick-num', n <= 9 ? String(n) : ''));
      if (!opts.out) b.append(span(`sp-dot sp-dot--${entry.prob != null ? band(entry.prob) : 'none'}`));
      else b.append(span('sp-dot sp-dot--none'));
      b.append(span('sp-pick-name', T.species(entry.species)));
      if (opts.out && entry.regions && entry.regions.length) {
        b.append(span('sp-pick-region', entry.regions.map(r => r.label).join(', ')));
      } else if (opts.fam) {
        b.append(span('sp-pick-fam', T.species(opts.fam)));
      }
      if (entry.prob != null) b.append(span('sp-pick-pct', pct(entry.prob)));
      b.addEventListener('click', () => pick(entry.species));
      return b;
    };

    const paintHi = () => {
      list.querySelectorAll('.sp-pick-item').forEach((b, i) => {
        b.classList.toggle('is-hi', i === st.hi);
        b.setAttribute('aria-selected', i === st.hi ? 'true' : 'false');
      });
      list.querySelector('.is-hi')?.scrollIntoView({ block: 'nearest' });
    };

    const sec = (text) => list.appendChild(span('sp-pick-sec', text));

    const showGuesses = () => {
      list.replaceChildren();
      st.items = [];
      const g = st.guesses;
      if (!g) { list.appendChild(span('sp-pick-note', TEXT.loading)); return; }
      const seen = new Set();
      const add = (entry, opts) => {
        if (seen.has(entry.species)) return;
        seen.add(entry.species);
        st.items.push(entry.species);
        list.appendChild(item(entry, st.items.length, opts));
      };
      if (g.guesses.length) {
        sec(TEXT.guesses);
        g.guesses.forEach(e => add(e, { fam: e.family || familyOf(e.species) }));
      }
      if (g.outside.length) {
        sec(TEXT.outside);
        g.outside.forEach(e => add(e, { out: true }));
        list.appendChild(span('sp-pick-tip', TEXT.outsideTip));
      }
      const rec = recent.filter(n => !seen.has(n) && (!chip || n !== chip.name));
      if (rec.length) {
        sec(TEXT.recent);
        rec.forEach(n => add({ species: n, prob: null }, { fam: familyOf(n) }));
      }
      if (!st.items.length) list.appendChild(span('sp-pick-note', TEXT.noGuesses));
      st.hi = 0;
      paintHi();
    };

    // Wildlife matches only where the folder shows wildlife (Folder settings).
    const wantWildlife = !!window.pywebview?.api?.search_wildlife && !ctx.rows.some(r => rowIgnoresWildlife(r));
    const search = async (q) => {
      const my = ++st.seq;
      const call = async (fn) => {
        try {
          const r = await fn();
          return (r && r.success && Array.isArray(r.results)) ? r.results : [];
        } catch (e) {
          kdebug('[species-row] search failed:', e);
          return [];
        }
      };
      const [birds, wild] = await Promise.all([
        call(() => window.pywebview.api.search_birds(q, st.regions || folderRegionsFallback(), SEARCH_MAX)),
        wantWildlife ? call(() => window.pywebview.api.search_wildlife(q, SEARCH_MAX)) : [],
      ]);
      if (my !== st.seq || _open?.pop !== pop) return;
      list.replaceChildren();
      st.items = [];
      if (birds.length) sec(TEXT.matches);
      for (const rec of birds) {
        st.items.push(rec.canonical_common_name);
        list.appendChild(item({ species: rec.canonical_common_name, prob: null }, st.items.length, { fam: rec.family_common }));
      }
      if (wild.length) sec(TEXT.wildlife);
      for (const e of wild) {
        st.items.push(e.species);
        list.appendChild(item({ species: e.species, prob: null }, st.items.length, { fam: e.family }));
      }
      if (!birds.length && !wild.length) {
        sec(TEXT.matches);
        st.items.push(q);
        const b = item({ species: q, prob: null }, 1);
        b.querySelector('.sp-pick-name').textContent = T('Use "{name}"', { name: q });
        list.appendChild(b);
      }
      st.hi = 0;
      paintHi();
    };

    let timer = 0;
    inp.addEventListener('input', () => {
      clearTimeout(timer);
      const q = inp.value.trim();
      if (!q) { st.seq++; showGuesses(); return; }
      timer = setTimeout(() => search(q), 120);
    });
    inp.addEventListener('keydown', (e) => {
      // Keys typed here are the picker's, never the viewer's or Cull mode's.
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); close(); return; }
      const act = pickerKey(e.key, !!inp.value, chipNames, chip && chip.name);
      if (act) {
        e.preventDefault();
        if (act.remove) { remove(); return; }
        const next = chipsFor(ctx.rows, ctx.entry(false)).chips.find(c => c.name === act.switchTo);
        const a = next && host.querySelector(`.sp-chip[data-species="${CSS.escape(next.name)}"]`);
        if (a) openPicker(a, ctx, next);
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!st.items.length) return;
        st.hi = (st.hi + (e.key === 'ArrowDown' ? 1 : -1) + st.items.length) % st.items.length;
        paintHi();
        return;
      }
      if (e.key === 'Enter') {
        e.preventDefault();
        pick(st.items[st.hi] || inp.value.trim());
        return;
      }
      if (/^[1-9]$/.test(e.key) && !inp.value && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        pick(st.items[Number(e.key) - 1]);
      }
    });
    pop.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); close(); }
    });

    const outside = (e) => { if (!pop.contains(e.target) && e.target !== anchor) close(); };
    document.addEventListener('mousedown', outside, true);
    _open = { pop, anchor, outside };
    showGuesses();
    place(pop, anchor);
    inp.focus();

    const crops = chip ? chip.crops : [...cropsBySpecies(ctx.rows).values()].flatMap(e => e.crops);
    const done = (g) => {
      if (_open?.pop !== pop) return;
      st.guesses = g;
      st.regions = g.regions && g.regions.length ? g.regions : null;
      if (!inp.value.trim()) showGuesses();
      place(pop, anchor);
    };
    if (!crops.length || !window.pywebview?.api?.get_species_guesses) {
      done({ guesses: [], outside: [], regions: [] });
      return;
    }
    window.pywebview.api.get_species_guesses(ctx.root, crops).then((res) => {
      done(res && res.success ? res : { guesses: [], outside: [], regions: [] });
    }).catch((e) => {
      kdebug('[species-row] guesses failed:', e);
      done({ guesses: [], outside: [], regions: [] });
    });
  }

  window.KestrelSpeciesRow = {
    render, select, confirm, openForSelected, close, isOpen, needsCheck, sceneBand, chipsFor, sceneLabel, pickerKey, band,
  };
})();
