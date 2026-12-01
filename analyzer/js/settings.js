    const SETTINGS_KEY = 'kestrel-webviz-settings-v1';
    let _autoSaveEnabled = true;  // cached value to avoid repeated lookups
    let _autoSaveTimer = null;     // debounce timer for auto-saves
    
    function loadSettings() {
      try { return JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}; } catch { return {}; }
    }
    function saveSettings(obj) { localStorage.setItem(SETTINGS_KEY, JSON.stringify(obj || {})); }
    function getSetting(k, def) { const s = loadSettings(); return (k in s) ? s[k] : def; }

    // Experimental quality v4 candidates (kestrel_analyzer/quality_candidates.py). Their scores
    // exist only in folders analyzed while the candidate models were installed; elsewhere the
    // backend falls back to the original model's score.
    const QUALITY_CANDIDATE_LABELS = {
      exp07_last: 'Experimental v4: exp07, epoch 7',
      exp07_best: 'Experimental v4: exp07, epoch 1',
      exp08_best: 'Experimental v4: exp08, 512 px',
      exp13_ep3: 'Experimental v5: exp13, epoch 3',
      exp13_best: 'Experimental v5: exp13, epoch 4',
      exp14_best: 'Experimental v5: exp14, 512 px',
    };
    function _qualityModelValue(v) {
      return (v === 'siglip' || v in QUALITY_CANDIDATE_LABELS) ? v : 'legacy';
    }
    function _addQualityCandidateOptions(sel) {
      for (const [id, label] of Object.entries(QUALITY_CANDIDATE_LABELS)) {
        if (sel.querySelector(`option[value="${id}"]`)) continue;
        const opt = document.createElement('option');
        opt.value = id;
        opt.textContent = label;
        sel.appendChild(opt);
      }
    }

    // ── Custom rating profile ─────────────────────────────────────────────────
    // The 'custom' profile's cutoffs live in the rating_thresholds_custom
    // setting instead of RATING_PROFILES. This editor is the only place they
    // can be edited; kestrel_analyzer/ratings.py normalizes whatever it is
    // handed, so the UI is free to be the convenient layer rather than the
    // authoritative one.
    const RATING_THRESHOLD_KEYS = ['five', 'four', 'three', 'two'];  // high → low
    const RATING_MIN_GAP = 0.01;   // must match ratings.MIN_THRESHOLD_GAP
    const RATING_BALANCED = { five: 0.85, four: 0.60, three: 0.40, two: 0.15 };
    let _customThresholds = { ...RATING_BALANCED };

    function _round2(v) { return Math.round(v * 100) / 100; }

    // Mirror of ratings.normalize_custom_thresholds: clamp to [0,1], then force
    // strictly descending so no star band collapses to nothing.
    function normalizeCustomThresholds(raw) {
      const src = (raw && typeof raw === 'object') ? raw : {};
      const out = {};
      for (const k of RATING_THRESHOLD_KEYS) {
        // Only numbers and numeric strings count as supplied. Number(null) and
        // Number('') are 0 and Number(true) is 1, which would silently become
        // real cutoffs here while Python's float() rejects them — the two
        // normalizers have to agree or the UI shows bands the backend won't use.
        const rawV = src[k];
        const usable =
          typeof rawV === 'number' ||
          (typeof rawV === 'string' && rawV.trim() !== '');
        const v = usable ? Number(rawV) : NaN;
        out[k] = Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : RATING_BALANCED[k];
      }
      let ceiling = 1;
      for (const k of RATING_THRESHOLD_KEYS) {
        out[k] = _round2(Math.min(out[k], ceiling));
        ceiling = _round2(out[k] - RATING_MIN_GAP);
      }
      let floor = 0;
      for (const k of [...RATING_THRESHOLD_KEYS].reverse()) {
        if (out[k] < floor) out[k] = _round2(floor);
        floor = _round2(out[k] + RATING_MIN_GAP);
      }
      return out;
    }

    function _isCustomProfileSelected() {
      return document.getElementById('ratingProfile')?.value === 'custom';
    }

    // Show the editor only for the Custom profile. Selecting a named profile
    // seeds the custom values from it, so switching to Custom starts from
    // whatever the user was already using rather than from balanced.
    function refreshRatingProfileEditor(seedFromProfile = null) {
      const editor = document.getElementById('ratingCustomEditor');
      if (!editor) return;
      renderRatingProfileSummary();
      const custom = _isCustomProfileSelected();
      editor.classList.toggle('hidden', !custom);
      if (!custom && seedFromProfile) {
        const t = _ratingProfileTable[seedFromProfile];
        if (t) _customThresholds = normalizeCustomThresholds(t);
      }
      if (custom) renderCustomThresholds();
    }

    // Built-in profiles, filled in from the bridge so the numbers are not
    // duplicated here. Falls back to balanced-only if the call fails.
    let _ratingProfileTable = { balanced: { ...RATING_BALANCED } };

    async function loadRatingProfileTable() {
      try {
        const res = await window.pywebview?.api?.get_rating_thresholds?.();
        if (res?.success && res.profiles && Object.keys(res.profiles).length) {
          _ratingProfileTable = res.profiles;
        }
      } catch (e) { console.warn('loadRatingProfileTable:', e); }
    }

    const RATING_PROFILE_HINTS = {
      very_strict: T('Only the sharpest photos reach 4 or 5 stars.'),
      strict: T('A higher bar than Balanced for 4 and 5 stars.'),
      balanced: T('Balanced suits most photographers.'),
      lenient: T('A lower bar than Balanced for 4 and 5 stars.'),
      very_lenient: T('The lowest bar for 4 and 5 stars.'),
      custom: T('Set the quality each star needs yourself.'),
    };

    // Hint and ★1–★5 strip for the selected rating style. Each band's width is
    // the share of the 0–1 quality range that earns that many stars.
    function renderRatingProfileSummary() {
      const sel = document.getElementById('ratingProfile');
      const hint = document.getElementById('ratingProfileHint');
      const strip = document.getElementById('ratingProfileBands');
      if (!sel) return;
      if (hint) hint.textContent = RATING_PROFILE_HINTS[sel.value] || '';
      if (!strip) return;
      strip.innerHTML = '';
      const t = sel.value === 'custom' ? null : _ratingProfileTable[sel.value];
      if (!t) return;
      const edges = [0, t.two, t.three, t.four, t.five, 1];
      for (let star = 1; star <= 5; star++) {
        const band = document.createElement('div');
        band.className = 'settings-band';
        band.dataset.star = String(star);
        band.style.flex = String(Math.max(0.001, edges[star] - edges[star - 1]));
        band.textContent = star === 1 ? '★1' : `★${star} ≥ ${Number(edges[star - 1]).toFixed(2)}`;
        band.title = T.n(star, '{n} star: quality {from} to {to}', '{n} stars: quality {from} to {to}', { from: Number(edges[star - 1]).toFixed(2), to: Number(edges[star]).toFixed(2) });
        strip.appendChild(band);
      }
    }

    function renderCustomThresholds() {
      const bands = document.getElementById('ratingCustomBands');
      const handles = document.getElementById('ratingCustomHandles');
      const readout = document.getElementById('ratingCustomReadout');
      if (!bands || !handles) return;
      const t = _customThresholds;

      // Bands run ★1 from 0 up to the two-star cutoff, then each cutoff to the
      // next, with ★5 running to 1.00.
      const edges = [0, t.two, t.three, t.four, t.five, 1];
      bands.innerHTML = '';
      for (let star = 1; star <= 5; star++) {
        const from = edges[star - 1];
        const to = edges[star];
        const width = Math.max(0, to - from);
        const band = document.createElement('div');
        band.className = 'rating-custom-band' + (width < 0.07 ? ' narrow' : '');
        band.dataset.star = String(star);
        band.style.left = (from * 100) + '%';
        band.style.width = (width * 100) + '%';
        band.textContent = '★' + star;
        bands.appendChild(band);
      }

      handles.innerHTML = '';
      for (const key of RATING_THRESHOLD_KEYS) {
        const star = { five: 5, four: 4, three: 3, two: 2 }[key];
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'rating-custom-handle';
        btn.dataset.thresholdKey = key;
        btn.style.left = (t[key] * 100) + '%';
        btn.setAttribute('role', 'slider');
        btn.setAttribute('aria-label', T('Minimum quality score for {star} stars', { star: star }));
        btn.setAttribute('aria-valuemin', '0');
        btn.setAttribute('aria-valuemax', '1');
        btn.setAttribute('aria-valuenow', t[key].toFixed(2));
        btn.title = T('★{star} starts at {value}', { star: star, value: t[key].toFixed(2) });
        const label = document.createElement('span');
        label.textContent = '★' + star;
        btn.appendChild(label);
        handles.appendChild(btn);
      }

      if (readout) {
        readout.textContent = RATING_THRESHOLD_KEYS
          .map(k => `★${{ five: 5, four: 4, three: 3, two: 2 }[k]} ≥ ${t[k].toFixed(2)}`)
          .join('   ·   ');
      }
    }

    // Move one cutoff, pushing its neighbours out of the way rather than
    // letting bands collapse. Returns the normalized set.
    function setCustomThreshold(key, value) {
      const next = { ..._customThresholds, [key]: Math.max(0, Math.min(1, Number(value) || 0)) };
      const idx = RATING_THRESHOLD_KEYS.indexOf(key);
      // Push higher stars up if this one crossed them.
      for (let i = idx - 1; i >= 0; i--) {
        const above = RATING_THRESHOLD_KEYS[i];
        const minAbove = _round2(next[RATING_THRESHOLD_KEYS[i + 1]] + RATING_MIN_GAP);
        if (next[above] < minAbove) next[above] = minAbove;
      }
      // Push lower stars down likewise.
      for (let i = idx + 1; i < RATING_THRESHOLD_KEYS.length; i++) {
        const below = RATING_THRESHOLD_KEYS[i];
        const maxBelow = _round2(next[RATING_THRESHOLD_KEYS[i - 1]] - RATING_MIN_GAP);
        if (next[below] > maxBelow) next[below] = maxBelow;
      }
      _customThresholds = normalizeCustomThresholds(next);
      renderCustomThresholds();
      return _customThresholds;
    }

    function wireCustomThresholdEditor() {
      const track = document.getElementById('ratingCustomTrack');
      const handles = document.getElementById('ratingCustomHandles');
      if (!track || !handles || handles.dataset.wired) return;
      handles.dataset.wired = '1';

      let dragKey = null;

      const positionFromEvent = (ev) => {
        const rect = track.getBoundingClientRect();
        if (!rect.width) return 0;
        return Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      };

      handles.addEventListener('pointerdown', (ev) => {
        const btn = ev.target.closest('.rating-custom-handle');
        if (!btn) return;
        dragKey = btn.dataset.thresholdKey;
        btn.classList.add('dragging');
        // Capture on the container: re-rendering replaces the button mid-drag,
        // so the original element would stop receiving moves.
        handles.setPointerCapture(ev.pointerId);
        ev.preventDefault();
      });

      handles.addEventListener('pointermove', (ev) => {
        if (!dragKey) return;
        setCustomThreshold(dragKey, _round2(positionFromEvent(ev)));
      });

      const endDrag = (ev) => {
        if (!dragKey) return;
        dragKey = null;
        handles.querySelectorAll('.dragging').forEach(e => e.classList.remove('dragging'));
        try { handles.releasePointerCapture(ev.pointerId); } catch (_) {}
        if (typeof attemptAutoSave === 'function') attemptAutoSave();
      };
      handles.addEventListener('pointerup', endDrag);
      handles.addEventListener('pointercancel', endDrag);

      handles.addEventListener('keydown', (ev) => {
        const btn = ev.target.closest('.rating-custom-handle');
        if (!btn) return;
        const step = ev.shiftKey ? 0.05 : 0.01;
        const key = btn.dataset.thresholdKey;
        let delta = 0;
        if (ev.key === 'ArrowLeft' || ev.key === 'ArrowDown') delta = -step;
        else if (ev.key === 'ArrowRight' || ev.key === 'ArrowUp') delta = step;
        else if (ev.key === 'Home') delta = -1;
        else if (ev.key === 'End') delta = 1;
        else return;
        ev.preventDefault();
        setCustomThreshold(key, _round2(_customThresholds[key] + delta));
        // Keep focus on the same star after the re-render.
        document.querySelector(`.rating-custom-handle[data-threshold-key="${key}"]`)?.focus();
      });

      document.getElementById('ratingCustomReset')?.addEventListener('click', () => {
        _customThresholds = normalizeCustomThresholds(
          _ratingProfileTable.balanced || RATING_BALANCED
        );
        renderCustomThresholds();
      });

      document.getElementById('ratingProfile')?.addEventListener('change', (ev) => {
        refreshRatingProfileEditor(ev.target.value);
      });
    }
    
    // Auto-save logic: debounced save when auto-save is enabled
    async function attemptAutoSave() {
      _setDirtyUi(true);
      
      if (!_autoSaveEnabled) {
        clearTimeout(_autoSaveTimer);
        _autoSaveTimer = null;
        return;  // Save/Revert workflow; user will click Save button
      }
      
      // Debounce to avoid saving on every keystroke/change (save after 2 seconds of inactivity)
      clearTimeout(_autoSaveTimer);
      _autoSaveTimer = setTimeout(async () => {
        _autoSaveTimer = null;
        if (!_autoSaveEnabled || !dirty) return;
        try {
          await saveCsv();
        } catch (e) {
          console.warn('Auto-save failed:', e);
        }
      }, 2000);
    }

    async function hydrateSettingsFromServer() {
      try {
        if (!window.pywebview?.api?.get_settings) return;
        const data = await window.pywebview.api.get_settings();
        const incoming = (data && data.settings && typeof data.settings === 'object') ? data.settings : null;
        if (!incoming) return;
        saveSettings(incoming);
        window.KestrelKeys?.reload();
        _applyScenePreviewSplit(_clampScenePreviewSplitRatio(incoming[SCENE_PREVIEW_SPLIT_KEY]));
        _autoSaveEnabled = incoming.auto_save_enabled !== false;
        if (!_autoSaveEnabled) {
          clearTimeout(_autoSaveTimer);
          _autoSaveTimer = null;
        }
        _updateSaveRevertVisibility();
      } catch (_) { }
    }

    const SETTINGS_SECTIONS = ['general', 'keyboard', 'species', 'ratings', 'previews', 'performance', 'privacy', 'stats', 'about'];

    // Head visibility / occlusion influence on the quality score
    // (kestrel_analyzer/quality_adjust.py): [select id, setting key].
    const QUALITY_INFLUENCE_FIELDS = [
      ['settingsHeadInfluence', 'quality_head_influence'],
      ['settingsOcclusionInfluence', 'quality_occlusion_influence'],
    ];
    function _qualityInfluence(v) {
      return ['none', 'slight', 'moderate', 'strong'].includes(v) ? v : 'slight';
    }

    /** Show one Settings section (the nav on the left picks it). */
    function showSettingsSection(section) {
      const dlg = document.getElementById('settingsDlg');
      if (!dlg) return;
      const id = SETTINGS_SECTIONS.includes(section) ? section : 'general';
      dlg.querySelectorAll('[data-settings-section]').forEach(b => {
        const on = b.dataset.settingsSection === id;
        b.classList.toggle('on', on);
        if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
      });
      dlg.querySelectorAll('[data-settings-pane]').forEach(p => {
        p.classList.toggle('hidden', p.dataset.settingsPane !== id);
      });
      const body = dlg.querySelector('.settings-body');
      if (body) body.scrollTop = 0;
      if (id === 'stats' && window.KestrelStats) void window.KestrelStats.open();
    }

    /** Open Settings, optionally at one section ('general', 'keyboard', 'species', 'ratings', 'previews', 'performance', 'privacy', 'stats', 'about'). */
    async function showSettings(section = 'general') {
      showSettingsSection(typeof section === 'string' ? section : 'general');
      // Refresh local cache from persisted settings before rendering values.
      try { await hydrateSettingsFromServer(); } catch (_) { }

      const dlg = document.getElementById('settingsDlg');
      if (window.egRefreshSettings) { try { window.egRefreshSettings(); } catch (_) { } }
      const editor = getSetting('editor', 'darktable');
      const editorSelect = document.getElementById('editorChoice');
      const customRow = document.getElementById('customEditorRow');
      const customPath = document.getElementById('customEditorPath');
      editorSelect.value = editor;
      // If saved editor isn't in the dropdown options, treat as custom
      if (editorSelect.value !== editor) {
        editorSelect.value = 'custom';
      }
      customPath.value = getSetting('customEditorPath', '');
      customRow.classList.toggle('hidden', editorSelect.value !== 'custom');
      editorSelect.onchange = () => {
        customRow.classList.toggle('hidden', editorSelect.value !== 'custom');
      };
      // Browse button
      document.getElementById('customEditorBrowse').onclick = async () => {
        if (window.pywebview?.api?.choose_application) {
          const path = await window.pywebview.api.choose_application();
          if (path) customPath.value = path;
        } else {
          showToast(T('Browse is only available in the desktop app'), 3000);
        }
      };
      document.getElementById('treeScanDepth').value = getSetting('treeScanDepth', 3);
      // Rating profile
      const profileSelect = document.getElementById('ratingProfile');
      if (profileSelect) profileSelect.value = getSetting('rating_profile', 'balanced');
      // Custom thresholds: seed from the saved set, falling back to the active
      // named profile so switching to Custom starts where the user already was.
      await loadRatingProfileTable();
      const savedCustom = getSetting('rating_thresholds_custom', null);
      _customThresholds = normalizeCustomThresholds(
        savedCustom || _ratingProfileTable[getSetting('rating_profile', 'balanced')] || RATING_BALANCED
      );
      wireCustomThresholdEditor();
      refreshRatingProfileEditor();
      window.KestrelKeyboardSettings?.open();
      window.KestrelAboutSettings?.open().catch(e => console.warn('[about] render failed:', e));
      // RAW preview cache
      const rawCacheCb = document.getElementById('rawPreviewCacheEnabled');
      if (rawCacheCb) rawCacheCb.checked = getSetting('raw_preview_cache_enabled', true);
      const optedIn = getSetting('analytics_opted_in', null);
      const consentShown = getSetting('analytics_consent_shown', false);
      const cb = document.getElementById('settingsAnalyticsOptIn');
      const lbl = document.getElementById('settingsAnalyticsLabel');
      cb.checked = optedIn === true;
      // The switch already shows on/off; only say so when nothing was chosen yet.
      lbl.textContent = consentShown ? '' : T('You have not chosen yet.');

      // Crash reports default ON (opt-out).
      const crashCb = document.getElementById('settingsCrashReports');
      if (crashCb) crashCb.checked = getSetting('crash_reports_enabled', true);
      
      // Display total impact (photos analyzed) from hydrated local settings.
      const totalPhotos = getSetting('kestrel_impact_total_files', 0);
      const impactEl = document.getElementById('settingsTotalImpact');
      if (impactEl) {
        impactEl.textContent = totalPhotos > 0 ? totalPhotos.toLocaleString() + ' photos' : '0 photos';
      }
      
      // Auto-Save setting
      const autoSaveCb = document.getElementById('settingsAutoSave');
      if (autoSaveCb) autoSaveCb.checked = getSetting('auto_save_enabled', true);
      const smartSearchCb = document.getElementById('settingsSmartSearch');
      if (smartSearchCb) smartSearchCb.checked = getSetting('smart_search_enabled', true) !== false;
      const rawPreviewCb = document.getElementById('settingsRawEmbeddedPreview');
      if (rawPreviewCb) rawPreviewCb.checked = getSetting('raw_use_embedded_preview', false) === true;
      const qualityModelSel = document.getElementById('settingsQualityModel');
      if (qualityModelSel) {
        _addQualityCandidateOptions(qualityModelSel);
        qualityModelSel.value = _qualityModelValue(getSetting('quality_model', 'legacy'));
      }
      for (const [id, key] of QUALITY_INFLUENCE_FIELDS) {
        const sel = document.getElementById(id);
        if (sel) sel.value = _qualityInfluence(getSetting(key, 'slight'));
      }
      const qfModeSel = document.getElementById('settingsQualityFeedbackMode');
      if (qfModeSel) {
        const qm = String(getSetting('quality_feedback_mode', 'ask') || 'ask');
        qfModeSel.value = ['ask', 'always', 'never'].includes(qm) ? qm : 'ask';
      }
      const towerSel = document.getElementById('settingsTowerDevice');
      if (towerSel) {
        const td = String(getSetting('tower_device', 'auto') || 'auto');
        towerSel.value = ['auto', 'cpu', 'gpu'].includes(td) ? td : 'auto';
      }

      // Preview exposure-compensation strength — one slider shared with the
      // scene viewer (see scene-zoom.js). Mirror the current value and drive the
      // same apply path live so both stay in sync.
      const expStrengthSlider = document.getElementById('settingsExpStrengthSlider');
      if (expStrengthSlider) {
        if (typeof syncSettingsExposureStrengthSlider === 'function') {
          syncSettingsExposureStrengthSlider();
        }
        if (!expStrengthSlider.dataset.wired) {
          expStrengthSlider.dataset.wired = '1';
          expStrengthSlider.addEventListener('input', () => {
            if (typeof applyExposurePreviewStrengthPct === 'function') {
              applyExposurePreviewStrengthPct(parseFloat(expStrengthSlider.value));
            }
          });
        }
      }

      if (window.KestrelLanguageSettings) await KestrelLanguageSettings.fill();

      // ── Species & Region section ─────────────────────────────────────────
      const showSciCb = document.getElementById('showScientificNames');
      if (showSciCb) showSciCb.checked = !!getSetting('show_scientific_names', false);

      const regionsPicker = document.getElementById('birdRegionsPicker');
      if (regionsPicker) {
        // Make sure catalog meta is loaded before we paint checkboxes -- the
        // load is cached so re-entering Settings is cheap.
        try { await loadSpeciesFamilyMap(); } catch (_) { /* non-fatal */ }
        const meta = _birdCatalogMeta || { regions: [], default_regions: ['NA'] };
        const selected = new Set(_getCurrentBirdRegions());
        if (!Array.isArray(meta.regions) || meta.regions.length === 0) {
          regionsPicker.innerHTML = '<span class="k-row-hint" data-i18n>Region list unavailable. Kestrel uses North America.</span>';
        } else {
          regionsPicker.innerHTML = meta.regions.map(r => {
            const checked = selected.has(r.code) ? 'checked' : '';
            return (
              `<label>` +
                `<input type="checkbox" class="bird-region-cb" data-region-code="${escapeHtml(r.code)}" ${checked} />` +
                `<span>${escapeHtml(r.label)}</span>` +
              `</label>`
            );
          }).join('');
        }
      }

      dlg.showModal();
    }
    async function applySettings() {
      const editorSelect = document.getElementById('editorChoice');
      const editor = editorSelect.value || 'darktable';
      const customEditorPath = document.getElementById('customEditorPath').value.trim();
      const treeScanDepth = Math.max(1, Math.min(6, parseInt(document.getElementById('treeScanDepth').value, 10) || 3));
      const analyticsOptIn = document.getElementById('settingsAnalyticsOptIn').checked;
      const crashReportsCb = document.getElementById('settingsCrashReports');
      const crashReportsEnabled = crashReportsCb ? crashReportsCb.checked : true;
      const profileEl = document.getElementById('ratingProfile');
      const ratingProfile = profileEl ? profileEl.value : 'balanced';
      const rawCacheCb2 = document.getElementById('rawPreviewCacheEnabled');
      const rawPreviewCacheEnabled = rawCacheCb2 ? rawCacheCb2.checked : true;
      const autoSaveCb = document.getElementById('settingsAutoSave');
      const autoSaveEnabled = autoSaveCb ? autoSaveCb.checked : true;
      const smartSearchCb2 = document.getElementById('settingsSmartSearch');
      const smartSearchEnabled = smartSearchCb2 ? smartSearchCb2.checked : true;
      const rawPreviewCb2 = document.getElementById('settingsRawEmbeddedPreview');
      const rawUseEmbeddedPreview = rawPreviewCb2 ? rawPreviewCb2.checked : getSetting('raw_use_embedded_preview', false) === true;
      const qualityModelEl = document.getElementById('settingsQualityModel');
      const qualityModel = _qualityModelValue(qualityModelEl && qualityModelEl.value);
      const qualityInfluence = {};
      for (const [id, key] of QUALITY_INFLUENCE_FIELDS) {
        const sel = document.getElementById(id);
        qualityInfluence[key] = _qualityInfluence(sel ? sel.value : getSetting(key, 'slight'));
      }
      const qfModeEl = document.getElementById('settingsQualityFeedbackMode');
      const qualityFeedbackMode = qfModeEl && ['ask', 'always', 'never'].includes(qfModeEl.value) ? qfModeEl.value : 'ask';
      const towerEl = document.getElementById('settingsTowerDevice');
      const towerDevice = towerEl && ['auto', 'cpu', 'gpu'].includes(towerEl.value) ? towerEl.value : 'auto';
      // Merge into existing settings so keys like machine_id / analytics_consent_shown are preserved
      const existing = loadSettings();
      const prevProfile = existing.rating_profile || 'balanced';
      // Editing custom thresholds changes every auto rating without changing
      // the profile name, so compare the cutoffs too.
      const prevCustom = JSON.stringify(normalizeCustomThresholds(existing.rating_thresholds_custom));
      const nextCustom = JSON.stringify(normalizeCustomThresholds(_customThresholds));

      // ── Species & Region: collect region picker state + show-sci toggle ──
      // An empty selection falls back to ``['NA']`` rather than producing an
      // unusable combobox where no species ever surface.
      const regionsPicker = document.getElementById('birdRegionsPicker');
      const regionInputs = regionsPicker
        ? regionsPicker.querySelectorAll('input.bird-region-cb')
        : [];
      const birdRegions = Array.from(regionInputs)
        .filter(cb => cb.checked)
        .map(cb => cb.dataset.regionCode)
        .filter(c => typeof c === 'string' && c.length > 0);
      const finalRegions = birdRegions.length > 0 ? birdRegions : ['NA'];
      const showSciCbEl = document.getElementById('showScientificNames');
      const showScientificNames = showSciCbEl ? !!showSciCbEl.checked : !!existing.show_scientific_names;
      const prevRegions = Array.isArray(existing.bird_regions) ? existing.bird_regions.slice().sort().join(',') : '';
      const nextRegions = finalRegions.slice().sort().join(',');
      const regionsChanged = prevRegions !== nextRegions;
      const showSciChanged = !!existing.show_scientific_names !== showScientificNames;

      const settings = {
        ...existing, editor, customEditorPath, treeScanDepth,
        analytics_opted_in: analyticsOptIn, analytics_consent_shown: true,
        crash_reports_enabled: crashReportsEnabled,
        rating_profile: ratingProfile,
        rating_thresholds_custom: normalizeCustomThresholds(_customThresholds),
        raw_preview_cache_enabled: rawPreviewCacheEnabled,
        auto_save_enabled: autoSaveEnabled,
        smart_search_enabled: smartSearchEnabled,
        raw_use_embedded_preview: rawUseEmbeddedPreview,
        quality_model: qualityModel,
        ...qualityInfluence,
        tower_device: towerDevice,
        enhanced_gpu_enabled: (() => { const el = document.getElementById('settingsEnhancedGpu'); return el && !el.disabled ? !!el.checked : !!existing.enhanced_gpu_enabled; })(),
        quality_feedback_mode: qualityFeedbackMode,
        bird_regions: finalRegions,
        show_scientific_names: showScientificNames,
        ...(window.KestrelLanguageSettings ? KestrelLanguageSettings.read(existing) : {}),
        keybindings: window.KestrelKeyboardSettings ? KestrelKeyboardSettings.apply() : existing.keybindings,
      };
      _autoSaveEnabled = autoSaveEnabled;
      if (!_autoSaveEnabled) {
        clearTimeout(_autoSaveTimer);
        _autoSaveTimer = null;
      }
      _updateSaveRevertVisibility();
      // Persist settings to localStorage immediately
      saveSettings(settings);
      if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
        try { await window.pywebview.api.save_settings_data(settings); } catch (_) { }
      }
      document.getElementById('settingsDlg').close();
      if (window.KestrelLanguageSettings) KestrelLanguageSettings.applyIfChanged(existing, settings);
      // If rating profile changed and folders are loaded, reapply immediately
      const thresholdsChanged =
        ratingProfile !== prevProfile ||
        (ratingProfile === 'custom' && nextCustom !== prevCustom);
      // Quality scorer switch: the backend rewrites each folder's effective
      // `quality` from the stored scores when its CSV is next read, so save
      // pending edits and reload what is open (no re-analysis).
      const qualityModelChanged = _qualityModelValue(existing.quality_model) !== qualityModel;
      // Head / occlusion influence: the same backend rewrite applies them.
      const influenceChanged = QUALITY_INFLUENCE_FIELDS.some(([, key]) =>
        _qualityInfluence(existing[key]) !== qualityInfluence[key]);
      if ((qualityModelChanged || influenceChanged) && rows.length > 0) {
        try {
          if (dirty && typeof saveCsv === 'function') await saveCsv();
          if (typeof reloadCurrentFolders === 'function') await reloadCurrentFolders();
          const qmLabel = QUALITY_CANDIDATE_LABELS[qualityModel] || (qualityModel === 'legacy' ? 'older sharpness model' : 'newer sharpness model');
          if (qualityModelChanged) showToast(T('Quality scorer: {value}', { value: qmLabel }), 3000);
          else showToast(T('Quality scores updated'), 3000);
        } catch (e) {
          console.warn('[quality_model] reload failed', e);
        }
      } else if (thresholdsChanged && rows.length > 0) {
        await reapplyNormalizationForLoadedFolders();
      }
      // Preview exposure-compensation strength is applied live by the shared
      // slider (applyExposurePreviewStrengthPct → refreshManagedExposurePreviews),
      // so no thumbnail re-render is needed here on save.
      // Show-scientific-names + region changes don't affect the model output,
      // just the way pills render and which species the combobox surfaces.
      // Repaint anything that's currently on screen so the change is visible
      // immediately rather than waiting for the next interaction.
      if ((showSciChanged || regionsChanged) && rows.length > 0) {
        await renderScenes();
        if (sceneDlg?.open && _currentScene) {
          renderTopbarTags(_currentScene);
        }
      }
    }

    /** Recompute normalized_rating for every currently-loaded folder and refresh the view. */
    async function reapplyNormalizationForLoadedFolders() {
      if (!hasPywebviewApi || !window.pywebview?.api?.apply_normalization) return;
      // Collect the unique root paths of all loaded rows
      const folderPaths = [...new Set(rows.map(r => r.__rootPath).filter(Boolean))];
      if (folderPaths.length === 0) return;
      for (const p of folderPaths) {
        try {
          const res = await window.pywebview.api.apply_normalization(p);
          if (res?.success && res?.normalized_ratings) {
            const mapping = res.normalized_ratings;
            for (const r of rows) {
              if (r.__rootPath === p && r.filename in mapping) {
                r.__normalized_rating = mapping[r.filename];
              }
            }
          }
        } catch (e) {
          console.warn('[normalization] Failed for', p, e);
        }
      }
      await renderScenes();
    }

    /** Show or hide the Save/Revert wrap based on whether auto-save is active. */
    function _updateSaveRevertVisibility() {
      const wrap = document.getElementById('saveRevertWrap');
      if (!wrap) return;
      if (_autoSaveEnabled) {
        wrap.classList.add('hidden');
      } else {
        wrap.classList.remove('hidden');
      }
    }

    /** Mark settings Save button dirty (yellow) or clean. */
    function _setSettingsDirty(dirty) {
      const btn = document.getElementById('settingsSave');
      if (!btn) return;
      if (dirty) btn.classList.add('dirty'); else btn.classList.remove('dirty');
    }

    // Track changes inside the settings dialog to highlight the Save button
    document.getElementById('settingsDlg').addEventListener('change', () => _setSettingsDirty(true));
    document.getElementById('settingsDlg').addEventListener('input', () => _setSettingsDirty(true));

    document.getElementById('openSettings').addEventListener('click', () => { void showSettings(); });
    document.querySelectorAll('#settingsDlg [data-settings-section]').forEach(b => {
      b.addEventListener('click', () => showSettingsSection(b.dataset.settingsSection));
    });
    document.getElementById('settingsSave').addEventListener('click', async () => {
      await applySettings();
      _setSettingsDirty(false);
    });
    document.getElementById('settingsCancel').addEventListener('click', () => {
      document.getElementById('settingsDlg').close();
      _setSettingsDirty(false);
    });

    // ── Sidebar resize ────────────────────────────────────────────────────────
    (function initSidebarResize() {
      const resizer = document.getElementById('sidebarResizer');
      const sidebar = document.querySelector('header');
      if (!resizer || !sidebar) return;

      let dragging = false;
      let startX = 0;
      let startW = 0;

      resizer.addEventListener('mousedown', (e) => {
        dragging = true;
        startX = e.clientX;
        startW = sidebar.getBoundingClientRect().width;
        resizer.classList.add('dragging');
        document.body.style.cursor = 'col-resize';
        document.body.style.userSelect = 'none';
        e.preventDefault();
      });

      document.addEventListener('mousemove', (e) => {
        if (!dragging) return;
        const delta = e.clientX - startX;
        const newW = Math.max(260, Math.min(600, startW + delta));
        sidebar.style.width = newW + 'px';
        sidebar.style.flex = '0 0 ' + newW + 'px';
      });

      document.addEventListener('mouseup', () => {
        if (!dragging) return;
        dragging = false;
        resizer.classList.remove('dragging');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
      });
    })();

    // ─── Telemetry helpers ────────────────────────────────────────────────────
    /** Merge a single key into persisted settings (localStorage + pywebview). */
    function mergeSetting(k, v) {
      const s = loadSettings();
      s[k] = v;
      saveSettings(s);
      if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
        try { window.pywebview.api.save_settings_data(s); } catch (_) { }
      }
    }

