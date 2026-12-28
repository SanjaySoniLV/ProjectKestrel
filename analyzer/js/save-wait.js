// Finishes saving before something reads a folder's files from disk (the Perch
// dialog). With auto-save on, edits wait up to two seconds for their save, so
// this saves at once and says so instead of asking what to do with them.
//
// Exposes window.KestrelSave.
(function () {
  'use strict';

  const SHOW_AFTER_MS = 250;   // a quick save doesn't flash a dialog
  const MAX_SAVES = 2;         // the second picks up an edit made during the first

  function _openWaiting() {
    const dlg = document.createElement('dialog');
    dlg.className = 'kdlg kdlg--sm kdlg--flex';
    dlg.addEventListener('cancel', (e) => e.preventDefault());   // Escape: the save still runs
    const body = document.createElement('div');
    body.className = 'kdlg-body';
    body.setAttribute('role', 'status');
    body.textContent = T('Saving… please wait.');
    dlg.append(body);
    document.body.append(dlg);
    dlg.showModal();
    return dlg;
  }

  async function _saveAndWait() {
    let dlg = null;
    const timer = setTimeout(() => { dlg = _openWaiting(); }, SHOW_AFTER_MS);
    try {
      for (let i = 0; i < MAX_SAVES && dirty; i++) await saveCsv();
    } finally {
      clearTimeout(timer);
      if (dlg) { dlg.close(); dlg.remove(); }
    }
  }

  /** Save pending edits, asking first only when auto-save is off. False when the
   *  person cancels or the save fails, so the caller should not go on. */
  async function finish() {
    if (!dirty) return true;
    if (!getSetting('auto_save_enabled', true)) {
      const choice = await showCullingAssistantPrompt();
      if (choice !== 'save') return choice === 'dontsave';
    }
    await _saveAndWait();
    if (dirty) showToast(T('Kestrel could not save your changes. Please try again.'), 6000);
    return !dirty;
  }

  window.KestrelSave = { finish };
})();
