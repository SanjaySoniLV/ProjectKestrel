    // ── Unified search box: species/family filter or smart search (SigLIP 2) ──
    // One box. classify_search_query (query_parser.classify_query) routes each
    // query: a query that is only a species / family name ("Roseate Spoonbill",
    // "spoonbills") keeps the classic timeline filter; anything else ("spoonbill
    // wading", "bird in flight at sunset") is a smart search over the SigLIP 2
    // crop AND whole-frame embeddings, with detected bird names shown as
    // removable pills inside the box itself. aggregateScenes() hands the scene list to
    // smartSearchApply(), which keeps the matching scenes in score order and
    // points each card at its best-matching image. Folders without embeddings
    // show the "upgrade folder" prompt in the box's right-aligned status area.
    const SMART_SEARCH_LIMIT = 48;
    const SMART_SEARCH_EXAMPLES = ['perched on a tree', 'foraging in grass', 'feeding from a flower', 'bird in flight'];
    // A query that is the start of a species/family name in the loaded folders
    // ("purple" on the way to "purple gallinule") shows the instant tag filter
    // and only asks the classifier (which may start a whole-library smart
    // search) once typing pauses this long on top of the input debounce.
    const SMART_PREFIX_SETTLE_MS = 900;
    const SMART_CHIP_KIND_LABEL = {
      species: 'species', family: 'family', wildlife: 'wildlife', group: 'species group',
    };
    const _smart = {
      route: { query: '', kind: 'empty', labels: [] }, // how the current query was classified
      tags: { species: [], families: [] },             // tags in the loaded folders (classifier hint)
      tagIndex: null,                                  // lazily built from tags (see _smartTagIndex)
      query: '',          // query the current scores belong to
      seq: 0,             // bumps per request so stale replies are dropped
      scores: null,       // Map(rootPath\0filename -> score) or null
      percents: new Map(),// rootPath\0filename -> 0-100 match percent (semantic results only)
      pending: false,
      matchCount: 0,
      needsIndex: [],     // [{root, indexed, total, upgrade}]
      reanalyze: [],      // [{root, reason}] folders too old to upgrade
      chips: [],          // detected filters [{kind, label, text, labels, hits}]
      disabled: new Set(),// chip texts the user removed (sent back as plain text)
      semantic: '',
      mode: '',
      unavailable: false,
      error: '',
      indexing: false,    // true while _smartIndexMissing() is starting/awaiting upgrades
                          // (their progress is shown in the analysis-queue panel)
    };

    function _smartKey(rp, fn) { return String(rp || '') + '\u0000' + String(fn || ''); }

    function _smartRoots() {
      const out = new Set();
      for (const r of rows) {
        const rp = r.__rootPath || rootPath || '';
        if (rp) out.add(rp);
      }
      return Array.from(out);
    }

    function _smartQueryNow() { return (el('#search')?.value || '').trim(); }

    /** True when the current query is a smart (non-filter) query. */
    function smartSearchOwnsQuery() {
      const q = _smartQueryNow();
      return !!q && _smart.route.kind === 'semantic' && _smart.route.query === q;
    }

    /** True when smart search owns the #search query and has a result set. */
    function smartSearchIsActive() {
      return smartSearchOwnsQuery() && !!_smart.scores;
    }

    /** Lower-cased tag values the species/family filter should also match for this query
     *  (plural / typo / scientific-name forms of a pure filter query), or []. */
    function smartSearchFilterLabels(q) {
      const r = _smart.route;
      if (r.kind !== 'filter' || r.query !== String(q || '').trim()) return [];
      return r.labels.map(l => String(l).toLowerCase());
    }

    /** Remember which species / family tags the loaded folders hold (helps classify "robin"). */
    function smartSearchRememberTags(list) {
      const sp = new Set(), fa = new Set();
      for (const s of list) {
        for (const x of s.species || []) sp.add(x);
        for (const x of s.families || []) fa.add(x);
      }
      _smart.tags = { species: Array.from(sp), families: Array.from(fa) };
      _smart.tagIndex = null;
    }

    /** Lower-cased tag name -> tag, over the loaded folders' species and families. */
    function _smartTagIndex() {
      if (!_smart.tagIndex) {
        const m = new Map();
        for (const t of [..._smart.tags.species, ..._smart.tags.families]) {
          const k = String(t || '').trim().toLowerCase().replace(/\s+/g, ' ');
          if (k && k !== 'unknown' && !m.has(k)) m.set(k, t);
        }
        _smart.tagIndex = m;
      }
      return _smart.tagIndex;
    }

    /** Route a query from the loaded tags alone, without a bridge call:
     *  ``exact`` when it IS a tag name ("Purple Gallinule"), ``prefix`` when it is
     *  the start of one ("purple", "purple gal"), else null (ask the classifier). */
    function _smartLocalRoute(q) {
      const k = String(q || '').trim().toLowerCase().replace(/\s+/g, ' ');
      if (!k) return null;
      const idx = _smartTagIndex();
      if (idx.has(k)) return { kind: 'exact', labels: [idx.get(k)] };
      for (const name of idx.keys()) {
        if (name.startsWith(k)) return { kind: 'prefix', labels: [] };
      }
      return null;
    }

    /** Score of one image in the current smart search, or undefined (used to highlight matches). */
    function smartSearchImageScore(row) {
      if (!smartSearchIsActive() || !row) return undefined;
      return _smart.scores.get(_smartKey(row.__rootPath || rootPath || '', row.filename));
    }

    /** Called by aggregateScenes(): matching scenes, best first, with smartScore/smartRank. */
    function smartSearchApply(list) {
      const out = [];
      for (const s of list) {
        let best = -Infinity;
        let bestRow = null;
        let bestKey = '';
        let n = 0;
        for (const r of s.images || []) {
          const k = _smartKey(r.__rootPath || rootPath || '', r.filename);
          const v = _smart.scores.get(k);
          if (v === undefined) continue;
          n += 1;
          if (v > best) { best = v; bestRow = r; bestKey = k; }
        }
        if (best > -Infinity) {
          s.smartScore = best;
          s.smartMatchCount = n;
          s.smartPercent = _smart.percents.has(bestKey) ? _smart.percents.get(bestKey) : null;
          // Show the best-matching photo on the card, not the scene's usual pick.
          if (bestRow) s.representative = bestRow;
          out.push(s);
        }
      }
      out.sort((a, b) => b.smartScore - a.smartScore);
      const top = out.slice(0, SMART_SEARCH_LIMIT);
      top.forEach((s, i) => { s.smartRank = i + 1; });
      _smart.matchCount = top.length;
      return top;
    }

    function _smartFolderName(rp) {
      return (typeof folderBaseName === 'function' ? folderBaseName(rp) : '') || rp;
    }

    /** Where each detected chip sits in the box's text: [{s, e, chip}] (character offsets).
     *  Chip ``text`` is the query words it consumed, as typed (the parser splits the
     *  whitespace-collapsed query), so it is found by matching whole words in order. */
    function _smartChipSpans(value) {
      const toks = [];
      const re = /\S+/g;
      let m;
      while ((m = re.exec(value))) toks.push({ s: m.index, w: m[0] });
      const used = new Array(toks.length).fill(false);
      const spans = [];
      for (const c of _smart.chips) {
        const words = String(c.text || '').split(/\s+/).filter(Boolean);
        if (!words.length) continue;
        for (let i = 0; i + words.length <= toks.length; i++) {
          let ok = true;
          for (let j = 0; j < words.length && ok; j++) {
            const t = toks[i + j].w.toLowerCase();
            const w = words[j].toLowerCase();
            // The parser drops a trailing full stop from the query.
            ok = !used[i + j] && (t === w || (i + j === toks.length - 1 && t === w + '.'));
          }
          if (!ok) continue;
          for (let j = 0; j < words.length; j++) used[i + j] = true;
          const last = toks[i + words.length - 1];
          spans.push({ s: toks[i].s, e: last.s + words[words.length - 1].length, chip: c });
          break;
        }
      }
      return spans.sort((x, y) => x.s - y.s);
    }

    /** "Species filter" / "Family filter" / … and the tag names a chip filters on. */
    function _smartChipDescribe(c) {
      const labels = (c.labels && c.labels.length) ? c.labels : [c.label];
      if (c.kind === 'species') return { head: T('Species filter'), name: c.label };
      if (c.kind === 'family') return { head: T('Family filter'), name: c.label };
      if (c.kind === 'group') return { head: T('Species group filter'), name: labels.join(', ') };
      const kindLabel = SMART_CHIP_KIND_LABEL[c.kind] || c.kind || 'tag';
      return { head: T('{kind} filter', { kind: kindLabel.charAt(0).toUpperCase() + kindLabel.slice(1) }), name: c.label || c.text };
    }

    function _smartShowChipTip(pill, c) {
      const tip = el('#smartChipTip');
      const box = el('#smartSearchBox');
      if (!tip || !box) return;
      tip.textContent = '';
      const d = _smartChipDescribe(c);
      const line = (text, cls) => {
        const div = document.createElement('div');
        if (cls) div.className = cls;
        div.textContent = text;
        tip.appendChild(div);
        return div;
      };
      const head = line('', 'smart-chip-tip-head');
      const k = document.createElement('span');
      k.className = `smart-chip-tip-kind smart-chip-tip-kind--${c.kind}`;
      k.textContent = `${d.head}: `;
      head.appendChild(k);
      head.appendChild(document.createTextNode(d.name));
      if (c.scientific) line(c.scientific, 'smart-chip-tip-sci');
      if (c.fuzzy) line(T('Matched “{text}” despite a typo.', { text: c.text }));
      line(c.hits ? T.n(c.hits, '{n} photo in the open folders.', '{n} photos in the open folders.') : T('No photos with this tag in the open folders.'),
        c.hits ? 'smart-search-muted' : 'smart-chip-none');
      line(T('Click × to search “{text}” as plain text instead.', { text: c.text }), 'smart-search-muted');
      tip.classList.remove('hidden');
      const br = box.getBoundingClientRect();
      const pr = pill.getBoundingClientRect();
      const left = Math.max(0, Math.min(pr.left - br.left - 4, br.width - tip.offsetWidth));
      tip.style.left = `${left}px`;
    }

    function _smartHideChipTip() { el('#smartChipTip')?.classList.add('hidden'); }

    /** Keep the token overlay lined up with the input's text (padding, font, scroll). */
    function _smartSyncTokens() {
      const input = el('#search');
      const layer = el('#smartSearchTokens');
      const inner = layer?.firstElementChild;
      if (!input) return;
      // The input narrows when the status appears; Chromium does not re-scroll to the
      // caret then, so keep a caret at the end of the text in view.
      const n = input.value.length;
      if (document.activeElement === input && input.selectionStart === n && input.selectionEnd === n
        && input.scrollWidth > input.clientWidth) {
        input.scrollLeft = input.scrollWidth;
      }
      if (!layer || !inner || layer.classList.contains('hidden')) return;
      const cs = getComputedStyle(input);
      layer.style.paddingLeft = `${parseFloat(cs.paddingLeft || '0') + parseFloat(cs.borderLeftWidth || '0')}px`;
      layer.style.font = cs.font;
      layer.style.letterSpacing = cs.letterSpacing;
      inner.style.transform = `translateX(${-input.scrollLeft}px)`;
    }

    /** Detected species / family phrases become pills in the search box itself: an overlay
     *  repeats the input's text with each chip's words wrapped in a pill, while the real
     *  <input> (text made transparent, caret kept) still takes all typing. Shown only while
     *  the box holds exactly the query the chips belong to; any edit falls back to plain text. */
    function _smartRenderChips() {
      const input = el('#search');
      const layer = el('#smartSearchTokens');
      const inner = layer?.firstElementChild;
      if (!input || !layer || !inner) return;
      inner.textContent = '';
      _smartHideChipTip();
      const value = input.value || '';
      const spans = (smartSearchOwnsQuery() && _smart.chips.length && _smart.query === value.trim())
        ? _smartChipSpans(value) : [];
      const show = spans.length > 0;
      layer.classList.toggle('hidden', !show);
      input.classList.toggle('smart-bar-has-tokens', show);
      if (!show) return;
      let pos = 0;
      for (const sp of spans) {
        if (sp.s > pos) inner.appendChild(document.createTextNode(value.slice(pos, sp.s)));
        const c = sp.chip;
        const d = _smartChipDescribe(c);
        const pill = document.createElement('span');
        pill.className = `smart-pill smart-pill--${c.kind}${c.hits ? '' : ' smart-pill--empty'}`;
        pill.textContent = value.slice(sp.s, sp.e);
        pill.setAttribute('aria-label', `${d.head}: ${d.name}`);
        pill.addEventListener('mouseenter', () => _smartShowChipTip(pill, c));
        pill.addEventListener('mouseleave', _smartHideChipTip);
        // Clicking the pill text puts the caret after it, as a click on the text would.
        pill.addEventListener('mousedown', (ev) => {
          if (ev.target.closest('.smart-pill-x')) return;
          ev.preventDefault();
          input.focus();
          try { input.setSelectionRange(sp.e, sp.e); } catch (_) { }
          _smartSyncTokens();
        });
        const x = document.createElement('button');
        x.type = 'button';
        x.className = 'smart-pill-x';
        x.setAttribute('aria-label', T('Remove {filter} {name}', { filter: d.head.toLowerCase(), name: d.name }));
        x.textContent = '×';
        x.addEventListener('mousedown', (ev) => ev.preventDefault()); // keep the input's focus
        x.addEventListener('click', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          _smartHideChipTip();
          _smart.disabled.add(c.text);
          _smartRun();
        });
        pill.appendChild(x);
        inner.appendChild(pill);
        pos = sp.e;
      }
      if (pos < value.length) inner.appendChild(document.createTextNode(value.slice(pos)));
      _smartSyncTokens();
    }

    /** Display names of the active filter chips, OR-joined ("Roseate Spoonbill or Snowy Egret"). */
    function _smartChipNames() {
      const names = [];
      for (const c of _smart.chips) {
        const n = c.kind === 'group' ? (c.text || c.label) : (c.label || c.text);
        if (n && !names.includes(n)) names.push(n);
      }
      if (names.length <= 1) return names[0] || '';
      return names.slice(0, -1).join(', ') + ' or ' + names[names.length - 1];
    }

    /** True while any in-place upgrade runs (reported by the queue panel's poll). */
    function _smartUpgradeRunning() {
      if (_smart.indexing) return true;
      try { return (window.queueUpgradeRunningPaths?.().size || 0) > 0; } catch (_) { return false; }
    }

    /** Show the "Try:" examples only when the box is empty, and only the ones that fit
     *  on the bar's single line (the rest wrap onto a clipped second line). */
    function _smartSyncExamples() {
      const box = el('#smartSearchExamples');
      const input = el('#search');
      if (!box || !input) return;
      box.classList.toggle('hidden', !!input.value.trim());
      if (box.classList.contains('hidden')) return;
      const kids = Array.from(box.children);
      const top = kids[0]?.offsetTop ?? 0;
      box.classList.toggle('smart-search-examples--none', !kids.slice(1).some(k => k.offsetTop === top));
    }

    function _smartUpdateUi() {
      const bar = el('#smartSearchBar');
      const hint = el('#smartSearchHint');
      const spin = el('#smartSearchSpinner');
      const idxBtn = el('#smartSearchIndexBtn');
      const clearBtn = el('#smartSearchClear');
      const input = el('#search');
      if (!bar || !hint) return;
      _smartRenderChips();
      const q = (input?.value || '').trim();
      clearBtn?.classList.toggle('hidden', !q);
      _smartSyncExamples();
      const on = smartSearchOwnsQuery();
      // Upgrade progress lives in the analysis-queue panel, not here.
      bar.classList.toggle('hidden', !on);
      if (!on) return;
      spin?.classList.toggle('hidden', !_smart.pending);
      const upgradable = _smart.needsIndex.filter(n => n.upgrade !== 'reanalyze');
      const upgrading = _smartUpgradeRunning();
      idxBtn?.classList.toggle('hidden', upgrading || _smart.unavailable || upgradable.length === 0);
      if (idxBtn) {
        idxBtn.textContent = upgradable.length > 1 ? T('Upgrade {count} folders', { count: upgradable.length }) : T('Upgrade folder');
        idxBtn.title = T('Upgrade to analysis version {version} using the crops Kestrel already saved: sharpness rescored with the new quality model, plus species IDs and the smart-search index. No re-analysis, never changes your ratings, culls or tags. Runs on this computer only.', { version: `${CURRENT_PIPELINE_MAJOR}.0` });
      }

      // The status sits right-aligned inside the search box, so each message is short;
      // the full explanation is the tooltip (``long``).
      hint.textContent = '';
      const tips = [];
      const add = (text, cls, long) => {
        const span = document.createElement('span');
        if (cls) span.className = cls;
        span.textContent = text;
        hint.appendChild(span);
        tips.push(long || text.replace(/^ · /, ''));
        return span;
      };
      const done = () => { bar.title = tips.join('\n'); };
      if (_smart.unavailable) { add(T('Smart search unavailable'), '', T('Smart search is not available in this build (model files missing).')); return done(); }
      if (_smart.error) { add(T('Search failed'), '', T('Smart search failed: {error}', { error: _smart.error })); return done(); }
      const totalIndexed = _smart.needsIndex.reduce((a, n) => a + (n.indexed || 0), 0);
      const nothingIndexed = q && _smart.scores && _smart.scores.size === 0 && _smart.needsIndex.length > 0 && totalIndexed === 0;
      if (nothingIndexed && !_smart.chips.length) {
        add(T('Not indexed for smart search'), 'smart-search-warn', T('Describing a scene needs smart search, and these folders aren’t indexed for it yet (they were analysed with an older analysis version). Upgrading reads the crops Kestrel already saved — no re-analysis. Species and family names still filter normally.'));
        return done();
      }
      if (_smart.pending && !_smart.scores) { add(T('Searching…')); return done(); }
      if (q) {
        const scenes = T.n(_smart.matchCount, '{n} scene', '{n} scenes');
        const filters = _smartChipNames();
        if (_smart.mode === 'filter' && filters) add(T('{scenes}, by quality', { scenes: scenes }), '', T('{scenes} of {filters}, sorted by quality', { scenes: scenes, filters: filters }));
        else if (_smart.semantic && filters) add(T('{scenes} for “{semantic}”', { scenes: scenes, semantic: _smart.semantic }), '', T('{scenes} for “{semantic}”, filtered to {filters}', { scenes: scenes, semantic: _smart.semantic, filters: filters }));
        else if (_smart.semantic) add(T('{scenes} for “{semantic}”', { scenes: scenes, semantic: _smart.semantic }));
        else add(scenes);
      }
      if (_smart.needsIndex.length) {
        const missing = _smart.needsIndex.reduce((a, n) => a + Math.max(0, (n.total || 0) - (n.indexed || 0)), 0);
        if (missing > 0) {
          const long = T.n(missing, '{n} photo needs the analysis version {version} upgrade before smart search can see it', '{n} photos need the analysis version {version} upgrade before smart search can see them', { version: `${CURRENT_PIPELINE_MAJOR}.0` })
            + (upgrading ? ' ' + T('(upgrading — see the analysis queue).') : '.');
          add(upgrading ? ' ' + T('· {missing} upgrading', { missing: missing }) : ' ' + T('· {missing} not indexed', { missing: missing }), 'smart-search-muted', long);
        }
      }
      if (_smart.reanalyze.length) {
        const r = _smart.reanalyze[0];
        const who = `${_smartFolderName(r.root)}${_smart.reanalyze.length > 1 ? ` (+${_smart.reanalyze.length - 1})` : ''}`;
        add(' ' + T('· needs analyzing again'), 'smart-search-muted', `${who}: ${r.reason || T('analyze this folder again to use smart search.')}`);
      }
      done();
    }

    async function _smartRefreshStatus() {
      const api = window.pywebview?.api;
      if (!api?.smart_search_status) return;
      const needs = [];
      const reanalyze = [];
      for (const rp of _smartRoots()) {
        let st;
        try { st = await api.smart_search_status(rp); } catch (_) { st = null; }
        if (!st?.success) continue;
        const up = st.upgrade?.status || '';
        if (up === 'reanalyze') { reanalyze.push({ root: rp, reason: st.upgrade?.reason || '' }); continue; }
        if (st.needs_index || up === 'upgradable') {
          needs.push({
            root: rp, upgrade: up,
            indexed: Math.min(st.indexed_images || 0, st.frame_indexed_images || 0),
            total: Math.max(st.indexable_images || 0, st.frame_indexable_images || 0),
          });
        }
      }
      _smart.needsIndex = needs;
      _smart.reanalyze = reanalyze;
    }

    /** Clear smart-search state and update the search bar UI without re-rendering scenes. */
    function smartSearchClearState() {
      ++_smart.seq;
      Object.assign(_smart, {
        route: { query: '', kind: 'empty', labels: [] }, query: '', scores: null,
        percents: new Map(), pending: false, error: '', chips: [], semantic: '', mode: '',
        needsIndex: [], reanalyze: [], unavailable: false,
      });
      _smart.disabled.clear();
      _smartUpdateUi();
    }
    window.smartSearchClearState = smartSearchClearState;

    /** Classify the current query, then show either the filtered timeline or smart-search results.
     *  Called (debounced) on every edit of the search box. */
    async function smartSearchOnInput() {
      const q = _smartQueryNow();
      const my = ++_smart.seq;
      if (!q) {
        Object.assign(_smart, { route: { query: '', kind: 'empty', labels: [] }, query: '', scores: null,
          percents: new Map(), pending: false, error: '', chips: [], semantic: '', mode: '',
          needsIndex: [], reanalyze: [], unavailable: false });
        _smart.disabled.clear();
        _smartUpdateUi();
        await renderScenes();
        return;
      }
      // Fast path: a species/family name from the loaded folders filters at once,
      // with no bridge round trip. While the query is still only the start of
      // such a name, show the same instant filter and hold the classifier (and
      // any smart search it would start over the whole library) until typing
      // settles, so "purple" never queues a search ahead of "purple gallinule".
      const local = _smartLocalRoute(q);
      if (local) {
        _smartShowFilter({ query: q, kind: 'filter', labels: local.labels });
        if (local.kind === 'exact') return;
        await new Promise(r => setTimeout(r, SMART_PREFIX_SETTLE_MS));
        if (my !== _smart.seq) return;
      }
      const api = window.pywebview?.api;
      let route = { query: q, kind: 'filter', labels: [] };
      if (api?.classify_search_query) {
        let res = null;
        try { res = await api.classify_search_query(q, _smart.tags.species, _smart.tags.families); } catch (_) { res = null; }
        if (my !== _smart.seq) return;
        // On any failure fall back to the classic filter: it never needs a model.
        if (res?.success && (res.kind === 'semantic' || res.kind === 'filter')) {
          route = { query: q, kind: res.kind, labels: res.labels || [] };
        }
      }
      if (route.kind !== 'semantic') {
        // Already showing this exact filter (prefix fast path): skip a second render.
        const cur = _smart.route;
        const same = cur.query === q && cur.kind === 'filter'
          && cur.labels.length === route.labels.length && cur.labels.every((l, i) => l === route.labels[i]);
        if (!same) _smartShowFilter(route);
        return;
      }
      _smart.route = route;
      await _smartRun();
    }
    window.smartSearchOnInput = smartSearchOnInput;

    /** Show ``route`` as the classic species/family filter (no smart-search state). */
    function _smartShowFilter(route) {
      _smart.route = route;
      Object.assign(_smart, { scores: null, percents: new Map(), pending: false, error: '', chips: [],
        semantic: '', mode: '', needsIndex: [], unavailable: false });
      _smart.disabled.clear();
      _smartUpdateUi();
      renderScenes();
    }

    async function _smartRun() {
      const input = el('#search');
      const q = (input?.value || '').trim();
      const my = ++_smart.seq;
      if (!q || !smartSearchOwnsQuery()) return;
      // Forget un-chipped words that are no longer in the query.
      for (const t of Array.from(_smart.disabled)) {
        if (!q.toLowerCase().includes(String(t).toLowerCase())) _smart.disabled.delete(t);
      }
      const api = window.pywebview?.api;
      if (!api?.smart_search) return;
      _smart.pending = true;
      _smartUpdateUi();
      const scores = new Map();
      const percents = new Map();
      const needs = [];
      const chipsByKey = new Map();
      let unavailable = false;
      let err = '';
      let semantic = '';
      let mode = '';
      const options = { disabled_terms: Array.from(_smart.disabled) };
      for (const rp of _smartRoots()) {
        let res;
        try { res = await api.smart_search(rp, q, SMART_SEARCH_LIMIT, options); } catch (e) { err = String(e?.message || e); continue; }
        if (my !== _smart.seq) return;
        if (!res?.success) {
          if (res?.error === 'smart_search_unavailable') unavailable = true;
          else err = String(res?.error || 'unknown error');
          continue;
        }
        semantic = semantic || res.semantic_query || '';
        mode = mode || res.mode || '';
        for (const c of res.chips || []) {
          const k = `${c.kind}\u0000${c.text}`;
          const prev = chipsByKey.get(k);
          if (prev) prev.hits = (prev.hits || 0) + (c.hits || 0);
          else chipsByKey.set(k, { ...c });
        }
        if (res.needs_index) {
          needs.push({
            root: rp, upgrade: 'upgradable',
            indexed: Math.min(res.indexed_images || 0, res.frame_indexed_images || 0),
            total: Math.max(res.indexable_images || 0, res.frame_indexable_images || 0),
          });
        }
        for (const im of res.images || []) {
          const k = _smartKey(rp, im.filename);
          scores.set(k, Number(im.score));
          if (im.percent != null) percents.set(k, Number(im.percent));
        }
      }
      if (my !== _smart.seq) return;
      Object.assign(_smart, {
        pending: false, query: q, scores, percents, needsIndex: needs, unavailable, semantic, mode,
        chips: Array.from(chipsByKey.values()),
        error: scores.size || chipsByKey.size ? '' : err,
      });
      await renderScenes();
      _smartUpdateUi();
    }

    /** Why an upgrade request was refused, as toast text. */
    function _smartUpgradeRefusal(res) {
      if (res?.error === 'analysis_running') return T('this folder is being analyzed; upgrade it once analysis finishes.');
      if (res?.error === 'reanalyze_required') return res.reason || T('analyze this folder again to use smart search.');
      return String(res?.error || 'unknown error');
    }

    /** Queue in-place upgrades for `roots`. The worker runs them one at a
     *  time in this order; progress, Cancel, the folder-tree hourglass and the
     *  end-of-job toast + reload are the analysis-queue panel's job (queue.js
     *  renders get_queue_status().upgrades and calls
     *  smartSearchOnUpgradeFinished). ``skippedReanalysis`` counts folders left
     *  out because they need a full re-analysis. Returns how many were queued. */
    async function smartSearchQueueUpgrades(roots, { quietSkips = false, skippedReanalysis = 0 } = {}) {
      const api = window.pywebview?.api;
      const list = [...new Set((roots || []).filter(Boolean))];
      if (!api || !list.length) return 0;
      let results = null;
      if (api.upgrade_folders) {
        try { results = (await api.upgrade_folders(list))?.results || null; } catch (_) { results = null; }
      }
      if (!results) {
        const start_fn = api.upgrade_folder || api.smart_search_index_folder;
        if (!start_fn) return 0;
        results = [];
        for (const rp of list) {
          let r;
          try { r = await start_fn.call(api, rp); } catch (e) { r = { success: false, error: String(e) }; }
          results.push({ path: rp, ...r });
        }
      }
      let queued = 0;
      for (const r of results) {
        if (r?.success && r.job_id) {
          queued += 1;
          if (typeof window.queueTrackUpgradeJob === 'function') window.queueTrackUpgradeJob(r.job_id);
        } else if (!(quietSkips && (r?.error === 'current' || r?.error === 'not_analyzed'))) {
          const why = r?.error === 'current' ? T('already on analysis version {version}.', { version: `${CURRENT_PIPELINE_MAJOR}.0` }) : _smartUpgradeRefusal(r);
          showToast(T('Couldn’t upgrade {smartFolderName}: {why}', { smartFolderName: _smartFolderName(r?.path || ''), why: why }), 6000);
        }
      }
      if (queued > 0) {
        showToast(T.n(queued, 'Added {n} folder to the analysis queue', 'Added {n} folders to the analysis queue'));
      }
      const skipped = Number(skippedReanalysis) || 0;
      if (skipped > 0) {
        showToast(T.n(skipped, '{n} folder needs a full re-analysis instead.', '{n} folders need a full re-analysis instead.'), 6000);
      }
      return queued;
    }
    window.smartSearchQueueUpgrades = smartSearchQueueUpgrades;

    async function _smartIndexMissing() {
      if (_smart.indexing) return;
      const targets = _smart.needsIndex.filter(n => n.upgrade !== 'reanalyze').map(n => n.root);
      _smart.indexing = true;
      _smartUpdateUi();
      try {
        await smartSearchQueueUpgrades(targets);
      } finally {
        _smart.indexing = false;
        _smart.needsIndex = [];
        _smartUpdateUi();
      }
    }

    let _smartReloadChain = Promise.resolve();

    /** Called by queue.js once per upgrade job when it leaves 'running'. */
    function smartSearchOnUpgradeFinished(u) {
      try { window.invalidateFolderPipelineStatus?.(); } catch (_) { }
      const name = u?.name || _smartFolderName(u?.path || '');
      if (u.status === 'error') showToast(T('Upgrade of {name} failed: {error}', { name: name, error: u.error || T('unknown error') }), 6000);
      else if (u.status === 'stopped') showToast(T('Upgrade of {name} paused because analysis started. Try again when it finishes.', { name: name }), 6000);
      else if (u.status === 'cancelled') showToast(T('Upgrade of {name} stopped — run it again to resume.', { name: name }), 5000);
      else if (u.status === 'done') showToast(T('Upgraded {name} to analysis version {version}: sharpness, species and smart search are up to date.', { name: name, version: `${CURRENT_PIPELINE_MAJOR}.0` }), 5000);
      if (u.status !== 'done' && u.status !== 'cancelled') { _smartUpdateUi(); return; }
      // The upgrade rewrote species / quality columns: reload what is open so
      // the grid shows them (and so a later save cannot write the old values back).
      _smartReloadChain = _smartReloadChain.then(async () => {
        try {
          if (dirty && typeof saveCsv === 'function') await saveCsv();
          if (typeof reloadCurrentFolders === 'function') await reloadCurrentFolders();
        } catch (e) { console.warn('[smart-search] reload after upgrade failed', e); }
        if (!_smart.indexing) await _smartRun();
      });
    }
    window.smartSearchOnUpgradeFinished = smartSearchOnUpgradeFinished;
    window.smartSearchOnUpgradesChanged = () => {
      try { _smartUpdateUi(); } catch (_) { }
      try { window.syncFolderUpgradeButtons?.(); } catch (_) { }
    };

    /** Folder action (sidebar / menus): queue one folder's in-place upgrade.
     *  Safe while other upgrades run: it waits its turn in the queue panel. */
    async function smartSearchUpgradeFolder(rp) {
      if (!rp) return;
      await smartSearchQueueUpgrades([rp]);
    }
    window.smartSearchUpgradeFolder = smartSearchUpgradeFolder;

    (function _wireSmartSearch() {
      const input = el('#search');
      if (!input) return;
      el('#smartSearchClear')?.addEventListener('click', () => {
        input.value = '';
        smartSearchOnInput();
        input.focus();
      });
      el('#smartSearchIndexBtn')?.addEventListener('click', () => { _smartIndexMissing(); });

      // Example queries: "Try:" links inside the empty bar.
      const box = el('#smartSearchExamples');
      if (box) {
        const lead = document.createElement('span');
        lead.className = 'smart-search-muted';
        lead.textContent = T('Try:');
        box.appendChild(lead);
        for (const ex of SMART_SEARCH_EXAMPLES) {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'smart-example-link';
          b.textContent = ex;
          b.title = T('Search for “{ex}”', { ex: ex });
          b.addEventListener('mousedown', (e) => e.preventDefault()); // keep focus, avoid blur race
          b.addEventListener('click', () => {
            input.value = ex;
            input.focus();
            smartSearchOnInput();
          });
          box.appendChild(b);
        }
      }

      // Any edit drops stale pills at once (the search itself stays debounced).
      input.addEventListener('input', () => { _smartUpdateUi(); });
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape' && input.value) {
          ev.preventDefault();
          ev.stopPropagation();
          input.value = '';
          smartSearchOnInput();
          return;
        }
        requestAnimationFrame(_smartSyncTokens);
      });
      for (const t of ['scroll', 'keyup', 'mouseup', 'select', 'focus', 'blur']) {
        input.addEventListener(t, () => requestAnimationFrame(_smartSyncTokens));
      }
      const searchBox = el('#smartSearchBox');
      if (searchBox && typeof ResizeObserver === 'function') {
        const ro = new ResizeObserver(() => { _smartSyncExamples(); _smartSyncTokens(); });
        ro.observe(searchBox);
        if (box) ro.observe(box); // its width also changes when the status / clear button toggle
        const field = input.closest('.smart-bar-field');
        if (field) ro.observe(field);
      }
      _smartUpdateUi();
    })();
