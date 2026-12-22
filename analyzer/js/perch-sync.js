// Species names and favorites changed after a folder was published: the banner
// in the linked Perch dialog, the list of changes, and the sync itself. The
// comparison is made in Python (perch_sync.py).
(function () {
  const TEXT = {
    favorites: T('Favorites'),
    species: T('Species'),
    family: T('Family'),
    none: T('(none)'),
    confirmed: T('Species confirmed'),
    sync: T('Sync'),
    syncing: T('Syncing…'),
    retry: T('Retry sync'),
    done: T('Synced to Perch.'),
    upToDate: T('Perch is already up to date.'),
    title: T('Changes since you published'),
  };
  const ERRORS = {
    no_auth: T('Sign in to Perch to sync changes.'),
    unauthorized: T('Sign in to Perch to sync changes.'),
    forbidden: T('This perch belongs to a different Perch account.'),
    not_found: T('This perch no longer exists on Perch.'),
    unreachable: T('Couldn\'t reach Perch — check your connection and try again.'),
    not_linked: T('This folder is no longer linked to a perch.'),
  };

  const $ = (id) => document.getElementById(id);
  let current = null;  // { rootPath, isCurrent, changes, favorites } while the banner shows

  function div(className, text) {
    const d = document.createElement('div');
    d.className = className;
    if (text) d.textContent = text;
    return d;
  }

  function names(list) {
    return (list || []).map((n) => T.species(n)).join(', ') || TEXT.none;
  }

  /** One "Species: old → new" line. */
  function diffLine(label, before, after) {
    const line = div('perch-tag-sync-diff');
    const add = (className, text) => {
      const s = document.createElement('span');
      s.className = className;
      s.textContent = text;
      line.appendChild(s);
    };
    add('perch-tag-sync-diff-label', label + ': ');
    add('perch-tag-sync-old', names(before));
    add('perch-tag-sync-arrow', ' → ');
    add('perch-tag-sync-new', names(after));
    return line;
  }

  function favoritesText({ added, removed }) {
    return [
      added ? T.n(added, '{n} added', '{n} added') : '',
      removed ? T.n(removed, '{n} removed', '{n} removed') : '',
    ].filter(Boolean).join(' · ');
  }

  function row(title, lines) {
    const r = div('perch-tag-sync-row');
    r.append(div('perch-tag-sync-row-title', title), ...lines);
    return r;
  }

  function sceneRow(c) {
    const same = (a, b) => JSON.stringify(a || []) === JSON.stringify(b || []);
    const lines = [];
    if (!same(c.species, c.remoteSpecies)) lines.push(diffLine(TEXT.species, c.remoteSpecies, c.species));
    if (!same(c.family, c.remoteFamily)) lines.push(diffLine(TEXT.family, c.remoteFamily, c.family));
    if (!lines.length) lines.push(div('perch-tag-sync-diff', TEXT.confirmed));
    return row(c.title, lines);
  }

  /** Hide the banner and forget the last comparison. */
  function reset() {
    current = null;
    $('perchTagSyncBanner')?.classList.add('hidden');
  }

  /** Compare the folder with its perch and show the banner if anything changed.
   *  `isCurrent` says whether the dialog still shows this folder. */
  async function probe(rootPath, isCurrent) {
    reset();
    let res = null;
    try { res = await window.pywebview.api.compute_perch_diff(rootPath); } catch (e) { console.warn('[perch] compare failed', e); }
    if (!res?.ok || !isCurrent()) return;
    const { changes, favorites } = res;
    const favs = favorites.added + favorites.removed;
    if (!changes.length && !favs) return;
    current = { rootPath, isCurrent, changes, favorites };
    $('perchTagSyncTitle').textContent = favs ? TEXT.title
      : T.n(changes.length, '{n} scene has tag changes since you published', '{n} scenes have tag changes since you published');
    $('perchTagSyncBanner').classList.remove('hidden');
  }

  function openPreview() {
    if (!current) return;
    const rows = current.changes.map(sceneRow);
    const favs = favoritesText(current.favorites);
    if (favs) rows.unshift(row(TEXT.favorites, [div('perch-tag-sync-diff', favs)]));
    $('perchTagSyncList').replaceChildren(...rows);
    const btn = $('perchTagSyncConfirmBtn');
    btn.disabled = false;
    btn.textContent = TEXT.sync;
    if (!$('perchTagSyncDlg').open) $('perchTagSyncDlg').showModal();
  }

  function resultText(res) {
    const f = res.favorites;
    const parts = [res.updated || f.added + f.removed ? TEXT.done : TEXT.upToDate];
    if (res.skipped.length) {
      parts.push(T.n(res.skipped.length, '{n} scene not on the perch was skipped.', '{n} scenes not on the perch were skipped.'));
    }
    if (f.failed) {
      parts.push(T.n(f.failed, '{n} favorite could not be synced. Try again.', '{n} favorites could not be synced. Try again.'));
    }
    return parts.join(' ');
  }

  async function sync() {
    if (!current) return;
    const { rootPath, isCurrent } = current;
    const btn = $('perchTagSyncConfirmBtn');
    btn.disabled = true;
    btn.textContent = TEXT.syncing;
    let res = null;
    try { res = await window.pywebview.api.sync_perch(rootPath); }
    catch (e) { res = { ok: false, error: e?.message || String(e) }; }
    if (!res?.ok) {
      const code = res?.error || 'unknown';
      showToast(ERRORS[code] || T('Sync failed: {error}', { error: code }), 5500);
      btn.disabled = false;
      btn.textContent = TEXT.retry;
      return;
    }
    $('perchTagSyncDlg').close();
    showToast(resultText(res), 4500);
    if (isCurrent()) await probe(rootPath, isCurrent);
  }

  function wire() {
    const close = () => $('perchTagSyncDlg').close();
    $('perchTagSyncBtn').addEventListener('click', openPreview);
    $('perchTagSyncDlgClose').addEventListener('click', close);
    $('perchTagSyncCancelBtn').addEventListener('click', close);
    $('perchTagSyncConfirmBtn').addEventListener('click', sync);
  }

  window.KestrelPerchSync = { reset, probe, wire };
})();
