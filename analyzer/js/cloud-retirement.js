// Cloud Compute's last day is January 31, 2027. Until then its card and account
// section carry a note; afterwards the app offers only local analysis. Results of
// jobs that already ran stay downloadable from the account panel.
(function () {
  'use strict';

  // Midnight after the last day, in the user's own time zone.
  const CLOSES_AT = new Date(2027, 1, 1);

  const TEXT = {
    note: () => T('Cloud Compute closes after January 31, 2027. Please use any images you have left by then.'),
    closed: () => T('Cloud Compute has closed. Kestrel will analyze these photos on your computer instead. Press the button again to start.'),
  };

  const $ = (id) => document.getElementById(id);

  function isOver(now) {
    return (now || new Date()) >= CLOSES_AT;
  }

  // The panel reopens and refreshes, so the note is added once and its text
  // refreshed in case the language changed.
  function showNote(parent, before) {
    if (!parent) return;
    let note = parent.querySelector('.cloud-retire-note');
    if (!note) {
      note = document.createElement('div');
      note.className = 'cloud-retire-note';
      parent.insertBefore(note, before || null);
    }
    note.textContent = TEXT.note();
  }

  /** Analyze dialog, on open. Returns true when Cloud Compute is over. */
  function applyToAnalyze(now) {
    const over = isOver(now);
    const row = $('analyzeDlgDestinationRow');
    // With one place left to run, there is nothing to choose.
    if (row) row.parentElement.classList.toggle('hidden', over);
    if (!over) showNote($('analyzeDestCloud'), $('cloudDestActions'));
    return over;
  }

  /** Start pressed with Cloud selected. Returns true when it must not start:
   *  the dialog can stay open past the closing time. */
  function blockStart(now) {
    if (!applyToAnalyze(now)) return false;
    showToast(TEXT.closed(), 7000);
    return true;
  }

  /** Account panel. actionableJobs: jobs with results still to download. */
  function applyToAccount(actionableJobs, now) {
    const over = isOver(now);
    const col = document.querySelector('.account-col--cc');
    if (!col) return;
    const usage = col.querySelector('.account-usage-card');
    col.classList.toggle('hidden', over && !actionableJobs);
    if (usage) usage.classList.toggle('hidden', over);
    if (!over) showNote(usage, usage && usage.firstChild);
  }

  window.KestrelCloudRetirement = { isOver, applyToAnalyze, blockStart, applyToAccount };
})();
