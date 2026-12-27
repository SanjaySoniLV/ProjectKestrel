    // ─── Feedback dialog ──────────────────────────────────────────────────────

    /** Resolve the current account display label (e.g. "Jane Doe" / "@jane"),
     *  falling back to "my account" when no specific handle is available. The
     *  startup auth hydration already paints this into #accountBtnLabel. */
    function _feedbackAccountLabel() {
      const labelEl = document.getElementById('accountBtnLabel');
      const txt = (labelEl?.textContent || '').trim();
      // #accountBtnLabel doubles as the signed-out "Sign In" affordance, so
      // ignore those sentinel values.
      if (txt && !/^sign\s*in$/i.test(txt) && txt.toLowerCase() !== 'signed in') {
        return txt;
      }
      return 'my account';
    }

    /** Sync the "Send as …" checkbox + send-button label to the current
     *  sign-in state. The checkbox is disabled (and forced off) when signed
     *  out — you can't report as an account you aren't. */
    function _syncFeedbackSendAs() {
      const cb = document.getElementById('feedbackSendAsUser');
      const cbLabel = document.getElementById('feedbackSendAsUserLabel');
      const sendBtn = document.getElementById('feedbackSend');
      const accountBtn = document.getElementById('accountBtn');
      const signedIn = !!_perchToken || !!accountBtn?.classList.contains('signed-in');
      const who = _feedbackAccountLabel();
      if (cbLabel) cbLabel.textContent = signedIn ? T('Send as {who}', { who: who }) : T('Send as my account');
      if (cb) {
        cb.disabled = !signedIn;
        if (!signedIn) cb.checked = false;
      }
      if (sendBtn) {
        sendBtn.textContent = (signedIn && cb?.checked) ? T('Send as {who}', { who: who }) : T('Send anonymously');
      }
      document.getElementById('feedbackContactNote').hidden = !!(signedIn && cb?.checked);
      const hint = document.getElementById('feedbackSignInHint');
      if (hint) {
        if (!signedIn) {
          hint.textContent = T('Sign in first. Sent from your account, we can follow up with you and keep your logs and screenshot with your report.');
        } else {
          hint.textContent = T('So we can follow up with you and keep your logs and screenshot with your report.');
        }
      }
    }

    /** Normalise what the user typed in the case-reference box to "K-<digits>".
     *  Returns '' for an empty box and null for something that isn't a
     *  reference. The backend applies the same rule. */
    function _normalizeFeedbackCaseRef(raw) {
      const text = String(raw || '').replace(/\s+/g, '');
      if (!text) return '';
      const m = /^K?-?(\d{1,9})$/i.exec(text);
      return m ? `K-${parseInt(m[1], 10)}` : null;
    }

    // Must match MAX_SCREENSHOT_BYTES in support_client.py.
    const _FEEDBACK_MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024;

    const FEEDBACK_PLACEHOLDERS = {
      bug: T('What happened, and what did you expect? Steps to make it happen again help a lot.'),
      suggestion: T('What would you like Kestrel to do?'),
      liked: T('What do you like? It helps to know what to keep.'),
      general: T('What would you like to tell us?'),
      translation: T('Which text is wrong or unclear, and what should it say? A screenshot helps.'),
      story: T('What do you photograph, and how does Kestrel fit in? Add your first name if you’d like it shown with your story.'),
    };
    let _feedbackScreen = '';
    // Set when a diagnostics button (GPU mode, advanced diagnostics) opened the dialog: the detail
    // is in the attached log, so the report may go without words.
    let _feedbackLogsOnly = false;

    /** True when the report can't be sent yet because it needs a description. */
    function _feedbackNeedsDescription(desc, type, logsAttached) {
      if (desc) return false;
      return !(_feedbackLogsOnly && type === 'bug' && logsAttached);
    }

    /** Where the user was when they opened Feedback: the top open dialog, or the main mode. */
    function _currentScreen() {
      const open = [...document.querySelectorAll('dialog[open]')].filter(d => d.id !== 'feedbackDlg');
      if (open.length) return open[open.length - 1].id || 'dialog';
      if (document.body.classList.contains('cull-mode-on')) return 'cull mode';
      return 'library';
    }

    /** Types the server doesn't know go out as one it does, with a heading line in
     *  front: a translation report as a bug, a story as a general message. */
    function _feedbackPayloadText(type, desc, mayShare) {
      if (type === 'story') {
        return { type: 'general', description: `[Story · may share on website: ${mayShare ? 'yes' : 'no'}]\n\n${desc}` };
      }
      if (type !== 'translation') return { type, description: desc };
      const head = `[Translation problem · language: ${T.lang} · screen: ${_feedbackScreen}]`;
      return { type: 'bug', description: `${head}\n\n${desc}` };
    }

    /** Select a feedback type: the hidden #feedbackType input holds the value the send reads. */
    function _setFeedbackType(type, fromUser) {
      const sel = document.getElementById('feedbackType');
      sel.value = FEEDBACK_PLACEHOLDERS[type] ? type : 'general';
      document.querySelectorAll('#feedbackDlg [data-feedback-type]').forEach(b => {
        const on = b.dataset.feedbackType === sel.value;
        b.classList.toggle('on', on);
        b.setAttribute('aria-checked', on ? 'true' : 'false');
      });
      document.getElementById('feedbackDesc').placeholder = FEEDBACK_PLACEHOLDERS[sel.value];
      document.getElementById('feedbackShipsNote').hidden = sel.value !== 'suggestion';
      document.getElementById('feedbackContactNote').textContent = sel.value === 'suggestion'
        ? T('Without an email, I can’t reply or tell you when it ships.') : T('Without an email, I can’t reply.');
      document.getElementById('feedbackStoryShareRow').classList.toggle('hidden', sel.value !== 'story');
      if (fromUser) sel.dispatchEvent(new Event('change'));
    }
    document.querySelectorAll('#feedbackDlg [data-feedback-type]').forEach(b => {
      b.addEventListener('click', () => _setFeedbackType(b.dataset.feedbackType, true));
    });

    function openFeedbackDialog(type) {
      _feedbackScreen = _currentScreen();
      _feedbackLogsOnly = false;
      _setFeedbackType(type || 'general', false);
      document.getElementById('feedbackStoryShare').checked = false;
      document.getElementById('feedbackDesc').value = '';
      document.getElementById('feedbackContact').value = '';
      document.getElementById('feedbackCaseRef').value = '';
      document.getElementById('feedbackStatus').textContent = '';
      document.getElementById('feedbackIncludeLogs').checked = false;
      window.KestrelDiagnostics?.reset();
      document.getElementById('feedbackIncludeScreenshot').checked = false;
      document.getElementById('feedbackScreenshotFile').value = '';
      document.getElementById('feedbackSendAsUser').checked = false;
      const preview = document.getElementById('feedbackSsPreview');
      preview.src = ''; preview.style.display = 'none'; preview.dataset.b64 = '';
      _syncFeedbackSendAs();
      document.getElementById('feedbackDlg').showModal();
    }

    // Open the feedback dialog with a type, description and "include logs" already filled in.
    // opts.logsOnly: the report's detail is in the attached log, so it may be sent with no words.
    window.openFeedbackWithPrefill = function (type, description, includeLogs, opts) {
      openFeedbackDialog();
      _setFeedbackType(type || 'bug', false);
      _feedbackLogsOnly = !!(opts && opts.logsOnly);
      const descEl = document.getElementById('feedbackDesc');
      descEl.value = description || '';
      if (_feedbackLogsOnly) descEl.placeholder = T('Optional. The details are in the attached log. Add anything you noticed, or just send it.');
      document.getElementById('feedbackIncludeLogs').checked = !!includeLogs;
    };

    document.getElementById('feedbackSendAsUser').addEventListener('change', _syncFeedbackSendAs);

    // Logs go with bug reports by default.
    document.getElementById('feedbackType').addEventListener('change', function () {
      document.getElementById('feedbackIncludeLogs').checked = (this.value === 'bug');
    });

    // Screenshot file-picker wiring
    document.getElementById('feedbackIncludeScreenshot').addEventListener('change', function () {
      if (this.checked) {
        document.getElementById('feedbackScreenshotFile').click();
      } else {
        const preview = document.getElementById('feedbackSsPreview');
        preview.src = ''; preview.style.display = 'none'; preview.dataset.b64 = '';
        document.getElementById('feedbackScreenshotFile').value = '';
      }
    });
    document.getElementById('feedbackScreenshotFile').addEventListener('change', function () {
      const file = this.files[0];
      if (!file) { document.getElementById('feedbackIncludeScreenshot').checked = false; return; }
      if (file.size > _FEEDBACK_MAX_SCREENSHOT_BYTES) {
        document.getElementById('feedbackStatus').textContent = T('That image is over 10 MB. Please choose a smaller screenshot.');
        document.getElementById('feedbackIncludeScreenshot').checked = false;
        this.value = '';
        return;
      }
      const reader = new FileReader();
      reader.onload = (e) => {
        const b64 = (e.target.result || '').split(',')[1] || '';
        const preview = document.getElementById('feedbackSsPreview');
        preview.src = e.target.result;
        preview.style.display = 'block';
        preview.dataset.b64 = b64;
        document.getElementById('feedbackIncludeScreenshot').checked = true;
      };
      reader.readAsDataURL(file);
    });

    async function submitFeedback() {
      const desc = document.getElementById('feedbackDesc').value.trim();
      const logsAttached = document.getElementById('feedbackIncludeLogs').checked || !!window.KestrelDiagnostics?.wanted();
      if (_feedbackNeedsDescription(desc, document.getElementById('feedbackType').value, logsAttached)) {
        document.getElementById('feedbackStatus').textContent = T('Please tell us a little more first.');
        document.getElementById('feedbackDesc').focus();
        return;
      }
      const caseRef = _normalizeFeedbackCaseRef(document.getElementById('feedbackCaseRef').value);
      if (caseRef === null) {
        document.getElementById('feedbackStatus').textContent = T('Case references look like K-1042. Leave the box empty if you don\'t have one.');
        document.getElementById('feedbackCaseRef').focus();
        return;
      }
      const sendBtn = document.getElementById('feedbackSend');
      sendBtn.disabled = true;
      const diagnostics = !!window.KestrelDiagnostics?.wanted();
      if (diagnostics) {
        const setStatus = msg => { document.getElementById('feedbackStatus').textContent = msg; };
        if (!await window.KestrelDiagnostics.runForReport(setStatus)) { sendBtn.disabled = false; return; }
      }
      document.getElementById('feedbackStatus').textContent = T('Sending…');
      const chosenType = document.getElementById('feedbackType').value;
      const data = {
        ..._feedbackPayloadText(chosenType, desc, document.getElementById('feedbackStoryShare').checked),
        contact: document.getElementById('feedbackContact').value.trim(),
        case_ref: caseRef,
        include_logs: document.getElementById('feedbackIncludeLogs').checked || diagnostics,
        include_diagnostics: diagnostics,
        screenshot_b64: document.getElementById('feedbackSsPreview').dataset.b64 || '',
        send_as_user: document.getElementById('feedbackSendAsUser').checked
          && !document.getElementById('feedbackSendAsUser').disabled,
      };
      try {
        if (!window.pywebview?.api?.send_feedback) {
          throw new Error('Desktop API unavailable');
        }
        const result = await window.pywebview.api.send_feedback(data);
        if (result && result.success !== false) {
          window.KestrelAsks.noteAnswered(chosenType === 'story' ? 'story' : 'feedback');
          let msg = T('Sent. Thank you!');
          if (result.ref) msg += ' ' + T('Your case reference is {ref}.', { ref: result.ref });
          if (result.screenshot_dropped) msg += ' ' + T('The screenshot could not be attached (it must be a PNG, JPEG or WebP under 10 MB).');
          if (result.sent_anonymously) msg += ' ' + T('It was sent without your account, so we can’t reply to you through it. Add an email if you’d like a reply.');
          document.getElementById('feedbackStatus').textContent = msg;
          // Leave the dialog open longer when there is something to read.
          const delay = (result.ref || result.screenshot_dropped || result.sent_anonymously) ? 5000 : 1200;
          setTimeout(() => { try { document.getElementById('feedbackDlg').close(); } catch (_) { } }, delay);
        } else {
          document.getElementById('feedbackStatus').textContent = T('Could not send. Please try again later.');
        }
      } catch (e) {
        document.getElementById('feedbackStatus').textContent = T('Could not send: {error}', { error: e.message || e });
      } finally {
        sendBtn.disabled = false;
      }
    }

    document.getElementById('openFeedback').addEventListener('click', () => openFeedbackDialog());
    document.getElementById('feedbackCancel').addEventListener('click', () => document.getElementById('feedbackDlg').close());
    document.getElementById('feedbackSend').addEventListener('click', submitFeedback);

    // ─── Analytics Consent dialog ─────────────────────────────────────────────
    function showAnalyticsConsentDialog() {
      if (_analyticsConsentPending) return;
      if (getSetting('analytics_consent_shown', false)) return;
      _analyticsConsentPending = true;
      document.getElementById('analyticsConsentDlg').showModal();
    }

    function handleAnalyticsConsent(optedIn) {
      mergeSetting('analytics_opted_in', optedIn);
      mergeSetting('analytics_consent_shown', true);
      try { document.getElementById('analyticsConsentDlg').close(); } catch (_) { }
      _analyticsConsentPending = false;
    }

    document.getElementById('analyticsAccept').addEventListener('click', () => handleAnalyticsConsent(true));
    document.getElementById('analyticsDecline').addEventListener('click', () => handleAnalyticsConsent(false));

    // ─── Support ─────────────────────────────────────────────────────────────
    // The destination is resolved by the backend (api_bridge.get_support_url),
    // never hardcoded here: /support-me carries the donate option, /support has
    // no payment path at all. Apple's anti-steering rule exempts the US
    // storefront and no other, so the App Store build has to ask StoreKit before
    // it's allowed to link out. Don't reintroduce a literal donate URL.
    const SUPPORT_URL_FALLBACK = 'https://projectkestrel.org/support';
    const DONATE_THRESHOLD_KEY = 'kestrel-donate-thresholds-shown-v1';

    // Cache ONLY a confident (donate) result. The no-payment page is also the
    // fail-closed answer the backend returns while the App Store storefront is
    // still resolving right after launch — so caching it permanently (as an
    // earlier version did) would strand a US user on /support for the whole
    // session even though the storefront later resolves to USA. By locking in
    // only the positive answer and re-asking otherwise, the click path recovers
    // as soon as the storefront is ready. A genuinely non-US user simply
    // re-queries (cheap) and keeps getting /support.
    let _supportUrlSticky = null;   // set once we get a donate:true result
    let _supportUrlInflight = null; // dedupe concurrent lookups
    // The Mac App Store build: people paid for it, so it thanks them and never asks.
    let _paidBuild = false;

    /** Resolve this build's support URL. Fails closed to the no-payment page —
     *  a missing donate link costs a click, while a stray one on a non-US App
     *  Store build costs the listing. */
    function _ensureSupportUrl() {
      if (_supportUrlSticky) return Promise.resolve(_supportUrlSticky);
      if (_supportUrlInflight) return _supportUrlInflight;
      _supportUrlInflight = (async () => {
        try {
          if (hasPywebviewApi && window.pywebview?.api?.get_support_url) {
            const r = await window.pywebview.api.get_support_url();
            if (r?.success && r.url) {
              if (r.donate === true) {   // lock in only the positive answer
                _supportUrlSticky = r.url;
                document.getElementById('donateBtnLabel').textContent = T('Donate');
              } else _paidBuild = r.donate === false;
              return r.url;
            }
          }
        } catch (_) { }
        return SUPPORT_URL_FALLBACK;
      })();
      const p = _supportUrlInflight;
      p.finally(() => { if (_supportUrlInflight === p) _supportUrlInflight = null; });
      return p;
    }

    /** True once the backend has said this build may link to a donation page. */
    async function canShowDonate() {
      await _ensureSupportUrl();
      return !!_supportUrlSticky;
    }

    /** Open the support page. `from` says which button was used, so the website
     *  can tell which ask a donation came from; it says nothing about the person. */
    async function openSupportLink(from) {
      let url = await _ensureSupportUrl();
      if (_supportUrlSticky) {
        url += '?from=' + from;
        window.KestrelAsks.noteDonated();
      }
      if (hasPywebviewApi && window.pywebview?.api?.open_url) {
        window.pywebview.api.open_url(url);
      } else {
        try { window.open(url, '_blank', 'noopener,noreferrer'); } catch (_) { }
      }
    }

    function _loadDonateThresholdsShown() {
      // Load from persistent settings (saved to settings.json)
      return getSetting('kestrel_donate_thresholds_shown', []);
    }
    function _saveDonateThresholdsShown(arr) {
      // Save to both localStorage and backend settings (persists to settings.json)
      const existing = loadSettings();
      const settings = { ...existing, kestrel_donate_thresholds_shown: arr };
      saveSettings(settings);
      // Persist to backend (settings.json)
      if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
        try { window.pywebview.api.save_settings_data(settings); } catch (_) { }
      }
    }

    // Photos analyzed. The first pop-up waits until Kestrel has clearly been
    // useful, and the steps are wide enough that each one is worth celebrating.
    const DONATE_THRESHOLDS = [2500, 10000, 25000, 50000, 100000];
    const DONATE_STEP_AFTER = 100000;
    // A run smaller than this reads oddly as a headline ("just sorted 12
    // photos"), so the prompt falls back to the lifetime-only copy.
    const DONATE_RUN_COPY_MIN_FILES = 50;

    /** Largest milestone at or below totalFiles (0 when below the first). */
    function donateMilestoneFor(totalFiles) {
      const total = Number(totalFiles) || 0;
      const last = DONATE_THRESHOLDS[DONATE_THRESHOLDS.length - 1];
      if (total >= last) return last + Math.floor((total - last) / DONATE_STEP_AFTER) * DONATE_STEP_AFTER;
      for (let i = DONATE_THRESHOLDS.length - 1; i >= 0; i--) {
        if (total >= DONATE_THRESHOLDS[i]) return DONATE_THRESHOLDS[i];
      }
      return 0;
    }

    /** "This run" numbers from a finished queue item (queue_manager to_dict).
     *  Scenes are only reported when the run analysed the whole folder, so the
     *  photo and scene counts describe the same set of photos. */
    function donateRunFromQueueItem(item) {
      if (!item) return null;
      const files = Number(item.files_this_run) || 0;
      const total = Number(item.total) || 0;
      const scenes = Number(item.scene_total);
      return {
        filesThisRun: files,
        scenes: (files > 0 && files === total && scenes > 0) ? scenes : 0,
      };
    }

    /** Heading + subline for the milestone prompt. Pure, so it can be tested
     *  outside the app. run is null at startup (there is no "this run").
     *  With lifetime stats (photo-stats.js) the copy is about the photographer,
     *  not about Kestrel. */
    function buildDonatePromptCopy(milestone, run, stats) {
      const fmt = (n) => T.number(Number(n));
      const files = Number(run?.filesThisRun) || 0;
      if (stats && Number(stats.bird_photos) > 0) {
        // The stats block (KestrelStats.milestoneBlock) carries the rest.
        return { heading: T('You’ve taken more than {count} photos!', { count: fmt(milestone) }), subline: '' };
      }
      if (files >= DONATE_RUN_COPY_MIN_FILES) {
        const scenes = Number(run.scenes) || 0;
        const heading = scenes > 0
          ? T.n(scenes, 'Kestrel just sorted {photos} photos into {n} scene', 'Kestrel just sorted {photos} photos into {n} scenes', { photos: fmt(files) })
          : T('Kestrel just sorted {photos} photos', { photos: fmt(files) });
        return { heading, subline: T('That takes you past {count} photos organized with Kestrel.', { count: fmt(milestone) }) };
      }
      return { heading: T('You’ve organized over {fmt} photos with Kestrel!', { fmt: fmt(milestone) }), subline: '' };
    }

    /** The line under the stats, and whether the Donate button goes with it. */
    function donatePromptLine(paidBuild, canDonate, donatedRecently) {
      if (paidBuild) return { text: T('Thank you for buying Kestrel. Your purchase helps keep it going.'), donate: false };
      if (canDonate && !donatedRecently) return { text: T('Kestrel is my passion project, and donations keep it free.'), donate: true };
      return { text: T('Kestrel is my passion project. Thank you for using it!'), donate: false };
    }

    // ── Donate click counting ──
    // Counts what happens to the pop-up (shown and each button), the corner
    // cards (js/asks.js) and the top-strip button, so each ask's conversion can
    // be measured. The bridge sends nothing unless the user opted in to analytics.
    let _donatePromptCtx = null;   // { milestone, trigger } while the prompt is open

    async function recordDonateEvent(event, milestone, trigger) {
      try {
        if (!(hasPywebviewApi && window.pywebview?.api?.record_donate_event)) return;
        await _ensureSupportUrl();
        window.pywebview.api.record_donate_event({
          event,
          milestone: milestone || 0,
          trigger: trigger || '',
          donate_link: !!_supportUrlSticky,
        });
      } catch (_) { /* failsafe */ }
    }

    /** Called by the dialog's buttons (welcome.js) before they close it, so
     *  the 'close' handler below knows the dialog wasn't simply dismissed. */
    function noteDonatePromptChoice(choice) {
      if (!_donatePromptCtx) return;
      const ctx = _donatePromptCtx;
      _donatePromptCtx = null;
      recordDonateEvent('donate_prompt_' + choice, ctx.milestone, ctx.trigger);   // support, feedback or share
    }

    function _onDonatePromptClosed() {
      if (!_donatePromptCtx) return;   // a button already recorded the outcome
      const ctx = _donatePromptCtx;
      _donatePromptCtx = null;
      recordDonateEvent('donate_prompt_close', ctx.milestone, ctx.trigger);
    }

    /** Show the milestone prompt. Returns true only if it was actually shown
     *  (it stays hidden while another dialog is open). */
    function showDonatePrompt(totalFiles, run, trigger, stats) {
      const dlg = document.getElementById('donateDlg');
      if (!dlg || document.querySelector('dialog[open]')) return false;
      const milestone = donateMilestoneFor(totalFiles);
      const copy = buildDonatePromptCopy(milestone, run, stats);
      const hasStats = !!(stats && Number(stats.bird_photos) > 0 && window.KestrelStats);
      const shareBtn = document.getElementById('donateDlgShareBtn');
      if (shareBtn) shareBtn.hidden = !hasStats;
      const statsEl = document.getElementById('donateDlgStats');
      if (statsEl) {
        statsEl.replaceChildren(...(hasStats ? [window.KestrelStats.milestoneBlock(stats)] : []));
        statsEl.hidden = !hasStats;
      }
      const headingEl = document.getElementById('donateDlgHeading');
      const sublineEl = document.getElementById('donateDlgSubline');
      if (headingEl) headingEl.textContent = copy.heading;
      if (sublineEl) {
        sublineEl.textContent = copy.subline;
        sublineEl.hidden = !copy.subline;
      }
      const line = donatePromptLine(_paidBuild, !!_supportUrlSticky, window.KestrelAsks.hasDonatedRecently());
      document.getElementById('donateDlgLine').textContent = line.text;
      document.getElementById('donateDlgGoBtn').hidden = !line.donate;
      dlg.showModal();
      _donatePromptCtx = { milestone, trigger };
      recordDonateEvent('donate_prompt_shown', milestone, trigger);
      return true;
    }

    /** Show the prompt for the first lifetime milestone that hasn't been shown
     *  yet, and return true if it opened. A milestone is marked shown only then,
     *  so one that had to wait is offered again later. */
    function _showNextDonateMilestone(total, run, trigger, stats) {
      const shown = _loadDonateThresholdsShown();
      kdebug('[donation] Thresholds already shown:', shown);
      // Only the newest milestone is shown; ones skipped past (a large first
      // analysis, or milestones added in an update) are marked shown with it.
      const t = donateMilestoneFor(total);
      // Someone who has seen a larger one never gets a smaller one.
      if (!t || shown.some(x => x >= t)) return false;
      kdebug('[donation] Milestone crossed:', t, '- showing dialog');
      if (!showDonatePrompt(total, run, trigger, stats)) return false;
      const below = DONATE_THRESHOLDS.filter(x => x < t);
      for (let x = DONATE_THRESHOLDS[DONATE_THRESHOLDS.length - 1] + DONATE_STEP_AFTER; x < t; x += DONATE_STEP_AFTER) below.push(x);
      _saveDonateThresholdsShown(Array.from(new Set([...shown, ...below, t])));
      return true;
    }

    /** Milestones count photos analyzed; the stats only shape the prompt's copy. */
    async function _milestoneCount(filesTotal) {
      const stats = window.KestrelStats ? await window.KestrelStats.load() : null;
      return { total: Number(filesTotal) || 0, stats: Number(stats?.bird_photos) > 0 ? stats : null };
    }

    /** Check if the cumulative total crosses a donation milestone. Called by
     *  queue.js after a folder finishes, with that run's numbers. */
    async function checkDonationThresholdAsync(run) {
      try {
        let total = 0;
        if (hasPywebviewApi && window.pywebview?.api?.get_settings) {
          const res = await window.pywebview.api.get_settings();
          const s = (res && res.success && res.settings && typeof res.settings === 'object') ? res.settings : null;
          if (s) {
            saveSettings({ ...loadSettings(), ...s });
            total = Number(s.kestrel_impact_total_files || 0);
          }
        }
        const m = await _milestoneCount(total);
        if (m.total <= 0) return;
        window.KestrelAsks.offerMilestone(() => _showNextDonateMilestone(m.total, run || null, 'analysis', m.stats));
      } catch (_) { /* failsafe */ }
    }

    /** Check donation threshold on app startup (only once). */
    async function checkDonationThresholdOnStartup() {
      try {
        // Prefer persisted settings from backend, then local cache as fallback.
        let total = getSetting('kestrel_impact_total_files', 0);
        if (hasPywebviewApi && window.pywebview?.api?.get_settings) {
          try {
            const res = await window.pywebview.api.get_settings();
            const s = (res && res.success && res.settings && typeof res.settings === 'object') ? res.settings : null;
            if (s) {
              saveSettings({ ...loadSettings(), ...s });
              total = Number(s.kestrel_impact_total_files || total || 0);
            }
          } catch (_) { }
        }
        const m = await _milestoneCount(total);
        kdebug('[donation] checkDonationThresholdOnStartup: total =', m.total);
        if (m.total < DONATE_THRESHOLDS[0]) {
          kdebug('[donation] Below the first milestone, skipping');
          return;
        }
        window.KestrelAsks.offerMilestone(() => _showNextDonateMilestone(m.total, null, 'startup', m.stats));
      } catch (e) {
        console.error('[donation] checkDonationThresholdOnStartup error:', e);
      }
    }

    document.getElementById('donateBtnMain')?.addEventListener('click', () => {
      recordDonateEvent('support_button_click', 0, '');
      openSupportLink('app_button');
    });
    document.getElementById('donateDlg')?.addEventListener('close', _onDonatePromptClosed);
    // The dialog's three buttons are wired in welcome.js; each calls
    // noteDonatePromptChoice() before closing it.
    // Resolve the support URL up front so the click path doesn't wait on the bridge.
    _ensureSupportUrl();
    // ─── End Support ──────────────────────────────────────────────────────

    async function readMetadata() {
      if (!rootPath || !window.pywebview?.api?.read_kestrel_metadata) {
        return { error: T('kestrel_metadata.json not found. Open a folder in desktop mode first.') };
      }
      try {
        const res = await window.pywebview.api.read_kestrel_metadata(rootPath);
        if (!res?.success || !res?.metadata || typeof res.metadata !== 'object') {
          return { error: res?.error || T('Unable to read kestrel_metadata.json') };
        }
        return res.metadata;
      } catch {
        return { error: T('Unable to read kestrel_metadata.json') };
      }
    }
    async function openInfo() {
      const dlg = document.getElementById('infoDlg');
      const contentEl = document.getElementById('infoContent');
      const noticeEl = document.getElementById('infoNotice');
      contentEl.textContent = T('Loading…');
      noticeEl.classList.add('hidden');
      dlg.showModal();
      const meta = await readMetadata();
      if (meta && !meta.error) {
        // Add derived helper fields (non-destructive)
        const enriched = { ...meta };
        if (rootPath) enriched.photo_root_name = rootPath.replace(/.*[/\\]/, '') || rootPath;
        contentEl.textContent = JSON.stringify(enriched, null, 2);
      } else {
        contentEl.textContent = '—';
        noticeEl.textContent = meta.error;
        noticeEl.classList.remove('hidden');
      }
    }
    const openInfoBtn = document.getElementById('openInfo');
    if (openInfoBtn) openInfoBtn.addEventListener('click', openInfo);
    const infoCloseBtn = document.getElementById('infoClose');
    if (infoCloseBtn) infoCloseBtn.addEventListener('click', () => document.getElementById('infoDlg').close());

    // Helper to infer root from absolute export/crop path strings in CSV
    function inferRootFromAbsPath(p) {
      if (!p) return null;
      const s = sanitizePath(p);
      const i = s.toLowerCase().lastIndexOf('/.kestrel/');
      if (i > 0) return s.substring(0, i);
      return null;
    }

    // Display names for each editor key used by the preferred-editor setting.
    // Mirrors the <option> list in visualizer.html so the button label reads
    // naturally (e.g. "Open in Lightroom") instead of raw keys like "lightroom".
    const _EDITOR_DISPLAY_NAMES = {
      system: T('Default App'),
      darktable: 'Darktable',
      lightroom: 'Lightroom',
      photoshop: 'Photoshop',
      capture_one: 'Capture One',
      affinity: 'Affinity',
      gimp: 'GIMP',
      rawtherapee: 'RawTherapee',
      luminar: 'Luminar',
      dxo: 'DxO PhotoLab',
      on1: 'ON1',
      acdsee: 'ACDSee',
      paintshop: 'PaintShop',
      faststone: 'FastStone',
      xnview: 'XnView',
      irfanview: 'IrfanView',
      custom: T('Editor'),
    };
    function _editorDisplayName(key) {
      if (!key) return T('Editor');
      return _EDITOR_DISPLAY_NAMES[key] || T('Editor');
    }

    /** The folder root to send with an editor launch for ``row`` ('' if none is known). */
    function editorRootForRow(row) {
      // Same order as getBlobUrlForPath (which loads the thumbnails): the row's
      // own root, the loaded folder, the settings hint, then a root inferred
      // from the absolute export / crop paths.
      return (row.__rootPath || '').trim()
        || rootPath
        || (loadSettings().rootHint || '').trim()
        || inferRootFromAbsPath(row.export_path) || inferRootFromAbsPath(row.crop_path) || '';
    }

    async function openInEditor(row) {
      const origRel = (row.filename || '').replace(/^[\\/]+/, '');
      const rootToSend = editorRootForRow(row);

      if (!origRel) { setStatus(T('No filename available for this row.')); return; }
      if (!rootToSend) { setStatus(T('Set Local Root in Settings to enable launching originals.')); showSettings(); return; }
      const editor = getSetting('editor', 'system');
      try {
        if (!window.pywebview?.api?.open_in_editor) {
          throw new Error('Desktop API unavailable: open_in_editor');
        }
        const data = await window.pywebview.api.open_in_editor(rootToSend, origRel, editor);
        if (data && data.success) {
          setStatus(T('Opened in editor'));
          showToast(T('Opened in {editor}', { editor }), 5000, () => showSettings());
        } else throw new Error(data && data.error || T('Launch failed'));
      } catch (e) {
        setStatus(T('Failed to open in editor. Check Settings and Local Root.'));
      }
    }
