// Settings > "Shared bird crops": lets people who shared crops with an earlier
// release see the list and have it deleted. Hidden for everyone else.
(function () {
  'use strict';

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  async function readShared() {
    try {
      const r = await window.pywebview?.api?.get_quality_feedback_log?.();
      return { entries: (r && Array.isArray(r.entries)) ? r.entries : [], shared: !!(r && r.shared) };
    } catch (e) {
      console.warn('[shared crops] could not read the list:', e);
      return { entries: [], shared: false };
    }
  }

  /** Show the Settings row only when this computer has shared something. */
  async function refreshRow() {
    const row = document.getElementById('settingsQfRow');
    if (row) row.classList.toggle('hidden', !(await readShared()).shared);
  }

  async function showLog() {
    const list = document.getElementById('qfLogList');
    const rows = (await readShared()).entries.map((en) => {
      const row = el('div', 'qf-log-row');
      const sp = Array.isArray(en.species) && en.species.length ? en.species.join(', ') : T('Unknown species');
      row.append(
        el('span', 'qf-log-time', String(en.time || '').replace('T', ' ').replace('Z', ' UTC')),
        el('span', 'qf-log-what', T('{sp} · {value} crops', { sp, value: en.n || '?' })));
      return row;
    });
    list.replaceChildren(...rows);
    document.getElementById('qfLogDlg').showModal();
  }

  async function forget() {
    if (!(await KestrelDialog.confirm('qualityFeedbackForget'))) return;
    let ok = false;
    try {
      const r = await window.pywebview?.api?.forget_quality_feedback?.();
      ok = !!(r && r.success);
      if (ok) showToast(T.n(r.deleted || 0, 'Shared feedback deleted ({n} submission).', 'Shared feedback deleted ({n} submissions).'), 4000);
    } catch (e) {
      console.warn('[shared crops] delete failed:', e);
    }
    if (!ok) showToast(T('Couldn’t delete shared feedback. Try again later.'), 5000);
    void refreshRow();
  }

  const onClick = (id, fn) => document.getElementById(id)?.addEventListener('click', (e) => { e.preventDefault(); void fn(); });
  onClick('settingsQfViewLog', showLog);
  onClick('settingsQfForget', forget);
  onClick('qfLogClose', () => document.getElementById('qfLogDlg').close());

  window.KestrelSharedCrops = { refreshRow };
})();
