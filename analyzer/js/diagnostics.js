// Advanced diagnostics (advanced_diagnostics.py does the work; this file is the UI):
//   * a card in Settings > Performance that runs them and lists each step's result
//   * the bug report's "Run advanced diagnostics and include the report" switch,
//     which runs them before the report is sent (feedback-donate.js calls runForReport).
(function () {
  'use strict';

  // Static markup (no untrusted text). It lives here rather than in
  // visualizer.html, which is over the size limit and may not grow.
  const CARD_HTML = `<div id="diagSection" class="settings-card">
      <div class="k-row">
        <div data-i18n class="k-row-label">Advanced diagnostics
          <span data-i18n class="k-row-hint">Analyzes a sample photo that comes with Kestrel on this computer's CPU and GPU, and compares every step with the result it should give. Takes a minute or two. Nothing is sent unless you send it in a bug report.</span></div>
      </div>
      <div class="settings-eg-status" id="diagStatus" role="status"></div>
      <ul class="diag-results hidden" id="diagResults"></ul>
      <div class="settings-eg-actions">
        <button data-i18n id="diagRunBtn" type="button" class="k-btn--sm">Run advanced diagnostics</button>
        <button data-i18n id="diagCancelBtn" type="button" class="k-btn--quiet k-btn--sm hidden">Cancel</button>
        <button data-i18n id="diagReportBtn" type="button" class="k-btn--quiet k-btn--sm hidden">Send in a bug report</button>
      </div>
      <div class="hidden" id="diagGpuOff">
        <div data-i18n class="k-row-hint">The GPU gave wrong results while the CPU got every step right. Kestrel will analyze correctly if it uses only the CPU here, which is slower.</div>
        <div class="settings-eg-actions">
          <button data-i18n id="diagGpuOffBtn" type="button" class="k-btn--sm">Turn off the GPU for analysis</button>
        </div>
      </div>
    </div>`;
  const FEEDBACK_ROW_HTML = `<div class="k-row">
      <label data-i18n class="k-row-label" for="feedbackIncludeDiagnostics">Run advanced diagnostics and include the report
        <span data-i18n class="k-row-hint">Analyzes a sample photo on your CPU and GPU first (a minute or two), then adds the results, your analysis settings and logs.</span></label>
      <input type="checkbox" class="k-switch" id="feedbackIncludeDiagnostics" />
    </div>`;

  const STATUS = () => ({ ok: T('OK'), differs: T('Differs'), failed: T('Failed'), skipped: T('Skipped') });
  const STEPS = () => ({
    'Analyse the photo': T('Analyze the photo'),
    'Read the photo': T('Read the photo'),
    'Find subjects': T('Find subjects'),
    'Is it an animal?': T('Is it an animal?'),
    'Name the species': T('Name the species'),
    'Outline the subject': T('Outline the subject'),
    'Score sharpness': T('Score sharpness'),
    'Head and occlusion': T('Head and occlusion'),
    'Smart search': T('Smart search'),
    'GPU analysis': T('GPU analysis'),
    'Reference files': T('Reference files'),
  });
  const VERDICT = () => ({
    ok: T('Every step matched the expected result.'),
    differs: T('Some steps gave slightly different results. Send the report if Kestrel isn\'t working as expected.'),
    failed: T('Some steps failed. Sending the report in a bug report will help find out why.'),
  });
  const POLL_MS = 700;
  const GPU_SETTING = 'analysis_use_gpu';

  /**
   * True when a GPU step failed while every CPU step passed: the GPU (or its
   * driver) gives wrong answers, often with no error during analysis, and the
   * CPU is a safe fallback. Not offered when the CPU fails too, since then
   * turning off the GPU would not help.
   */
  function gpuOnlyFailure(checks) {
    const cpu = (checks || []).filter(c => c.device === 'CPU');
    return cpu.length > 0 && !cpu.some(c => c.status === 'failed')
      && (checks || []).some(c => c.device === 'GPU' && c.status === 'failed');
  }

  function _gpuOn() { return typeof getSetting !== 'function' || getSetting(GPU_SETTING) !== false; }

  function _showGpuOff(st) {
    const box = $('diagGpuOff');
    if (box) box.classList.toggle('hidden', !(gpuOnlyFailure(st.checks) && _gpuOn()));
  }

  function _turnOffGpu() {
    if (typeof mergeSetting === 'function') mergeSetting(GPU_SETTING, false);
    const sw = $('analyzeUseGpu');
    if (sw) { sw.checked = false; sw.dispatchEvent(new Event('change', { bubbles: true })); }
    $('diagGpuOff')?.classList.add('hidden');
    $('diagStatus').textContent = T('The GPU is off for analysis. You can turn it back on in Analyze folders.');
  }

  const api = () => window.pywebview?.api;
  const $ = id => document.getElementById(id);
  let _reuseReport = false;
  let _reportRun = false; // a run the bug report started (closing the dialog cancels it)

  function _insert(anchor, html, where) {
    if (!anchor) return;
    const tpl = document.createElement('template');
    tpl.innerHTML = html;
    const nodes = Array.from(tpl.content.children);
    anchor[where](...nodes);
    if (typeof T === 'function' && T.apply) nodes.forEach(n => T.apply(n));
  }

  function _renderResults(status) {
    const list = $('diagResults');
    list.replaceChildren();
    for (const c of status.checks || []) {
      const li = document.createElement('li');
      li.className = `diag-result diag-result--${c.status}`;
      const pill = document.createElement('span');
      pill.className = 'k-pill diag-pill';
      pill.textContent = STATUS()[c.status] || c.status;
      const what = document.createElement('span');
      what.className = 'diag-what';
      const label = [STEPS()[c.step] || c.step, c.model, c.device, c.detector].filter(Boolean).join(' · ');
      what.textContent = label;
      const detail = document.createElement('div');
      detail.className = 'diag-detail';
      detail.textContent = c.detail || '';
      li.append(pill, what, detail);
      list.appendChild(li);
    }
    list.classList.toggle('hidden', !list.children.length);
  }

  function _startError(res) {
    if (res?.error === 'analysis_running') return T('Diagnostics can\'t run while an analysis is running. Try again when it finishes.');
    return T('Could not start diagnostics: {error}', { error: res?.error || T('the desktop app is not available') });
  }

  /** Start a run (unless one is running) and poll it; onProgress gets each status. Resolves to the final status. */
  async function _run(onProgress) {
    const res = await api()?.start_advanced_diagnostics?.();
    if (!res || res.success === false) return { startError: _startError(res) };
    for (;;) {
      const st = await api().get_advanced_diagnostics_status();
      onProgress(st);
      if (!st.running) return st;
      await new Promise(r => setTimeout(r, POLL_MS));
    }
  }

  function _progressText(st) {
    const pct = Math.round((st.progress || 0) * 100);
    return T('Running diagnostics… {pct}%', { pct });
  }

  async function runFromSettings() {
    const runBtn = $('diagRunBtn'), cancelBtn = $('diagCancelBtn'), reportBtn = $('diagReportBtn');
    runBtn.disabled = true;
    cancelBtn.classList.remove('hidden');
    reportBtn.classList.add('hidden');
    $('diagGpuOff')?.classList.add('hidden');
    $('diagResults').classList.add('hidden');
    try {
      const st = await _run(s => { $('diagStatus').textContent = _progressText(s); });
      if (st.startError) { $('diagStatus').textContent = st.startError; return; }
      if (st.error) { $('diagStatus').textContent = T('Diagnostics stopped with an error: {error}', { error: st.error }); }
      else if (st.cancelled) { $('diagStatus').textContent = T('Diagnostics cancelled.'); }
      else { $('diagStatus').textContent = VERDICT()[st.verdict] || ''; }
      _renderResults(st);
      reportBtn.classList.toggle('hidden', !st.attachable);
      if (!st.error && !st.cancelled) _showGpuOff(st);
    } finally {
      runBtn.disabled = false;
      cancelBtn.classList.add('hidden');
    }
  }

  /**
   * Called by the bug report before it sends. Returns false when diagnostics
   * could not start or were cancelled (the report is not sent), true otherwise: a run that ends
   * in an error is still reported, with the error in place of the results.
   */
  async function runForReport(setStatus) {
    if (_reuseReport && (await api()?.get_advanced_diagnostics_status?.())?.attachable) return true;
    _reportRun = true;
    try {
      const st = await _run(s => setStatus(_progressText(s)));
      if (st.startError) { setStatus(st.startError); return false; }
      return !st.cancelled && $('feedbackDlg')?.open;
    } finally {
      _reportRun = false;
    }
  }

  function _openReport() {
    if (typeof window.openFeedbackWithPrefill !== 'function') return;
    window.openFeedbackWithPrefill('bug', '', true, { logsOnly: true });
    $('feedbackIncludeDiagnostics').checked = true;
    _reuseReport = true;
    try { $('settingsDlg').close(); } catch (_) { /* already closed */ }
  }

  _insert($('egSection'), CARD_HTML, 'after');
  _insert($('feedbackIncludeLogs')?.closest('.k-row'), FEEDBACK_ROW_HTML, 'after');
  $('diagRunBtn')?.addEventListener('click', runFromSettings);
  $('diagCancelBtn')?.addEventListener('click', () => api()?.cancel_advanced_diagnostics?.());
  $('diagReportBtn')?.addEventListener('click', _openReport);
  $('diagGpuOffBtn')?.addEventListener('click', _turnOffGpu);
  // A fresh run is needed once the user changes the switch themselves.
  $('feedbackIncludeDiagnostics')?.addEventListener('change', () => { _reuseReport = false; });
  // Covers Cancel and Escape. A run started from Settings is left alone.
  $('feedbackDlg')?.addEventListener('close', () => {
    if (_reportRun) api()?.cancel_advanced_diagnostics?.();
  });

  window.KestrelDiagnostics = {
    runForReport,
    gpuOnlyFailure,
    reset() { _reuseReport = false; const box = $('feedbackIncludeDiagnostics'); if (box) box.checked = false; },
    wanted() { return !!$('feedbackIncludeDiagnostics')?.checked; },
  };
})();
