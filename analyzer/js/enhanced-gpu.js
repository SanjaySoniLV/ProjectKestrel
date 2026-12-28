// Enhanced GPU performance (opt-in vendor GPU acceleration through Windows ML).
//
// Two surfaces, both driven by the Python side (api_bridge.enhanced_gpu_*, queue status `gpu_mode`):
//  1. Settings: setup / cancel / on-off, and a status block that says whether setup worked, how much
//     faster each model was when it was checked, what this session is using right now, and what fell back.
//  2. The "what is analysis running on" strip in the analysis queue panel and the Live Analysis dialog:
//     enhanced GPU, standard GPU (DirectML), CPU, or fell back to CPU (restart + report a problem).
(function () {
  'use strict';

  let pollTimer = null;
  let wasRunning = false;
  let lastStatus = null;

  function api() { return window.pywebview && window.pywebview.api; }
  function el(id) { return document.getElementById(id); }
  function sentence(t) { t = String(t || '').trim(); return t && !/[.!?]$/.test(t) ? t + '.' : t; }

  // ── Report a problem ──
  // The GPU details go into the log the report attaches; the text box starts empty, so the person
  // can add what they saw or send it as it is. If the details could not be logged, a short line
  // in the box says what the report is about.
  async function reportProblem(setupFailed) {
    let logged = false;
    try {
      const r = await api().log_gpu_report(!!setupFailed);
      logged = !!(r && r.success);
    } catch (_) { /* the short line below says what the report is about */ }
    if (window.openFeedbackWithPrefill) {
      window.openFeedbackWithPrefill('bug', logged ? '' : T('GPU mode problem.'), true, { logsOnly: true });
    }
  }

  // ── Live strip (queue panel + Live Analysis dialog) ──
  const STRIP_CLASS = {
    enhanced: 'enhanced', enhanced_partial: 'warn', standard: 'standard',
    cpu_selected: 'cpu', component_cpu: 'bad', cpu_fallback: 'bad', gpu_lost: 'bad',
  };

  window.egRenderGpuMode = function (mode) {
    document.querySelectorAll('[data-gpu-mode-strip]').forEach((strip) => {
      if (!mode || !mode.mode) { strip.classList.add('hidden'); return; }
      strip.className = 'gpu-mode-strip gpu-mode-strip--' + (STRIP_CLASS[mode.mode] || 'standard');
      strip.querySelector('.gms-label').textContent = mode.label || '';
      let detail = mode.detail || '';
      if (mode.needs_restart && !/restart/i.test(detail)) detail += ' ' + T('Restart Kestrel to use the GPU again.');
      strip.querySelector('.gms-detail').textContent = detail;
      const btn = strip.querySelector('.gms-report');
      if (btn) {
        btn.classList.toggle('hidden', !mode.report);
        if (!btn.dataset.wired) { btn.dataset.wired = '1'; btn.addEventListener('click', () => reportProblem(false)); }
      }
    });
  };

  // ── Settings status ──
  // Plain language only: no model, provider or DirectML names and no speed multipliers here. Those
  // details are in the analysis log and in the bug report text.
  function setupLine(st) {
    if (!st.available) return T('Not available: {reason}', { reason: sentence(st.unavailable_reason) });
    if (st.disabled) return T('Switched off automatically after problems were detected. Standard GPU acceleration is used. You can run setup again.');
    if (st.set_up) {
      const on = st.enabled ? T('Set up and on') : T('Set up, but turned off');
      return on + ' \u2014 ' + (st.ep_label || T('vendor acceleration')) + (st.measured ? '' : ' ' + T('(not yet tested on this kind of GPU)')) + '.';
    }
    return null;
  }

  function speedLine(st) {
    const models = Object.keys(st.models || {}).map((k) => st.models[k]);
    if (!models.length) return '';
    const on = models.filter((m) => m.enabled).length;
    if (!on) return T('Setup found no speed-up on this computer, so standard GPU acceleration is used.');
    return on === models.length
      ? T('Setup confirmed that Enhanced GPU Performance speeds up analysis on this computer.')
      : T('Setup confirmed a speed-up for part of the analysis; the rest uses standard GPU acceleration.');
  }

  function runtimeLine(st) {
    const rt = st.runtime || {};
    const out = [];
    if ((rt.cpu_components || []).length) {
      out.push(T('Part of the GPU stopped responding, so some analysis steps now run on the CPU (slower). Restart Kestrel to restore full speed.'));
    }
    if ((rt.on_vendor || []).length) out.push(T('In use now.'));
    else if (st.set_up && st.enabled && !st.disabled) out.push(T('Not used yet this session (it starts with the next analysis).'));
    if ((rt.fallbacks || []).length) out.push(T('Some steps switched to standard GPU acceleration after a problem.'));
    return out.join('\n');
  }

  function render(st) {
    lastStatus = st;
    const section = el('egSection');
    if (!section) return;
    if (!st || st.available === undefined) { section.classList.add('hidden'); return; }
    // macOS (and anything that is not Windows) never sees this setting.
    if (!st.available && /only available on windows/i.test(st.unavailable_reason || '')) {
      section.classList.add('hidden');
      return;
    }
    section.classList.remove('hidden');
    const job = st.job || {};
    const running = !!job.running;
    const box = el('settingsEnhancedGpu');
    const setup = el('egSetupBtn');

    box.disabled = !st.available || !st.set_up || st.disabled || running;
    box.checked = !!st.enabled && st.set_up && !st.disabled;
    setup.disabled = !st.available || running;
    setup.textContent = st.set_up ? T('Run setup again') : T('Set up enhanced GPU performance');
    el('egCancelBtn').classList.toggle('hidden', !running);

    const lines = [];
    const head = setupLine(st);
    if (running) lines.push(job.message || T('Working…'));
    else if (head) {
      lines.push(head);
      const sp = speedLine(st);
      if (sp) lines.push(sp);
      const rt = runtimeLine(st);
      if (rt) lines.push(rt);
      if (st.stale) lines.push(T('Kestrel or its GPU software was updated since the last check; run setup again to refresh it.'));
      if (st.finished) lines.push(T('Checked {time}.', { time: new Date(st.finished * 1000).toLocaleString() }));
    } else {
      const why = (job.result && !job.result.ok && job.result.reason) || st.reason;
      if (st.no_provider) lines.push(T('Windows does not offer enhanced GPU software for this computer. Standard GPU acceleration is used.'));
      else if (/cancel/i.test(why || '')) lines.push(T('Setup was cancelled. Standard GPU acceleration is used.'));
      else if (why) lines.push(T('Setup did not finish. Standard GPU acceleration is used.'));
      else lines.push(T('Not set up. Standard GPU acceleration is used.'));
    }
    el('egStatus').textContent = lines.join('\n');

    // A problem report is offered after a setup run that failed, and whenever a model fell back at runtime.
    // Windows offering no package for this GPU is an expected result, not a failure.
    const failed = !running && wasRunning && job.result && !job.result.ok && !/cancelled/i.test(job.result.reason || '')
      && !job.result.no_provider && st.available;
    if (failed) el('egReportRow').classList.remove('hidden');
    if (running) el('egReportRow').classList.add('hidden');
    const rtNow = st.runtime || {};
    const hadFallback = (rtNow.fallbacks || []).length > 0 || (rtNow.cpu_components || []).length > 0 || st.disabled;
    el('egReportNowBtn').classList.toggle('hidden', !hadFallback || running);
    wasRunning = running;
  }

  async function refresh() {
    if (!api() || !api().enhanced_gpu_status) return;
    try {
      const res = await api().enhanced_gpu_status();
      render(res && res.success ? res.status : null);
      const running = !!(res && res.status && res.status.job && res.status.job.running);
      if (running && !pollTimer) pollTimer = setInterval(refresh, 800);
      if (!running && pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    } catch (_) { /* leave the section as it was */ }
  }
  window.egRefreshSettings = refresh;

  async function startSetup() {
    if (!api()) return;
    el('egReportRow').classList.add('hidden');
    wasRunning = true;
    const r = await api().enhanced_gpu_start_setup();
    if (!r || !r.success) { el('egStatus').textContent = (r && r.error) || T('Could not start setup.'); wasRunning = false; return; }
    refresh();
  }

  document.addEventListener('DOMContentLoaded', () => {
    const setup = el('egSetupBtn');
    if (!setup) return;
    setup.addEventListener('click', startSetup);
    el('egCancelBtn').addEventListener('click', () => api() && api().enhanced_gpu_cancel_setup());
    el('egReportBtn').addEventListener('click', () => { el('egReportRow').classList.add('hidden'); reportProblem(true); });
    el('egReportNowBtn').addEventListener('click', () => reportProblem(!(lastStatus && lastStatus.set_up)));
    el('egReportDismiss').addEventListener('click', () => el('egReportRow').classList.add('hidden'));
    el('settingsEnhancedGpu').addEventListener('change', async (e) => {
      if (api()) { await api().enhanced_gpu_set_enabled(!!e.target.checked); refresh(); }
    });
  });

  // One notice per launch when a working setup is stale. A setup the user never
  // turned on stays quiet. The click opens Settings on this section.
  let stalePromptStarted = false;

  function openEnhancedGpuSettings() {
    if (typeof showSettings !== 'function') return;
    const pending = showSettings('performance');
    const focusSection = () => {
      const section = el('egSection');
      if (section && section.scrollIntoView) section.scrollIntoView({ block: 'nearest' });
    };
    if (pending && typeof pending.then === 'function') pending.then(focusSection, focusSection);
    else focusSection();
  }

  async function promptIfSetupStale() {
    if (stalePromptStarted || !api() || !api().enhanced_gpu_status) return;
    stalePromptStarted = true;
    let res = null;
    try {
      res = await api().enhanced_gpu_status();
    } catch (_) {
      return;
    }
    const st = res && res.success ? res.status : null;
    if (!st || !st.enabled || !st.set_up || !st.stale) return;
    if (typeof showToast !== 'function') return;
    showToast(
      T('Enhanced GPU performance is out of date. Run setup again to refresh it.'),
      10000,
      openEnhancedGpuSettings
    );
  }

  function scheduleStalePrompt() {
    const run = () => {
      if (api() && api().enhanced_gpu_status) promptIfSetupStale();
      else window.addEventListener('pywebviewready', () => { promptIfSetupStale(); }, { once: true });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run, { once: true });
    else run();
  }

  scheduleStalePrompt();
})();
