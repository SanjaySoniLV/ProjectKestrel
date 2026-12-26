// Help after repeated graphics-driver crashes (Windows).
//
// A graphics driver that crashes takes Kestrel down with it, so the app can't
// switch to the CPU on its own. The Python side records each such crash from
// the Windows event log on the next launch (gpu_crash_watch.py). Once there
// have been two in a month, the startup recovery step shows this dialog
// instead of the usual "send a crash report?" question: use the CPU, open the
// troubleshooting guide, or keep using the GPU.
(function () {
  'use strict';

  const GUIDE_URL = 'https://projectkestrel.org/docs/gpu-crashes/';
  const GPU_SETTING = 'analysis_use_gpu';
  const VENDORS = { intel: 'Intel', nvidia: 'NVIDIA', amd: 'AMD', qualcomm: 'Qualcomm' };

  function api() { return window.pywebview && window.pywebview.api; }

  function gpuOn() { return typeof getSetting !== 'function' || getSetting(GPU_SETTING) !== false; }

  function turnOffGpu() {
    if (typeof mergeSetting === 'function') mergeSetting(GPU_SETTING, false);
    const sw = document.getElementById('analyzeUseGpu');
    if (sw) { sw.checked = false; sw.dispatchEvent(new Event('change', { bubbles: true })); }
  }

  function openGuide() {
    try { api().open_url(GUIDE_URL); } catch (e) { console.warn('[gpu-crash] could not open the guide', e); }
  }

  /**
   * Show the dialog if the last launches ended in repeated graphics-driver
   * crashes. Resolves true when it was shown, so the caller skips the generic
   * crash-report question.
   */
  async function maybeShow() {
    const a = api();
    if (!a || typeof a.get_gpu_crash_notice !== 'function' || !gpuOn()) return false;
    let res;
    try { res = await a.get_gpu_crash_notice(); } catch (e) {
      console.warn('[gpu-crash] notice check failed', e);
      return false;
    }
    const notice = res && res.success && res.notice;
    if (!notice) return false;

    const choice = await KestrelDialog.choose('gpuDriverCrashes', {
      count: notice.count,
      vendor: VENDORS[notice.vendor] || T('graphics'),
    });
    // Escape counts as "keep": the question comes back after the next crash.
    const answer = choice || 'keep';
    if (answer === 'cpu') {
      turnOffGpu();
      showToast(T('Analysis now uses the CPU. You can turn the GPU back on under All settings in the Analyze window.'), 6000);
    } else if (answer === 'guide') {
      openGuide();
    }
    try { await a.answer_gpu_crash_notice(notice.latest, answer); } catch (e) {
      console.warn('[gpu-crash] could not save the answer', e);
    }
    return true;
  }

  window.KestrelGpuCrashHelp = { maybeShow, GUIDE_URL };
})();
