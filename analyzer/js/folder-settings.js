    // ── Folder settings dialog ─────────────────────────────────────────
    // Opened from Folder actions → Folder settings…. Gathers the things a user
    // can change on an analysed folder without re-analysing it:
    //   • summary + folder details (read-only) • species region (re-score)
    //   • hide non-bird wildlife (display filter) • capture time • scene grouping
    //   • reset accept / reject decisions (destructive, last)
    // Built on demand (no static markup) and removed again on close.

    /** Fetch one folder's display settings into _folderSettings (called when folders load). */
    async function loadFolderSettingsFor(root) {
      if (!root) return;
      const api = window.pywebview?.api;
      if (!api?.get_folder_settings) return;
      try {
        const res = await api.get_folder_settings(root);
        _folderSettings[root] = res?.success ? (res.settings || {}) : {};
      } catch (_) {
        _folderSettings[root] = {};
      }
    }

    /** Drop per-row caches derived from crops_json so a changed wildlife filter takes effect. */
    function _fsetInvalidateRows(folderPath) {
      for (const r of rows) {
        if (r.__rootPath === folderPath) _invalidateRowCropCache(r);
      }
    }

    /** Folder counts the dialog needs from the loaded rows (scenes, reviewed, cull decisions). */
    function _fsetLoadedCounts(folderPath) {
      const folderRows = rows.filter(r => r.__rootPath === folderPath);
      if (!folderRows.length) return null;
      const groups = new Map();
      for (const r of folderRows) {
        const sc = String(r.scene_count);
        if (!groups.has(sc)) groups.set(sc, []);
        groups.get(sc).push(r);
      }
      let reviewed = 0;
      for (const [sc, arr] of groups) {
        const sd = _scenedata[folderPath]?.scenes?.[sc];
        const scene = {
          images: arr,
          isApproved: !!sd?.user_tags?.finalized,
          sceneName: sd?.name || (arr.find(a => (a.scene_name || '').trim())?.scene_name || '').trim(),
        };
        if (isManuallyReviewedScene(scene)) reviewed++;
      }
      const cull = _cullCounts(folderRows);
      return { images: folderRows.length, scenes: groups.size, reviewed, ...cull };
    }

    function _fsetFmtDate(isoOrMs) {
      const d = new Date(isoOrMs);
      if (Number.isNaN(d.getTime())) return '';
      return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    }

    function _fsetPipelineText(info) {
      if (info.pipeline_version) return info.pipeline_version;
      const major = Number(info.pipeline_major) || 0;
      return major >= 2 ? `${major}.x` : T('older than 2.0');
    }

    function _fsetRegionText(codes) {
      if (!Array.isArray(codes) || !codes.length) return T('Not recorded');
      if (codes.some(c => String(c).toLowerCase() === 'global')) return T('Global (all world birds)');
      const meta = (typeof _birdCatalogMeta !== 'undefined' && _birdCatalogMeta) || null;
      return codes.map(c => (meta?.regions || []).find(r => r.code === c)?.label || c).join(', ');
    }

    function _fsetRow(label, valueHtml) {
      return `<div class="fset-k">${escapeHtml(label)}</div><div class="fset-v">${valueHtml}</div>`;
    }

    async function openFolderSettingsDialog(folderPath) {
      if (!folderPath) { showToast(T('No folder selected'), 2500); return; }
      const api = window.pywebview?.api;
      const folderName = folderBaseName(folderPath) || folderPath;
      document.getElementById('folderSettingsDlg')?.remove();

      const dlg = document.createElement('dialog');
      dlg.id = 'folderSettingsDlg';
      dlg.className = 'kdlg kdlg--md kdlg--flex fset-dlg';
      dlg.setAttribute('aria-labelledby', 'fsetTitle');
      dlg.innerHTML = `
        <div class="fset-head">
          <div class="fset-head-text">
            <h3 data-i18n id="fsetTitle" class="k-dialog-title">Folder settings</h3>
            <div class="fset-sub" title="${escapeHtml(folderPath)}">${escapeHtml(folderName)}</div>
          </div>
          <button data-i18n-attr="aria-label" type="button" class="k-btn--icon k-btn--quiet" id="fsetX" aria-label="Close">${KestrelIcon('x')}</button>
        </div>
        <div class="fset-body">
          <div class="fset-summary" id="fsetSummary"></div>
          <details class="fset-details">
            <summary data-i18n>Folder details</summary>
            <div class="fset-grid" id="fsetInfo"><div data-i18n class="fset-k">Loading…</div><div class="fset-v"></div></div>
          </details>

          <h4 data-i18n class="k-section-title fset-title">Species</h4>
          <div class="k-row fset-row--top">
            <div data-i18n class="k-row-label">Species region
              <span class="k-row-hint" id="fsetRegionNow"></span>
              <span data-i18n class="k-row-hint" id="fsetRegionHint">Re-scores species names from data saved during analysis. Photos are not analyzed again, and species you confirmed are kept.</span>
            </div>
            <div class="fset-region" id="fsetRegionBlock">
              <select data-i18n-attr="aria-label" id="fsetRegionMode" aria-label="Species region"></select>
              <div data-i18n-attr="aria-label" class="fset-region-grid hidden" id="fsetRegionCustom" role="group" aria-label="Species regions"></div>
              <button data-i18n type="button" class="k-btn--sm" id="fsetRegionApply">Re-score species</button>
              <div class="fset-progress hidden" id="fsetRegionProgress"><div class="fset-progress-fill" id="fsetRegionFill"></div></div>
            </div>
          </div>
          <div class="k-row">
            <label data-i18n class="k-row-label" for="fsetIgnoreWildlife">Hide non-bird wildlife
              <span data-i18n class="k-row-hint" id="fsetWildlifeHint">Only changes what Kestrel shows. The detections stay saved, so you can turn this off again.</span></label>
            <input type="checkbox" class="k-switch" id="fsetIgnoreWildlife" disabled />
          </div>

          <h4 data-i18n class="k-section-title fset-title">Photos and scenes</h4>
          <div class="k-row">
            <div data-i18n class="k-row-label">Capture time
              <span data-i18n class="k-row-hint">Shift every photo's time if the camera clock was wrong.</span></div>
            <button data-i18n type="button" class="k-btn--sm" id="fsetCaptureTime">Adjust capture time…</button>
          </div>
          <div class="k-row">
            <div data-i18n class="k-row-label">Scene grouping
              <span data-i18n class="k-row-hint">Change how photos are split into scenes.</span></div>
            <button data-i18n type="button" class="k-btn--sm" id="fsetRegroup">Regroup scenes…</button>
          </div>

          <h4 data-i18n class="k-section-title fset-title">Reset accept and reject decisions</h4>
          <div class="k-row">
            <div data-i18n class="k-row-label">Confirmed decisions
              <span data-i18n class="k-row-hint">Cull mode suggestions you confirmed go back to Undecided.</span></div>
            <button data-i18n type="button" class="k-btn--sm k-btn--quiet" id="fsetResetVerified">Reset confirmed</button>
          </div>
          <div class="k-row">
            <div data-i18n class="k-row-label">All decisions
              <span data-i18n class="k-row-hint">Every accepted and rejected photo goes back to Undecided. Star ratings and tags are not changed.</span></div>
            <button data-i18n type="button" class="k-btn--sm k-btn--danger" id="fsetResetAll">Reset all…</button>
          </div>
        </div>
        <div class="kdlg-footer"><button data-i18n type="button" id="fsetClose">Done</button></div>
      `;
      document.body.appendChild(dlg);
      const $ = (sel) => dlg.querySelector(sel);
      const closeDlg = () => { try { dlg.close(); } catch (_) { } dlg.remove(); };
      dlg.addEventListener('close', () => dlg.remove());
      $('#fsetClose').addEventListener('click', closeDlg);
      $('#fsetX').addEventListener('click', closeDlg);
      dlg.showModal();

      // ── Capture time / regroup: hand over to their own dialogs ──────────────
      $('#fsetCaptureTime').addEventListener('click', () => { closeDlg(); showAdjustCaptureTimeDialog(folderPath); });
      $('#fsetRegroup').addEventListener('click', () => { closeDlg(); openRegroupDialog(folderPath); });

      // ── Reset culling decisions ─────────────────────────────────────────────
      const afterReset = (message) => {
        showToast(message, 3000);
        renderInfo();
      };
      $('#fsetResetVerified').addEventListener('click', () => {
        const changed = resetFolderCullState(folderPath, 'verified');
        afterReset(changed > 0
          ? T.n(changed, 'Reset {n} confirmed decision', 'Reset {n} confirmed decisions')
          : T('No confirmed decisions to reset'));
      });
      $('#fsetResetAll').addEventListener('click', async () => {
        if (!(await KestrelDialog.confirm('resetAllDecisions', { name: folderName }))) return;
        const changed = resetFolderCullState(folderPath, 'all');
        afterReset(changed > 0
          ? T.n(changed, 'Reset {n} manual/confirmed decision', 'Reset {n} manual/confirmed decisions')
          : T('No manual/confirmed decisions to reset'));
      });

      // ── Folder info ─────────────────────────────────────────────────────────
      let info = null;
      let perchLink = null;
      const renderInfo = () => {
        const counts = _fsetLoadedCounts(folderPath);
        const imgs = counts ? counts.images : info?.image_count;
        const scs = counts ? counts.scenes : info?.scene_count;
        const n = (v) => Number(v).toLocaleString();
        const pills = [];
        if (imgs != null) pills.push(T.n(Number(imgs), '{n} photo', '{n} photos'));
        if (scs != null) pills.push(T.n(Number(scs), '{n} scene', '{n} scenes'));
        if (counts) pills.push(T('{reviewed} of {scenes} reviewed', { reviewed: n(counts.reviewed), scenes: n(counts.scenes) }));
        let summary = pills.map(t => `<span class="k-pill">${escapeHtml(t)}</span>`).join('');
        if (counts) {
          summary += `<div class="fset-cull">` +
            `<span class="fset-cull-accept">${escapeHtml(T('{n} accepted', { n: n(counts.accepted) }))}</span>` +
            `<span class="fset-cull-reject">${escapeHtml(T('{n} rejected', { n: n(counts.rejected) }))}</span>` +
            `<span>${escapeHtml(T('{n} undecided', { n: n(counts.undecided) }))}</span></div>`;
        }
        $('#fsetSummary').innerHTML = summary;

        const parts = [_fsetRow(T('Folder'), `<span class="fset-path">${escapeHtml(folderPath)}</span>`)];
        if (info) {
          parts.push(_fsetRow(T('Analysis version'), escapeHtml(_fsetPipelineText(info))));
          const when = info.analyzed_utc ? _fsetFmtDate(info.analyzed_utc) : '';
          if (when) parts.push(_fsetRow(T('Analyzed'), escapeHtml(when)));
        }
        if (perchLink) {
          const url = String(perchLink.perch_url || '');
          const published = Number(perchLink.uploaded_at_ms) > 0 ? escapeHtml(' ' + T('· shared {date}', { date: _fsetFmtDate(Number(perchLink.uploaded_at_ms)) })) : '';
          parts.push(_fsetRow(T('Perch'), `${escapeHtml(String(perchLink.title || T('Shared')))}${published}` +
            (url ? ` <button type="button" class="k-btn--sm k-btn--quiet fset-link" id="fsetPerchOpen" data-i18n>Open on Perch</button>` : '')));
        }
        $('#fsetInfo').innerHTML = parts.join('');
        const openBtn = $('#fsetPerchOpen');
        if (openBtn) openBtn.addEventListener('click', () => { try { api.open_perch_url(String(perchLink.perch_url)); } catch (_) { } });
      };
      renderInfo();

      try { if (typeof loadSpeciesFamilyMap === 'function') await loadSpeciesFamilyMap(); } catch (_) { }
      try {
        const [infoRes, linkRes] = await Promise.all([
          api?.get_folder_info ? api.get_folder_info(folderPath) : null,
          api?.read_perch_link ? api.read_perch_link(folderPath) : null,
        ]);
        if (infoRes?.success) info = infoRes.info;
        if (linkRes?.present && linkRes.link) perchLink = linkRes.link;
      } catch (e) { console.warn('[folder-settings] info load failed', e); }
      if (!dlg.isConnected) return;
      renderInfo();
      if (!info) {
        $('#fsetWildlifeHint').textContent = T('Could not read this folder\'s data.');
        $('#fsetRegionApply').disabled = true;
        return;
      }

      // ── Ignore wildlife ─────────────────────────────────────────────────────
      const wl = $('#fsetIgnoreWildlife');
      wl.checked = !!_folderSettings[folderPath]?.ignore_wildlife;
      if (info.wildlife_crops > 0 || wl.checked) {
        wl.disabled = false;
        $('#fsetWildlifeHint').textContent = T.n(info.wildlife_crops, '{n} wildlife detection in this folder.', '{n} wildlife detections in this folder.') + ' ' +
          T('This only changes what Kestrel shows; the detections stay saved.');
      } else {
        $('#fsetWildlifeHint').textContent = info.wildlife_enabled
          ? T('No non-bird wildlife was detected in this folder.')
          : T('This folder was analyzed with wildlife detection off, so there is nothing to hide.');
      }
      wl.addEventListener('change', async () => {
        const want = wl.checked;
        wl.disabled = true;
        let res = null;
        try { res = await api.set_folder_setting(folderPath, 'ignore_wildlife', want); } catch (e) { res = { success: false, error: String(e) }; }
        wl.disabled = false;
        if (!res?.success) {
          wl.checked = !want;
          showToast(T('Could not save: {value}', { value: res?.error || 'unknown error' }), 5000);
          return;
        }
        _folderSettings[folderPath] = res.settings || { ignore_wildlife: want };
        _fsetInvalidateRows(folderPath);
        try { await renderScenes(); } catch (_) { }
        showToast(want ? T('Hiding non-bird wildlife in this folder') : T('Showing non-bird wildlife in this folder'), 3000);
      });

      // ── Species detection region ────────────────────────────────────────────
      $('#fsetRegionNow').textContent = T('Current region: {fsetRegionText}', { fsetRegionText: _fsetRegionText(info.species_regions) });
      _fsetBuildRegionPicker(dlg, info);
      const applyBtn = $('#fsetRegionApply');
      if (!info.rescore_supported) {
        $('#fsetRegionBlock').classList.add('is-disabled');
        for (const c of dlg.querySelectorAll('#fsetRegionBlock select, #fsetRegionBlock input, #fsetRegionBlock button')) c.disabled = true;
        $('#fsetRegionHint').textContent = info.rescore_reason || T('Not available for this folder.');
        $('#fsetRegionHint').classList.add('fset-hint--warn');
        $('#fsetRegionNow').classList.add('hidden');
      }
      applyBtn.addEventListener('click', () => _fsetApplyRegions(dlg, folderPath, folderName, info));
    }

    function _fsetBuildRegionPicker(dlg, info) {
      const sel = dlg.querySelector('#fsetRegionMode');
      const custom = dlg.querySelector('#fsetRegionCustom');
      const meta = (typeof _birdCatalogMeta !== 'undefined' && _birdCatalogMeta) || { regions: [], region_counts: {}, total_species: 0 };
      const counts = meta.region_counts || {};
      const regions = (Array.isArray(meta.regions) ? meta.regions : []).filter(r => r && r.code && r.code !== 'Worldwide');
      const current = Array.isArray(info.species_regions) ? info.species_regions : [];
      const isGlobal = current.some(c => String(c).toLowerCase() === 'global');
      // No recorded region (e.g. a folder analyzed before regions were recorded): don't pre-select an arbitrary one.
      let html = current.length ? '' : '<option value="" disabled selected data-i18n>Choose a region…</option>';
      if (regions.length) {
        html += `<optgroup label="${escapeHtml(T('One region'))}">`;
        for (const r of regions) {
          const c = counts[r.code] > 0 ? ' ' + T('— {count} species', { count: Number(counts[r.code]).toLocaleString() }) : '';
          html += `<option value="region:${escapeHtml(r.code)}">${escapeHtml(r.label)}${c}</option>`;
        }
        html += '</optgroup><option value="custom" data-i18n>Several regions…</option>';
      }
      const total = meta.total_species > 0 ? ` (${Number(meta.total_species).toLocaleString()})` : '';
      html += `<option value="global">${escapeHtml(T('Global — all world birds'))}${total}</option>`;
      sel.innerHTML = html;
      custom.innerHTML = regions.map(r =>
        `<label title="${escapeHtml(r.label)}"><input type="checkbox" class="fset-region-cb" data-region-code="${escapeHtml(r.code)}"` +
        ` ${current.includes(r.code) ? 'checked' : ''} /><span>${escapeHtml(r.label)}</span></label>`).join('');
      if (isGlobal) sel.value = 'global';
      else if (current.length === 1 && regions.some(r => r.code === current[0])) sel.value = `region:${current[0]}`;
      else if (current.length > 1) sel.value = 'custom';
      const sync = () => custom.classList.toggle('hidden', sel.value !== 'custom');
      sel.addEventListener('change', sync);
      sync();
    }

    function _fsetSelectedRegions(dlg) {
      const mode = dlg.querySelector('#fsetRegionMode').value;
      if (mode === 'global') return ['global'];
      if (mode.startsWith('region:')) return [mode.slice('region:'.length)];
      return Array.from(dlg.querySelectorAll('#fsetRegionCustom .fset-region-cb'))
        .filter(cb => cb.checked).map(cb => cb.dataset.regionCode).filter(Boolean);
    }

    async function _fsetApplyRegions(dlg, folderPath, folderName, info) {
      const api = window.pywebview?.api;
      const regions = _fsetSelectedRegions(dlg);
      if (!regions.length) { showToast(T('Pick at least one region'), 3000); return; }
      const label = _fsetRegionText(regions);
      if (!(await KestrelDialog.confirm('rescoreSpecies', { name: folderName, regions: label }))) return;

      const btn = dlg.querySelector('#fsetRegionApply');
      const bar = dlg.querySelector('#fsetRegionProgress');
      const fill = dlg.querySelector('#fsetRegionFill');
      const hint = dlg.querySelector('#fsetRegionHint');
      btn.disabled = true;
      // The backend rewrites the CSV; flush pending edits first so a later save
      // cannot write the old species back.
      try { if (dirty && typeof saveCsv === 'function') await saveCsv(); } catch (_) { }
      let res = null;
      try { res = await api.rescore_folder_species_regions(folderPath, regions); } catch (e) { res = { success: false, error: String(e) }; }
      if (!res?.success) {
        btn.disabled = false;
        showToast(res?.error || T('Could not start re-scoring'), 6000);
        return;
      }
      bar.classList.remove('hidden');
      hint.textContent = T('Re-scoring species…');
      let st = null;
      for (;;) {
        await new Promise(r => setTimeout(r, 400));
        try { st = await api.get_species_rescore_status(folderPath); } catch (_) { st = null; }
        if (!st?.success) break;
        if (st.total > 0) fill.style.width = `${Math.round((st.done / st.total) * 100)}%`;
        if (st.state !== 'running') break;
      }
      bar.classList.add('hidden');
      fill.style.width = '0%';
      btn.disabled = false;
      if (st?.state === 'done') {
        const s = st.stats || {};
        const images = T.n(Number(s.images || 0), '{n} image', '{n} images');
        let msg = T.n(Number(s.changed || 0), 'Species re-scored for {label}: {n} name changed across {images}', 'Species re-scored for {label}: {n} names changed across {images}', { label, images });
        if (s.locked) msg += T.n(Number(s.locked), '; species you confirmed were kept ({n} image)', '; species you confirmed were kept ({n} images)');
        msg += '.';
        showToast(msg, 7000);
        info.species_regions = s.regions || regions;
        if (dlg.isConnected) {
          dlg.querySelector('#fsetRegionNow').textContent = T('Current region: {fsetRegionText}', { fsetRegionText: _fsetRegionText(info.species_regions) });
          hint.textContent = msg;
        }
        try { if (typeof reloadCurrentFolders === 'function') await reloadCurrentFolders(); } catch (e) { console.warn('[folder-settings] reload failed', e); }
      } else {
        const err = st?.error || 'unknown error';
        hint.textContent = T('Re-scoring failed: {err}', { err: err });
        showToast(T('Re-scoring failed: {err}', { err: err }), 7000);
      }
    }
