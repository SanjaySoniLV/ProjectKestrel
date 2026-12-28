    // Folder Actions dropdown — module-scoped state so only one menu is open
    // at a time across multiple folder groups. The trigger element is tracked
    // so re-clicking the same trigger closes (toggle behavior).
    let _openFolderActionsMenu = null;
    let _openFolderActionsTrigger = null;

    function _closeFolderActionsMenu() {
      if (_openFolderActionsMenu && _openFolderActionsMenu.parentNode) {
        _openFolderActionsMenu.parentNode.removeChild(_openFolderActionsMenu);
      }
      _openFolderActionsMenu = null;
      _openFolderActionsTrigger = null;
    }

    // One-time global listeners for outside-click and Escape.
    document.addEventListener('mousedown', (ev) => {
      if (!_openFolderActionsMenu) return;
      if (_openFolderActionsMenu.contains(ev.target)) return;
      if (_openFolderActionsTrigger && _openFolderActionsTrigger.contains(ev.target)) return;
      _closeFolderActionsMenu();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && _openFolderActionsMenu) _closeFolderActionsMenu();
    });

    /** True when a folder can be upgraded in place and is not on the current pipeline yet. */
    function _isUpgradable(up) {
      return up?.status === 'upgradable' && (Number(up.pipeline_major) || 0) < CURRENT_PIPELINE_MAJOR;
    }

    /** ``pipelineStatus`` is the folder's upgrade status (folderPipelineStatus);
     *  the Upgrade entry is only listed while ``_isUpgradable`` holds. */
    function _buildFolderActionsMenu(folderPath, refreshCallback, pipelineStatus = null) {
      const menu = document.createElement('div');
      menu.className = 'folder-group-actions-menu';

      const items = [
        { icon: 'folder-open', label: T('Open in File Explorer'),
          run: () => window.pywebview.api.open_file_explorer(folderPath) },
        { icon: 'file-text', label: T('Write Photo Metadata'),
          run: () => writeMetadataForFolder(folderPath) },
        { icon: 'heart', label: T('Copy favorites to a folder…'),
          run: () => KestrelFavoritesExport.open(folderPath) },
        { icon: 'gear', label: T('Folder settings…'),
          run: () => openFolderSettingsDialog(folderPath) },
        ...(_isUpgradable(pipelineStatus) ? [
          { icon: 'sparkle', label: T('Upgrade to analysis version {version}', { version: `${CURRENT_PIPELINE_MAJOR}.0` }),
            run: () => upgradeFolderToCurrent(folderPath) },
        ] : []),
        { divider: true },
        { icon: 'trash', label: T('Clear Kestrel Analysis Data'), danger: true,
          run: () => {
            const folderName = (folderPath || '').split(/[\\/]/).filter(Boolean).pop() || folderPath;
            clearKestrelDataForFolder(folderPath, folderName, refreshCallback);
          } },
      ];

      for (const it of items) {
        if (it.divider) {
          const d = document.createElement('div');
          d.className = 'folder-group-actions-divider';
          menu.appendChild(d);
          continue;
        }
        const row = document.createElement('div');
        row.className = 'folder-group-actions-item' + (it.danger ? ' folder-group-actions-item--danger' : '');
        row.innerHTML = `${KestrelIcon(it.icon)} ${it.label}`;
        row.addEventListener('click', (ev) => {
          ev.stopPropagation();
          _closeFolderActionsMenu();
          try { it.run(); } catch (e) { console.error('[folder-actions]', it.label, e); }
        });
        menu.appendChild(row);
      }
      return menu;
    }

    /** Folder action: upgrade an analysed folder to the current pipeline from its
     *  stored crops (quality-model rescoring, plus species re-ID and the smart-search
     *  index for 2.x folders). Local only. */
    async function upgradeFolderToCurrent(folderPath) {
      const api = window.pywebview?.api;
      if (!api?.smart_search_status) return;
      let st = null;
      try { st = await api.smart_search_status(folderPath); } catch (_) { st = null; }
      const up = st?.upgrade || {};
      const name = (folderPath || '').split(/[\\/]/).filter(Boolean).pop() || folderPath;
      if (up.status === 'current') {
        showToast(T('{name} is already on analysis version {version}.', { name: name, version: `${CURRENT_PIPELINE_MAJOR}.0` }), 4000);
        return;
      }
      if (up.status === 'reanalyze' || up.status === 'not_analyzed') {
        showToast(`${name}: ${up.reason || T('analyze this folder again to use analysis version {version}.', { version: `${CURRENT_PIPELINE_MAJOR}.0` })}`, 7000);
        return;
      }
      if (typeof smartSearchUpgradeFolder === 'function') await smartSearchUpgradeFolder(folderPath);
    }

    // Per-folder pipeline status for the folder headers (version label + the
    // Upgrade button) and Perch link state. smart_search_status reads the
    // folder's CSV and search index, so with a big library re-reading them on
    // every render swamped the disk. Results are kept until something that can
    // change them happens: a folder load, an analysis or upgrade finishing, or
    // the Analyze dialog opening. Status reads run two at a time so a slow
    // external disk isn't hit with one read per folder at once.
    const _pipelineStatusCache = new Map(); // folderPath -> promise
    const _STATUS_READS_AT_ONCE = 2;
    let _statusReadsActive = 0;
    const _statusReadQueue = [];

    function _runStatusRead(fn) {
      return new Promise((resolve) => {
        const start = () => {
          _statusReadsActive++;
          Promise.resolve().then(fn).catch(() => null).then((v) => {
            _statusReadsActive--;
            if (_statusReadQueue.length) _statusReadQueue.shift()();
            resolve(v);
          });
        };
        if (_statusReadsActive < _STATUS_READS_AT_ONCE) start(); else _statusReadQueue.push(start);
      });
    }

    function folderPipelineStatus(folderPath) {
      const api = window.pywebview?.api;
      if (!api?.smart_search_status || !folderPath) return Promise.resolve(null);
      const hit = _pipelineStatusCache.get(folderPath);
      if (hit) return hit;
      const promise = _runStatusRead(() => api.smart_search_status(folderPath))
        .then(st => (st?.success ? st.upgrade || null : null));
      _pipelineStatusCache.set(folderPath, promise);
      return promise;
    }

    function invalidateFolderPipelineStatus() { _pipelineStatusCache.clear(); }
    window.invalidateFolderPipelineStatus = invalidateFolderPipelineStatus;

    const _perchLinkCache = new Map(); // folderPath -> promise of read_perch_link

    function folderPerchLink(folderPath) {
      const api = window.pywebview?.api;
      if (!api?.read_perch_link || !folderPath) return Promise.resolve(null);
      let p = _perchLinkCache.get(folderPath);
      if (!p) {
        p = Promise.resolve(api.read_perch_link(folderPath)).catch(() => null);
        _perchLinkCache.set(folderPath, p);
      }
      return p;
    }

    /** Forget cached Perch link state for one folder, or all with no argument. */
    function invalidatePerchLinkCache(folderPath) {
      if (folderPath) _perchLinkCache.delete(folderPath); else _perchLinkCache.clear();
    }
    window.invalidatePerchLinkCache = invalidatePerchLinkCache;

    /** Header label for a folder's analysis pipeline ("Pipeline 2.0.4"). */
    function _pipelineVersionLabel(up) {
      if (!up || up.status === 'not_analyzed') return '';
      if ((Number(up.pipeline_major) || 0) >= CURRENT_PIPELINE_MAJOR) return T('Analysis version {version}', { version: `${CURRENT_PIPELINE_MAJOR}.0` });
      return up.version ? T('Analysis version {version}', { version: up.version }) : T('Analysis version < 2.0');
    }

    /** Show/hide every header Upgrade button from its folder's status and the
     *  queue panel's queued/running upgrades. Called after render and whenever
     *  the set of queued/running upgrades changes. Every folder header calls it
     *  when its status arrives, so calls in the same moment are run once: one
     *  pass per header was quadratic in a library of hundreds of folders. */
    let _upgradeSyncTimer = null;
    function syncFolderUpgradeButtons() {
      if (_upgradeSyncTimer) return;
      _upgradeSyncTimer = setTimeout(() => { _upgradeSyncTimer = null; _syncFolderUpgradeButtonsNow(); }, 16);
    }

    function _syncFolderUpgradeButtonsNow() {
      let busy = new Set();
      try { busy = window.queueUpgradeRunningPaths?.() || new Set(); } catch (_) { }
      for (const btn of document.querySelectorAll('.folder-upgrade-btn[data-folder-path]')) {
        const fp = btn.dataset.folderPath;
        const queued = busy.has(String(fp).replace(/\\/g, '/'));
        btn.disabled = queued;
        btn.innerHTML = queued ? `${KestrelIcon('hourglass')} ${escapeHtml(T('In upgrade queue'))}` : `${KestrelIcon('sparkle')} ${escapeHtml(T('Upgrade to {version}', { version: `${CURRENT_PIPELINE_MAJOR}.0` }))}`;
        btn.classList.toggle('hidden', !(queued || btn.dataset.upgradable === '1'));
      }
      syncUpgradeAllButton();
    }
    window.syncFolderUpgradeButtons = syncFolderUpgradeButtons;

    /** Show the left panel's "Upgrade all" row only while a loaded folder can be upgraded. */
    async function syncUpgradeAllButton() {
      const row = document.getElementById('treeUpgradeAllRow');
      if (!row) return;
      const loaded = [...new Set((rows || []).map(r => r.__rootPath).filter(Boolean))];
      const statuses = await Promise.all(loaded.map(fp => folderPipelineStatus(fp)));
      row.classList.toggle('hidden', !statuses.some(_isUpgradable));
    }
    window.syncUpgradeAllButton = syncUpgradeAllButton;
    document.getElementById('treeUpgradeAll')?.addEventListener('click', () => { upgradeAllLoadedFoldersToCurrent(); });

    /** Folder action: queue every loaded folder that can be upgraded. */
    async function upgradeAllLoadedFoldersToCurrent() {
      const loaded = [...new Set((rows || []).map(r => r.__rootPath).filter(Boolean))];
      if (!loaded.length) return;
      invalidateFolderPipelineStatus();
      const statuses = await Promise.all(loaded.map(fp => folderPipelineStatus(fp)));
      const targets = loaded.filter((fp, i) => statuses[i]?.status === 'upgradable');
      const needReanalysis = statuses.filter(u => u?.status === 'reanalyze').length;
      if (!targets.length) {
        showToast(needReanalysis
          ? T.n(needReanalysis, 'No loaded folder can be upgraded in place; {n} needs to be analyzed again.', 'No loaded folder can be upgraded in place; {n} need to be analyzed again.')
          : T('All loaded folders are already on analysis version {version}.', { version: `${CURRENT_PIPELINE_MAJOR}.0` }), 6000);
        return;
      }
      if (typeof smartSearchQueueUpgrades === 'function') {
        await smartSearchQueueUpgrades(targets, { quietSkips: true, skippedReanalysis: needReanalysis });
      }
      syncFolderUpgradeButtons();
    }

    async function renderScenes() {
      const myVer = ++_renderScenesVersion;
      const minC = parseFloat(el('#speciesConf').value) || 0;
      const search = el('#search').value;
      const sortBy = el('#sortBy').value;
      // Smart-search results are shown flat, in score order (no folder/time grouping).
      const _searchOn = !!String(search || '').trim();
      const _smartActive = typeof smartSearchIsActive === 'function' && smartSearchIsActive();
      const groupByFolder = !_smartActive && (document.getElementById('groupByFolder')?.checked ?? getSetting('groupByFolder', true));
      const groupByTime = !_smartActive && (document.getElementById('groupByTime')?.checked ?? getSetting('groupByTime', true));
      const showBirdThumbs = document.getElementById('showBirdThumbs')?.checked ?? getSetting('showBirdThumbs', false);
      // Widen each card's grid track when bird-crop thumbs are shown, so the
      // main thumb keeps its "no-crop" height and the crop slots into the
      // extra width rather than stealing height from the main image.
      sceneGrid.classList.toggle('grid--bird-thumbs', !!showBirdThumbs);
      window.KestrelGridDensity?.apply(); // the backend settings may have arrived since the last render
      const includeSecondaryCheckbox = document.getElementById('includeSecondarySpecies');
      const includeSecondary = includeSecondaryCheckbox ? includeSecondaryCheckbox.checked : !!getSetting('includeSecondarySpecies', false);
      const includeFamilies = true;
      scenes = aggregateScenes(minC, search, sortBy, includeSecondary, includeFamilies);
      syncUpgradeAllButton(); // left-panel "Upgrade all" row follows the loaded folders

      // Re-resolve _currentScene so the open scene dialog keeps working
      // after the scenes array is regenerated with new objects.
      if (_currentScene) {
        const openId = String(_currentScene.id);
        const refreshed = scenes.find(s => String(s.id) === openId);
        if (refreshed) _currentScene = refreshed;
      }

      // Apply the filter bar's scene filters (review state, favorites only)
      // without mutating global scenes.
      // Reviewed means any of:
      //  - scene tags finalized by user, or scene renamed by user
      //  - manual/verified accept-reject culling decision on any image
      //  - manual star rating on any image
      // 'unreviewed' is the exact complement: scenes carrying no user-assigned
      // trait at all, i.e. the ones that still need work.
      const visibleScenes = scenes.filter(sceneMatchesViewFilters);

      const _showSciOnCards = _getShowSciNames();
      if (_showSciOnCards) SceneGridParts.hydrateSpeciesRecords(visibleScenes);

      updateStatusBar(visibleScenes);

      // Prevent flash-of-empty-content: lock the grid's current height as a
      // minimum so the page layout doesn't collapse while we rebuild the DOM,
      // and save the scroll position of the main container for restoration.
      const mainEl = document.querySelector('main');
      const savedScrollTop = mainEl ? mainEl.scrollTop : 0;
      const currentHeight = sceneGrid.offsetHeight;
      if (currentHeight > 0) {
        sceneGrid.style.minHeight = currentHeight + 'px';
      }
      KestrelGridLazy.reset(mainEl);
      sceneGrid.innerHTML = '';

      if (_searchOn && window.KestrelFolderNotes) {
        const folderMatches = KestrelFolderNotes.collectLoadedFolderMatches(search);
        if (folderMatches.length) {
          sceneGrid.appendChild(
            KestrelFolderNotes.buildMatchesPanel(folderMatches, window.loadOnlyFolder)
          );
        }
      }

      // Show welcome panel when no data is loaded; hide it once a folder is open.
      // The timeline filter bar is the inverse: shown only when scenes exist.
      const _welcomePanel = document.getElementById('welcomePanel');
      if (_welcomePanel) _welcomePanel.classList.toggle('hidden', rows.length > 0);
      const _tfb = document.getElementById('timelineFilterBar');
      if (_tfb) _tfb.classList.toggle('hidden', rows.length === 0);

      // Flat index for shift-click range selection
      _visibleSceneOrder = visibleScenes.map(s => String(s.id));

      // Build folderMap: folderKey → { folderPath, scenes: [ordered scene list] }
      const folderOrder = [];
      const folderMap = new Map();
      for (const s of visibleScenes) {
        const rp = groupByFolder ? (s.representative?.__rootPath || '') : '';
        const fk = rp || '__single__';
        if (!folderMap.has(fk)) { folderMap.set(fk, { folderPath: rp, scenes: [] }); folderOrder.push(fk); }
        folderMap.get(fk).scenes.push(s);
      }

      // Every scene of each folder (not only the visible ones) for the Favorites strip.
      const scenesByRoot = new Map();
      for (const s of scenes) {
        const rp = s.representative?.__rootPath || '';
        if (!scenesByRoot.has(rp)) scenesByRoot.set(rp, []);
        scenesByRoot.get(rp).push(s);
      }

      const ctx = {
        smartActive: _smartActive,
        searchOn: _searchOn,
        showBirdThumbs,
        showFolderHeaders: groupByFolder,
        showSciOnCards: _showSciOnCards,
        isStale: () => myVer !== _renderScenesVersion,
      };
      // Inline folder notes + Favorites strip above the timeline. Hidden while searching:
      // matching folders sit in the top panel and search results are a ranked list.
      const listed = !_searchOn && !_smartActive;
      const fillFolderBody = (bodyEl, fd) => {
        if (listed && ctx.showFolderHeaders && fd.folderPath && window.KestrelFolderNotes) {
          bodyEl.appendChild(KestrelFolderNotes.buildBar(fd.folderPath));
        }
        if (listed) {
          const folderScenes = fd.folderPath ? (scenesByRoot.get(fd.folderPath) || []) : scenes;
          const strip = KestrelFavorites.buildStrip(folderScenes, fd.folderPath, KestrelVideos.favoritesFor(fd));
          if (strip) bodyEl.appendChild(strip);
        }
        // Videos beside the photos join the timeline, or a capture-time grid.
        const shown = listed ? KestrelVideos.withVideos(fd, { groupByTime, sortBy }) : fd.scenes;
        if (groupByTime) {
          SceneGridParts.buildTimeline({ ...fd, scenes: shown }, bodyEl, ctx);
        } else {
          const gridEl = document.createElement('div');
          gridEl.className = 'folder-group-grid grid';
          bodyEl.appendChild(gridEl);
          KestrelGridLazy.attach(gridEl, shown, (g, sc) => SceneGridParts.appendCards(g, sc, ctx), ctx, true);
        }
      };
      for (const fk of folderOrder) {
        const fd = folderMap.get(fk);
        let bodyEl; // receives the timeline or flat grid
        if (ctx.showFolderHeaders && fd.folderPath) {
          const group = SceneGridParts.buildFolderGroup(fd, fk);
          bodyEl = group.bodyEl;
          sceneGrid.appendChild(group.groupEl);
        } else {
          bodyEl = document.createElement('div');
          sceneGrid.appendChild(bodyEl);
        }

        // The body (notes, Favorites strip, timeline) is built only near the view;
        // see js/grid-lazy.js.
        KestrelGridLazy.attachBlock(bodyEl, fd.scenes, (el) => fillFolderBody(el, fd), ctx);
      }

      // Restore scroll position and release the minimum-height lock now that
      // the grid is rebuilt, preventing flash-of-empty-content.
      sceneGrid.style.minHeight = '';
      if (mainEl && savedScrollTop > 0) {
        mainEl.scrollTop = savedScrollTop;
      }
      KestrelGridLazy.buildVisible();

      // Folder headers were just rebuilt with their Repair buttons hidden;
      // re-apply whatever the last diff found. Cheap DOM toggle, no rescan.
      try { if (typeof syncRepairIndicators === 'function') syncRepairIndicators(); } catch (_) { }
    }

    // Update card highlights and show/hide floating action bar based on current selection
    function updateSelectionUI() {
      const n = selectedSceneIds.size;
      document.querySelectorAll('.card[data-scene-id]').forEach(c => {
        c.classList.toggle('selected', selectedSceneIds.has(c.dataset.sceneId));
      });
      const bar = document.getElementById('selectActionBar');
      if (!bar) return;
      if (n >= 2) {
        bar.classList.remove('hidden');
        const lbl = document.getElementById('selectActionLabel');
        if (lbl) lbl.textContent = T.n(n, '{n} scene selected', '{n} scenes selected');
      } else {
        bar.classList.add('hidden');
      }
    }

    // Scroll to a scene card in the grid and give it keyboard focus
    function _focusGridCard(sceneId) {
      _focusedCardId = String(sceneId);
      document.querySelectorAll('.card.focused').forEach(c => c.classList.remove('focused'));
      KestrelGridLazy.reveal(_focusedCardId);
      const card = sceneGrid.querySelector(`.card[data-scene-id="${CSS.escape(_focusedCardId)}"]`);
      if (!card) return;
      card.classList.add('focused');
      // Far-off folders are placeholder boxes whose heights are estimates, and
      // they change size as a smooth scroll passes through and builds them, so a
      // long smooth scroll would stop short. Jump instead, then re-centre once
      // the grids around the card have been built.
      const main = document.querySelector('main');
      const far = main && Math.abs(card.getBoundingClientRect().top - main.getBoundingClientRect().top) > 2 * main.clientHeight;
      card.scrollIntoView({ behavior: far ? 'auto' : 'smooth', block: 'center' });
      if (far) {
        requestAnimationFrame(() => requestAnimationFrame(() => {
          if (card.isConnected) card.scrollIntoView({ behavior: 'auto', block: 'center' });
        }));
      }
    }

    // Right-click menu on a scene card (search results). One menu at a time; closes on
    // any outside mousedown, Escape, scroll or window blur. Reuses the Folder Actions styling.
    let _cardContextMenu = null;
    function _closeCardContextMenu() {
      if (_cardContextMenu && _cardContextMenu.parentNode) _cardContextMenu.parentNode.removeChild(_cardContextMenu);
      _cardContextMenu = null;
    }
    document.addEventListener('mousedown', (ev) => {
      if (_cardContextMenu && !_cardContextMenu.contains(ev.target)) _closeCardContextMenu();
    });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') _closeCardContextMenu(); });
    document.addEventListener('scroll', () => _closeCardContextMenu(), true);
    window.addEventListener('blur', () => _closeCardContextMenu());

    function _openCardContextMenu(x, y, items) {
      _closeCardContextMenu();
      const menu = document.createElement('div');
      menu.className = 'card-context-menu';
      for (const it of items) {
        const row = document.createElement('div');
        row.className = 'folder-group-actions-item';
        row.appendChild(KestrelIcon.el(it.icon));
        row.appendChild(document.createTextNode(' ' + it.label));
        row.addEventListener('click', (ev) => {
          ev.stopPropagation();
          _closeCardContextMenu();
          try { it.run(); } catch (e) { console.error('[card-menu]', it.label, e); }
        });
        menu.appendChild(row);
      }
      document.body.appendChild(menu);
      // Keep the menu inside the window.
      const r = menu.getBoundingClientRect();
      menu.style.left = Math.max(4, Math.min(x, window.innerWidth - r.width - 4)) + 'px';
      menu.style.top = Math.max(4, Math.min(y, window.innerHeight - r.height - 4)) + 'px';
      _cardContextMenu = menu;
    }

    /** Leave the search / filtered view and show a scene at its place in the full timeline:
     *  clears the search box, re-renders, expands its folder group if collapsed, then
     *  scrolls to the card and gives it the keyboard-focus highlight. */
    async function goToSceneInTimeline(sceneId) {
      const sid = String(sceneId);
      const rp = scenes.find(s => String(s.id) === sid)?.representative?.__rootPath || '';
      if (rp) collapsedFolders.delete(rp);
      const input = el('#search');
      if (input) input.value = '';
      if (typeof smartSearchOnInput === 'function') await smartSearchOnInput(); else await renderScenes();
      KestrelGridLazy.reveal(sid);
      const card = sceneGrid.querySelector(`.card[data-scene-id="${CSS.escape(sid)}"]`);
      if (!card) {
        showToast(T('That scene is hidden by the review-state filter.'), 4000);
        return;
      }
      _lastSelectedIdx = _visibleSceneOrder.indexOf(sid);
      _focusGridCard(sid);
    }

    // Clear the focused-card highlight
    function _clearGridFocus() {
      _focusedCardId = null;
      document.querySelectorAll('.card.focused').forEach(c => c.classList.remove('focused'));
    }

    // Get all visible card elements in DOM order
    function _getVisibleCards() {
      return Array.from(sceneGrid.querySelectorAll('.card[data-scene-id]'));
    }

    // Grid keyboard navigation: arrow keys move focus, Enter opens scene dialog
    function _gridKeyHandler(e) {
      if (document.querySelector('dialog[open]')) return;
      if (selectedSceneIds.size > 0) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;

      const isArrow = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key);
      const isEnter = e.key === 'Enter';
      if (!isArrow && !isEnter) return;
      if (!_focusedCardId) return;

      e.preventDefault();

      if (isEnter) {
        // Mirror the mouse path: opening a scene by click also moves the
        // shift-click anchor (see the card click handler), so opening one by
        // keyboard must too, or the anchor is left behind at whichever card
        // was last clicked.
        _lastSelectedIdx = _visibleSceneOrder.indexOf(String(_focusedCardId));
        openSceneDialog(_focusedCardId);
        return;
      }

      const cards = _getVisibleCards();
      if (cards.length === 0) return;
      const curIdx = cards.findIndex(c => c.dataset.sceneId === _focusedCardId);
      if (curIdx < 0) return;
      const curCard = cards[curIdx];

      let nextIdx = -1;
      if (e.key === 'ArrowLeft') {
        nextIdx = curIdx - 1;
      } else if (e.key === 'ArrowRight') {
        nextIdx = curIdx + 1;
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
        const curRect = curCard.getBoundingClientRect();
        const curCenterX = curRect.left + curRect.width / 2;
        const dir = e.key === 'ArrowDown' ? 1 : -1;
        let bestIdx = -1, bestDist = Infinity;
        for (let i = 0; i < cards.length; i++) {
          if (i === curIdx) continue;
          const r = cards[i].getBoundingClientRect();
          const rowDiff = dir > 0 ? r.top - curRect.top : curRect.top - r.top;
          if (rowDiff < 10) continue;
          const dist = Math.abs(r.left + r.width / 2 - curCenterX) + rowDiff * 2;
          if (dist < bestDist) { bestDist = dist; bestIdx = i; }
        }
        nextIdx = bestIdx;
      }

      if (nextIdx >= 0 && nextIdx < cards.length) {
        const nextId = cards[nextIdx].dataset.sceneId;
        _focusGridCard(nextId);
        // Keep the shift-click anchor with the focused card. Without this,
        // arrowing across the grid leaves _lastSelectedIdx wherever the last
        // mouse click happened, and the next Shift+Click selects everything
        // between that stale card and the clicked one rather than starting a
        // fresh range from where the user actually is.
        //
        // Safe against clobbering a range selection: this handler returns
        // early while selectedSceneIds is non-empty, so arrow keys never move
        // the anchor mid-selection.
        _lastSelectedIdx = _visibleSceneOrder.indexOf(String(nextId));
      }
    }
    document.addEventListener('keydown', _gridKeyHandler);

    // Merge all currently selected scenes (must all be in same folder)
    /** Selection bar: mark every selected scene as reviewed with the tags it shows. */
    function executeSelectionReview() {
      let n = 0;
      for (const id of selectedSceneIds) {
        // An already-reviewed scene keeps its tags: _finalizeSceneReview rebuilds them
        // from the model's visible tags, which would undo the user's corrections.
        if (_getSceneScenedataEntry(id, false)?.user_tags?.finalized) continue;
        if (_finalizeSceneReview(id)) n += 1;
      }
      if (!n) return;
      setStatus(T.n(n, 'Confirmed species on {n} scene.', 'Confirmed species on {n} scenes.'));
      renderScenes();
    }

    /** Selection bar: reject the undecided photos of every selected scene. */
    function executeSelectionRejectUndecided() {
      let photos = 0;
      for (const id of selectedSceneIds) photos += rejectUndecidedRows(getSceneRows(id));
      setStatus(photos
        ? T.n(photos, 'Rejected {n} undecided photo in {size} scenes.', 'Rejected {n} undecided photos in {size} scenes.', { size: selectedSceneIds.size })
        : T('Every photo in the selected scenes already has a decision.'));
      if (photos) renderScenes();
    }

    async function executeSelectionMerge() {
      const ids = Array.from(selectedSceneIds);
      if (ids.length < 2) return;
      const parsed = ids.map(id => {
        const parts = String(id).split(':');
        const count = parts.pop();
        const slot = parts.length ? parseInt(parts[0], 10) : 0;
        return { id, slot, count };
      });
      const slots = new Set(parsed.map(p => p.slot));
      if (slots.size > 1) {
        await KestrelDialog.notice('mergeDifferentFolders');
        return;
      }
      const target = parsed.slice().sort((a, b) => parseNumber(a.count) - parseNumber(b.count))[0];
      const slot = target.slot;
      const targetCount = target.count;
      const mergedSceneId = String(slot != null ? slot + ':' + targetCount : targetCount);
      let changed = 0;
      for (const r of rows) {
        if ((r.__folderSlot ?? 0) !== slot) continue;
        if (parsed.some(p => p.count === String(r.scene_count)) && String(r.scene_count) !== targetCount) {
          r.scene_count = targetCount; changed++;
        }
      }
      const rpForMerge = rows.find(r => (r.__folderSlot ?? 0) === slot)?.__rootPath || rootPath || '';
      // Update scenedata: move filenames from non-target scenes into target scene
      if (hasPywebviewApi) {
        if (rpForMerge) {
          const sd = _initScenedata(rpForMerge);
          const allMovedFiles = new Set();
          for (const p of parsed) {
            if (p.count !== targetCount && sd.scenes[p.count]) {
              for (const f of sd.scenes[p.count].image_filenames || []) allMovedFiles.add(f);
              delete sd.scenes[p.count];
            }
          }
          if (!sd.scenes[targetCount]) {
            sd.scenes[targetCount] = { scene_id: targetCount, image_filenames: [], name: '', status: 'pending', user_tags: { species: [], families: [], finalized: false } };
          }
          for (const f of allMovedFiles) {
            if (!sd.scenes[targetCount].image_filenames.includes(f)) sd.scenes[targetCount].image_filenames.push(f);
          }
        }
      }
      if (changed) {
        markDirty(rpForMerge);
        setStatus(T('Merged {count} scenes into #{targetCount}. {changed} rows updated.', { count: ids.length, targetCount: targetCount, changed: changed }));
      }
      selectedSceneIds.clear();
      _lastSelectedIdx = -1;
      updateSelectionUI();
      await renderScenes();
      // Scroll to the merged scene card; fall back to current scroll position
      KestrelGridLazy.reveal(mergedSceneId);
      const mergedCard = document.querySelector(`.card[data-scene-id="${CSS.escape(mergedSceneId)}"]`);
      if (mergedCard) mergedCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    // Render images inside the scene dialog, honoring the manual-rated filter and stable ordering
