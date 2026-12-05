// Copy (or move) a folder's favorite photos to another folder, with their
// RAW+JPEG companions and .xmp sidecars. Opened from the Folder actions menu
// and from the Favorites list in Cull mode:
//
//   KestrelFavoritesExport.open(folderPath);
//
// The copy itself is the bridge call copy_favorites_to_folder
// (favorites_bridge.py), which never replaces a file in the destination.
(function () {
  const TEXT = {
    title: T('Copy favorites to a folder'),
    intro: T('{n} favorite photos in “{folder}”. Matching RAW, JPEG and .xmp files go with them.'),
    introOne: T('1 favorite photo in “{folder}”. Matching RAW, JPEG and .xmp files go with it.'),
    none: T('No favorites in this folder yet. Press F on a photo to add it to your favorites.'),
    dest: T('Destination'),
    destNone: T('No folder chosen'),
    choose: T('Choose folder…'),
    move: T('Move instead of copy'),
    moveHint: T('Moved photos leave this folder. Kestrel keeps their previews and decisions, but can’t open the originals any more. Rejected favorites are only copied.'),
    keepHint: T('Files already in the destination are never replaced. A photo that is already there is skipped; a different photo with the same name is saved with -2 added to its name.'),
    cancel: T('Cancel'),
    copyN: T('Copy {n} photos'),
    copyOne: T('Copy 1 photo'),
    moveN: T('Move {n} photos'),
    moveOne: T('Move 1 photo'),
    copying: T('Copying…'),
    moving: T('Moving…'),
    desktopOnly: T('Copying favorites needs the Kestrel desktop app'),
    copied: T('Copied {n} of {total} favorites to “{dest}”'),
    moved: T('Moved {n} of {total} favorites to “{dest}”'),
    already: T('{n} already there'),
    renamed: T('{n} saved with a new name'),
    failed: T('{n} not copied'),
    error: T('Favorites were not copied: {error}'),
  };

  function fill(t, p) {
    return String(t).replace(/\{(\w+)\}/g, (m, k) => (p && p[k] != null ? String(p[k]) : m));
  }

  function baseName(path) {
    return String(path || '').replace(/\\/g, '/').split('/').filter(Boolean).pop() || String(path || '');
  }

  /** Toast text for a copy_favorites_to_folder result. */
  function summary(res, total) {
    const anyDone = res && (res.success || (res.transferred || []).length || (res.already || []).length);
    if (!anyDone) {
      return fill(TEXT.error, { error: (res && res.error) || T('unknown error') });
    }
    const done = (res.transferred || []).length;
    const parts = [fill(res.move ? TEXT.moved : TEXT.copied, { n: done, total, dest: baseName(res.dest) })];
    const already = (res.already || []).length;
    const renamed = (res.renamed || []).length;
    const failed = Math.max(0, total - done - already);
    if (already) parts.push(fill(TEXT.already, { n: already }));
    if (renamed) parts.push(fill(TEXT.renamed, { n: renamed }));
    if (failed) parts.push(fill(TEXT.failed, { n: failed }));
    return parts.join('. ') + '.';
  }

  function favoriteFilenames(folderPath) {
    const list = (typeof rows !== 'undefined' && Array.isArray(rows)) ? rows : [];
    const seen = new Set();
    const out = [];
    for (const r of list) {
      if (r.__rootPath !== folderPath || !KestrelFavorites.isFavorite(r) || !r.filename) continue;
      if (seen.has(r.filename)) continue;
      seen.add(r.filename);
      out.push(r.filename);
    }
    return out;
  }

  function buildDialog(folderPath, names) {
    const n = names.length;
    const dlg = document.createElement('dialog');
    dlg.className = 'kdlg kdlg--sm kdlg--flex k-ask';
    dlg.setAttribute('aria-labelledby', 'favExportTitle');
    dlg.innerHTML = `
      <div class="kdlg-body">
        <h3 class="k-dialog-title" id="favExportTitle"></h3>
        <p class="k-ask-body" data-f="intro"></p>
        <div class="k-row">
          <div class="k-row-label"><span data-f="destLabel"></span>
            <span class="k-row-hint" data-f="dest"></span></div>
          <button type="button" class="k-btn--quiet" data-f="choose"></button>
        </div>
        <div class="k-row">
          <label class="k-row-label" for="favExportMove"><span data-f="moveLabel"></span>
            <span class="k-row-hint" data-f="moveHint"></span></label>
          <input type="checkbox" class="k-switch" id="favExportMove" />
        </div>
        <p class="k-ask-body" data-f="keepHint"></p>
      </div>
      <div class="kdlg-footer">
        <button type="button" class="k-btn--quiet" data-f="cancel"></button>
        <button type="button" class="primary" data-f="go" disabled></button>
      </div>`;
    const f = (k) => dlg.querySelector(`[data-f="${k}"]`);
    f('intro').textContent = fill(n === 1 ? TEXT.introOne : TEXT.intro, { n, folder: baseName(folderPath) });
    f('destLabel').textContent = TEXT.dest;
    f('dest').textContent = TEXT.destNone;
    f('choose').textContent = TEXT.choose;
    f('moveLabel').textContent = TEXT.move;
    f('moveHint').textContent = TEXT.moveHint;
    f('keepHint').textContent = TEXT.keepHint;
    f('cancel').textContent = TEXT.cancel;
    dlg.querySelector('#favExportTitle').textContent = TEXT.title;
    return { dlg, f };
  }

  async function open(folderPath) {
    const api = window.pywebview?.api;
    if (!api?.copy_favorites_to_folder) { showToast(TEXT.desktopOnly, 4000); return; }
    const names = favoriteFilenames(folderPath);
    if (!names.length) { showToast(TEXT.none, 4000); return; }
    const n = names.length;
    const { dlg, f } = buildDialog(folderPath, names);
    const moveBox = dlg.querySelector('#favExportMove');
    let dest = '';
    const syncGo = () => {
      const t = moveBox.checked ? (n === 1 ? TEXT.moveOne : TEXT.moveN) : (n === 1 ? TEXT.copyOne : TEXT.copyN);
      f('go').textContent = fill(t, { n });
      f('go').disabled = !dest;
    };
    moveBox.addEventListener('change', syncGo);
    f('choose').addEventListener('click', async () => {
      let picked = null;
      try { picked = await api.choose_directory('favorites'); } catch (e) { console.error('[favorites-export] picker', e); }
      if (!picked) return;
      dest = picked;
      f('dest').textContent = dest;
      f('dest').title = dest;
      syncGo();
    });
    f('cancel').addEventListener('click', () => dlg.close());
    f('go').addEventListener('click', async () => {
      const move = moveBox.checked;
      dlg.querySelectorAll('button, input').forEach(el => { el.disabled = true; });
      f('go').textContent = move ? TEXT.moving : TEXT.copying;
      let res;
      try { res = await api.copy_favorites_to_folder(folderPath, names, dest, move); } catch (e) { res = { success: false, error: String(e) }; }
      dlg.close();
      showToast(summary(res, n), 7000);
    });
    dlg.addEventListener('close', () => dlg.remove());
    syncGo();
    document.body.append(dlg);
    dlg.showModal();
    f('choose').focus();
  }

  window.KestrelFavoritesExport = { open, summary, TEXT };
})();
