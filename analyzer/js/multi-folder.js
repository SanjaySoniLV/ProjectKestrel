    // Helper function to load folder using native path (for pywebview API)
    // Loads a single folder. For multi-folder loading, see loadMultipleFolders().

    // Auto-load: fires after a short debounce whenever checkboxes change.
    // If nothing is checked, clears the view gracefully (and re-renders so
    // the welcome panel comes back via scene-grid's rows.length check).
    const debouncedAutoLoad = debounce(async () => {
      await _cleanupUncheckedFolderCaches();
      if (checkedFolderPaths.size > 0) {
        await loadMultipleFolders(Array.from(checkedFolderPaths));
      } else {
        ++_loadFoldersVersion; // cancel any in-progress load
        rows = []; header = []; scenes = [];
        sceneGrid.innerHTML = '';
        // Re-render so scene-grid.js can flip the welcome panel back on.
        try { if (typeof renderScenes === 'function') renderScenes(); } catch (_) { }
        try { hideRawWarnBanner(); } catch (_) { }
        setStatus(T('No folders selected — check folders in the tree to load scenes'));
      }
    }, 400);

    // Collect all kestrel paths from the tree (recursively) for check-all
    function collectKestrelPaths(node, out = []) {
      if (!node) return out;
      if (node.has_kestrel) out.push(node.path);
      (node.children || []).forEach(c => collectKestrelPaths(c, out));
      return out;
    }

    function checkAllTreeFolders() {
      console.log('[tree] checkAllTreeFolders click — roots:', folderTreeRootOrder.length, 'before checked:', checkedFolderPaths.size);
      // Walk every loaded root and collect every folder with .kestrel data.
      const all = _getAllRoots().flatMap(root => collectKestrelPaths(root));
      all.forEach(p => checkedFolderPaths.add(p));
      console.log('[tree] checkAllTreeFolders after — checked:', checkedFolderPaths.size);
      renderFolderTree();
      updateSelectToggleVisibility();
      debouncedAutoLoad();
    }

    function checkNoneTreeFolders() {
      console.log('[tree] checkNoneTreeFolders click — before checked:', checkedFolderPaths.size);
      checkedFolderPaths.clear();
      console.log('[tree] checkNoneTreeFolders after clear — checked:', checkedFolderPaths.size);
      renderFolderTree();
      updateSelectToggleVisibility();
      debouncedAutoLoad();
    }

    // Show "Select All" when nothing is checked; "Select None" otherwise.
    // Called from every checkbox change, addFolderRoot's auto-check, Clear, etc.
    function updateSelectToggleVisibility() {
      const all = document.getElementById('treeCheckAll');
      const none = document.getElementById('treeCheckNone');
      if (!all || !none) return;
      if (checkedFolderPaths.size > 0) {
        all.classList.add('hidden');
        none.classList.remove('hidden');
      } else {
        all.classList.remove('hidden');
        none.classList.add('hidden');
      }
    }

    // Progress bar helpers
    function showProgress(label, pct) {
      const row = document.getElementById('loadProgressRow');
      const lbl = document.getElementById('loadProgressLabel');
      const fill = document.getElementById('loadProgressFill');
      if (row) row.classList.remove('hidden');
      if (lbl) lbl.textContent = label;
      if (fill) fill.style.width = Math.round(Math.max(0, Math.min(100, pct))) + '%';
    }
    function hideProgress() {
      const row = document.getElementById('loadProgressRow');
      if (row) row.classList.add('hidden');
    }

    async function loadMultipleFolders(paths) {
      if (!paths || paths.length === 0) return;
      const myVer = ++_loadFoldersVersion;
      invalidateFolderPipelineStatus();
      invalidatePerchLinkCache();
      blobUrlCache.clear();
      _sceneActiveCropIndexByImage.clear();
      rows = [];
      header = [];
      let loadedCount = 0;
      let slot = 0;
      // The bridge's resolved realpath per folder — what rows and folder headers
      // are keyed by. The drift scan is given these rather than the raw input
      // paths so both sides agree on the key without relying on a fallback.
      const loadedRoots = [];
      const total = paths.length;
      showProgress(T('Loading 0 / {total} folders…', { total: total }), 0);
      for (let i = 0; i < paths.length; i++) {
        if (myVer !== _loadFoldersVersion) { hideProgress(); return; }
        const p = paths[i];
        const folderName = p.replace(/.*[/\\]/, '');
        showProgress(T('Loading {value} / {total}: {folderName}', { value: i + 1, total: total, folderName: folderName }), (i / total) * 90);
        try {
          const result = await window.pywebview.api.read_kestrel_csv(p);
          if (myVer !== _loadFoldersVersion) { hideProgress(); return; }
          if (!result.success) continue;
          const parsed = parseCsvText(result.data);
          const newRows = parsed.data || [];
          const newFields = parsed.meta.fields || [];
          for (const f of newFields) if (!header.includes(f)) header.push(f);
          const root = result.root || p;
          loadedRoots.push(root);
          const currentSlot = slot++;
          for (const r of newRows) { r.__rootPath = root; r.__folderSlot = currentSlot; }
          rows = rows.concat(newRows);
          // Load scenedata for this folder
          if (hasPywebviewApi && window.pywebview?.api?.read_kestrel_scenedata) {
            try {
              const sdRes = await window.pywebview.api.read_kestrel_scenedata(root);
              if (sdRes?.success) _scenedata[root] = sdRes.data;
            } catch (_) {}
          }
          await loadFolderSettingsFor(root);
          await window.KestrelFolderNotes?.loadFor(root);
          // Apply normalization (in-memory: sets r.__normalized_rating)
          if (hasPywebviewApi && window.pywebview?.api?.apply_normalization) {
            try {
              const normRes = await window.pywebview.api.apply_normalization(root);
              if (normRes?.success && normRes?.normalized_ratings) {
                const mapping = normRes.normalized_ratings;
                for (const r of newRows) {
                  if (r.filename in mapping) r.__normalized_rating = mapping[r.filename];
                }
              }
            } catch (_) {}
          }
          loadedCount++;
        } catch (e) {
          console.warn('[multi] Failed to load', p, e);
        }
      }
      if (myVer !== _loadFoldersVersion) { hideProgress(); return; }
      if (loadedCount === 0) { hideProgress(); setStatus(T('No folders could be loaded')); return; }
      showProgress(T.n(loadedCount, 'Building scenes from {n} folder…', 'Building scenes from {n} folders…'), 95);
      // For single-folder image-loading compat: set rootPath to first loaded root.
      // Per-row __rootPath handles multi-folder image loading in getBlobUrlForPath.
      const firstRow = rows.find(r => r.__rootPath);
      if (firstRow) rootPath = firstRow.__rootPath;
      ensureSceneNameColumn();
      ensureRatingColumns();
      _clearDirtyRoots();
      _setDirtyUi(false);
      takeSnapshot();
      const mergeBtn = document.getElementById('openMerge');
      if (mergeBtn) mergeBtn.disabled = true;
      treeActivePath = paths.length === 1 ? paths[0] : null;
      renderFolderTree();
      await renderScenes();
      try { refreshRawWarnBanner(); } catch (_) { }
      // Drift check runs AFTER the view is up: the CSV has already rendered, so
      // a slow directory read never delays browsing. Deliberately not awaited.
      try { refreshRepairState(loadedRoots); } catch (_) { }
      showProgress(T('Done'), 100);
      await sleep(400);
      hideProgress();
      const label = loadedCount === 1 ? paths[0].replace(/.*[/\\]/, '') : T('{loadedCount} folders', { loadedCount: loadedCount });
      setStatus(T('Loaded {label} — {count} images', { label: label, count: rows.length }));
    }

    async function loadFolderFromPath(folderPath) {
      if (!folderPath) return;

      try {
        invalidateFolderPipelineStatus();
        invalidatePerchLinkCache();
        // Use pywebview API to read the CSV file
        const result = await window.pywebview.api.read_kestrel_csv(folderPath);

        if (!result.success) {
          throw new Error(result.error || T('Failed to read CSV'));
        }

        // Parse the CSV data
        const parsed = parseCsvText(result.data);
        header = parsed.meta.fields || [];
        const loadedRoot = result.root || folderPath;
        rows = (parsed.data || []).map(r => ({ ...r, __rootPath: loadedRoot, __folderSlot: 0 }));
        _sceneActiveCropIndexByImage.clear();
        
        // Load scenedata for this folder
        if (hasPywebviewApi && window.pywebview?.api?.read_kestrel_scenedata) {
          try {
            const sdRes = await window.pywebview.api.read_kestrel_scenedata(loadedRoot);
            if (sdRes?.success) _scenedata[loadedRoot] = sdRes.data;
          } catch (_) {}
        }
        await loadFolderSettingsFor(loadedRoot);
        await window.KestrelFolderNotes?.loadFor(loadedRoot);
        
        // Apply normalization (in-memory: sets r.__normalized_rating)
        if (hasPywebviewApi && window.pywebview?.api?.apply_normalization) {
          try {
            const normRes = await window.pywebview.api.apply_normalization(loadedRoot);
            if (normRes?.success && normRes?.normalized_ratings) {
              const mapping = normRes.normalized_ratings;
              for (const r of rows) {
                if (r.filename in mapping) r.__normalized_rating = mapping[r.filename];
              }
            }
          } catch (_) {}
        }
        
        ensureSceneNameColumn();
        ensureRatingColumns();
        blobUrlCache.clear(); // new folder — clear stale cache entries

        // IMPORTANT: Set rootPath BEFORE renderScenes so image loading works
        rootPath = loadedRoot;
        _clearDirtyRoots();
        _setDirtyUi(false);
        takeSnapshot();

        // Now render with rootPath set
        await renderScenes();
        try { refreshRawWarnBanner(); } catch (_) { }
        try { refreshRepairState([loadedRoot]); } catch (_) { }

        // Also save in settings for file opening (use rootHint for consistency)
        const settings = loadSettings();
        settings.rootHint = rootPath;
        saveSettings(settings);

        setStatus(T('Loaded from: {path}', { path: result.path }));
        const mergeBtn = document.getElementById('openMerge');
        if (mergeBtn) mergeBtn.disabled = true; // Can't save in pywebview mode

        // Update active selection in tree if tree is open
        if (_hasAnyRoots()) {
          const loadedPath = result.root || folderPath;
          treeActivePath = loadedPath;
          checkedFolderPaths.clear();
          checkedFolderPaths.add(loadedPath);
          _checkedFolderPathSnapshot = _snapshotCheckedFolderPathMap();
          renderFolderTree();
        }
      } catch (e) {
        const errorMsg = (e.message || String(e)).replace(/^Error: /, '');
        // If the folder tree is already visible the user may have clicked a parent folder
        // intentionally (no .kestrel there). Show a soft status message instead of an alert.
        if (_hasAnyRoots()) {
          setStatus(T('No Kestrel database in this folder — select an analyzed folder (open folder icon) in the tree'));
        } else {
          await KestrelDialog.notice('loadDatabaseFailed', { error: errorMsg });
          setStatus(T('Failed to load database'));
        }
      }
    }

    // Shared "open this folder for browsing" entry point. Reuses the exact
    // folder-picker pattern (addFolderRoot → check → debouncedAutoLoad) so the
    // folder lands in the tree, gets checked, and its scenes render — invoked
    // from the cloud-compute job pill, account history, and local analysis
    // queue "Load" buttons. No-op if the desktop bridge / tree isn't available.
    async function loadFolderIntoBrowser(path) {
      if (!path || typeof addFolderRoot !== 'function') return;
      const norm = (path || '').replace(/\\/g, '/').replace(/\/+$/, '');
      try {
        const r = await addFolderRoot(path);
        // addFolderRoot auto-checks analyzed *descendants*; explicitly check
        // the picked root too so a folder whose .kestrel lives at the root
        // (the common case for an analyzed job folder) actually loads.
        if (typeof checkedFolderPaths !== 'undefined' && (r?.rootHasKestrel || r?.added || r?.alreadyLoaded)) {
          checkedFolderPaths.add(norm);
          if (typeof updateSelectToggleVisibility === 'function') updateSelectToggleVisibility();
          if (typeof renderFolderTree === 'function') renderFolderTree();
        }
        if (typeof debouncedAutoLoad === 'function') debouncedAutoLoad();
        if (typeof setStatus === 'function') setStatus(T('Loading {value}…', { value: norm.split('/').pop() || norm }));
      } catch (e) {
        console.warn('[load] loadFolderIntoBrowser failed:', path, e);
        if (typeof setStatus === 'function') setStatus(T('Could not load that folder'));
      }
    }
    // Expose for cross-module callers (cloud-compute.js, queue.js).
    window.loadFolderIntoBrowser = loadFolderIntoBrowser;

    /** Unload everything else, clear search, and load only ``targetPath``. */
    async function loadOnlyFolder(targetPath) {
      if (!targetPath) return;
      const searchInput = el('#search');
      if (searchInput) searchInput.value = '';
      if (typeof smartSearchClearState === 'function') smartSearchClearState();

      if (typeof _hasAnyRoots === 'function' && _hasAnyRoots()) {
        const norm = p => String(p || '').replace(/\\/g, '/').replace(/\/+$/, '');
        const want = norm(targetPath);
        let treePath = targetPath;
        if (typeof _getAllRoots === 'function' && typeof collectKestrelPaths === 'function') {
          const allPaths = _getAllRoots().flatMap(root => collectKestrelPaths(root));
          const match = allPaths.find(p => norm(p) === want);
          if (match) treePath = match;
        }
        checkedFolderPaths.clear();
        checkedFolderPaths.add(treePath);
        if (typeof _snapshotCheckedFolderPathMap === 'function') {
          _checkedFolderPathSnapshot = _snapshotCheckedFolderPathMap();
        }
        if (typeof renderFolderTree === 'function') renderFolderTree();
        if (typeof updateSelectToggleVisibility === 'function') updateSelectToggleVisibility();
        await loadMultipleFolders([treePath]);
      } else {
        await loadFolderFromPath(targetPath);
      }
    }
    window.loadOnlyFolder = loadOnlyFolder;

    // Event wiring
    el('#pickFolder').addEventListener('click', async () => {
      kdebug('[pickFolder] clicked');
      kdebug('[pickFolder] hasPywebviewApi:', hasPywebviewApi);
      kdebug('[pickFolder] window.pywebview:', window.pywebview);
      kdebug('[pickFolder] window.pywebview?.api:', window.pywebview?.api);

      // Wait for pywebview API if it's not ready yet
      if (!hasPywebviewApi) {
        kdebug('[pickFolder] Waiting for pywebview API...');
        const ready = await waitForPywebview();
        kdebug('[pickFolder] Pywebview API ready:', ready);
      }
      // Additive multi-root: clicking "Add Folders…" ADDS to the tree
      // and keeps existing checked folders. Each picked root
      // scans and auto-checks its analyzed descendants. Multi-select picker
      // (choose_directories) returns N paths; fall back to single-select if
      // the multi method isn't exposed by the bridge.
      try {
        if (!hasPywebviewApi) {
          setStatus(T('Folder picker unavailable: Desktop API missing.'));
          return;
        }
        setStatus(T('Opening folder picker…'));
        let pickedPaths = [];
        try {
          if (window.pywebview?.api?.choose_directories) {
            const res = await window.pywebview.api.choose_directories();
            if (Array.isArray(res)) pickedPaths = res.filter(Boolean);
            else if (typeof res === 'string' && res) pickedPaths = [res];
          } else if (window.pywebview?.api?.choose_directory) {
            const single = await window.pywebview.api.choose_directory();
            if (single) pickedPaths = [single];
          }
        } catch (e) {
          console.error('Folder picker failed:', e);
          await KestrelDialog.notice('folderPickerFailed', { error: e.message || e });
          setStatus(T('Folder picker failed'));
          return;
        }
        if (pickedPaths.length === 0) {
          setStatus(T('Folder selection cancelled'));
          return;
        }
        // Add each picked path as a root, sequentially (avoid hammering disk).
        let anyAdded = false;
        let anyAlready = false;
        for (const p of pickedPaths) {
          const r = await addFolderRoot(p);
          if (r.added) anyAdded = true;
          else if (r.alreadyLoaded) anyAlready = true;
          else if (r.reason) KestrelFolderAccess.explain(p, r.reason);
        }
        // Persist recents (most-recent-first, deduped, capped via sanitizer).
        // MUST push to backend via save_settings_data — saveSettings() alone
        // only writes localStorage, which gets clobbered by hydrateSettingsFromServer
        // on next startup. Backend is the source of truth.
        try {
          const s = loadSettings();
          const existing = Array.isArray(s.folder_recents) ? s.folder_recents : [];
          const normRoot = q => (q || '').replace(/\\/g, '/').replace(/\/+$/, '');
          const merged = [...pickedPaths.map(normRoot), ...existing.map(normRoot)];
          const seen = new Set();
          const deduped = [];
          for (const p of merged) {
            if (!p || seen.has(p)) continue;
            seen.add(p);
            deduped.push(p);
            if (deduped.length >= 8) break;
          }
          s.folder_recents = deduped;
          saveSettings(s);
          if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
            try { await window.pywebview.api.save_settings_data(s); } catch (_) { }
          }
          if (typeof renderFolderRecentsChips === 'function') renderFolderRecentsChips();
        } catch (e) { /* recents persistence is best-effort */ }
        // Trigger a single load after all roots are in (avoids per-root thrash).
        if (anyAdded) debouncedAutoLoad();
        if (!anyAdded && anyAlready) {
          setStatus(T('Folder already loaded'));
        } else {
          setStatus(T.n(pickedPaths.length, 'Loaded {n} folder', 'Loaded {n} folders'));
        }
      } catch (e) {
        console.error('Unexpected error in pickFolder:', e);
        setStatus(T('An unexpected error occurred'));
      }
    });

    el('#saveCsv').addEventListener('click', saveCsv);
    // The search box is unified: smartSearchOnInput() classifies the query (species/family
    // filter vs smart search) and renders; plain renderScenes() if smart-search.js is absent.
    el('#search').addEventListener('input', debounce(() => {
      if (typeof smartSearchOnInput === 'function') smartSearchOnInput(); else renderScenes();
    }, 250));
    el('#speciesConf').addEventListener('change', () => renderScenes());
    el('#sortBy').addEventListener('change', () => {
      const s = loadSettings();
      s.sortBy = el('#sortBy').value;
      saveSettings(s);
      renderScenes();
    });

