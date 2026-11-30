    // ─── Quality feedback ──────────────────────────────────────────────────────
    // "Did Kestrel sort by sharpness well? 👍 👎" in the scene viewer. 👎 opens
    // a dialog: consent first (skipped when the user chose "always share"),
    // then drag 2–5 bird crops into a vertical list, sharpest at the top, with
    // a large preview of whichever one the pointer is on, then a thank-you.
    // No ties and few options: giving feedback should take seconds.
    // Kestrel scores focus/sharpness only, so the dialog asks about focus only.
    // Frames are chosen (and shuffled) in Python — kestrel_analyzer/
    // quality_feedback.py — and the dialog never sees Kestrel's scores or order.
    // Sharing needs consent (mode "ask"), or the user's standing choice
    // ("always"); mode "never" hides the prompt. Upload runs on a Python thread
    // and reports back through window.onQualityFeedbackResult.

    const QF_PRIVACY_URL = 'https://projectkestrel.org/privacy-policy/';
    const QF_MODES = ['ask', 'always', 'never'];
    // Scenes the user already answered this session (no repeat prompt).
    const _qfAnswered = new Set();
    // Dialog state.
    let _qf = null;

    function qfMode() {
      const m = String(getSetting('quality_feedback_mode', 'ask') || 'ask');
      return QF_MODES.includes(m) ? m : 'ask';
    }

    function _qfNum(v) {
      const n = parseFloat(v);
      return Number.isFinite(n) && n >= 0 ? n : null;
    }

    function _qfHasCrop(r) {
      const cp = String(r?.crop_path ?? '').trim();
      return !!cp && cp.toLowerCase() !== 'nan';
    }

    /** ≥2 images with crops and at least one quality score. */
    function qfSceneEligible(scene) {
      const imgs = (scene && scene.images) || [];
      const withCrop = imgs.filter(_qfHasCrop);
      if (withCrop.length < 2) return false;
      return withCrop.some(r => _qfNum(r.quality) !== null || _qfNum(r.quality_siglip) !== null || _qfNum(r.quality_legacy) !== null);
    }

    function _qfSceneKey(scene) {
      const root = scene?.representative?.__rootPath || scene?.images?.[0]?.__rootPath || '';
      return root + '|' + String(scene?.id ?? '');
    }

    function _qfButton(icon, title, onClick, extraClass) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scene-qf-btn' + (extraClass ? ' ' + extraClass : '');
      b.appendChild(KestrelIcon.el(icon));
      b.title = title;
      b.setAttribute('aria-label', title);
      b.addEventListener('click', (e) => { e.stopPropagation(); b.blur(); onClick(); });
      return b;
    }

    /** Count a 👍 as one aggregate telemetry event. Fire-and-forget: the bridge
     *  sends nothing unless the user opted in to analytics, and no failure
     *  here may reach the user. Sends counts only (no names, paths or ids). */
    function qfRecordThumbsUp(scene) {
      try {
        const fn = window.pywebview?.api?.record_quality_thumbs_up;
        if (!fn) return;
        const imgs = (scene && scene.images) || [];
        const p = window.pywebview.api.record_quality_thumbs_up({
          scene_images: imgs.length,
          scene_crops: imgs.filter(_qfHasCrop).length,
          has_siglip: imgs.some(r => _qfNum(r?.quality_siglip) !== null),
        });
        if (p && typeof p.catch === 'function') p.catch(() => { });
      } catch (_) { /* failsafe: never block "Thanks!" */ }
    }

    /** Paint the thumbs control for the scene shown in the scene viewer. */
    function qfRenderSceneControl(scene) {
      const box = document.getElementById('sceneQf');
      if (!box) return;
      box.replaceChildren();
      const api = window.pywebview?.api;
      const show = !!(api && api.get_quality_feedback_candidates) && qfMode() !== 'never' && qfSceneEligible(scene);
      box.classList.toggle('hidden', !show);
      if (!show) return;
      if (_qfAnswered.has(_qfSceneKey(scene))) {
        const t = document.createElement('span');
        t.className = 'scene-qf-label';
        t.textContent = T('Thanks!');
        box.appendChild(t);
        return;
      }
      const label = document.createElement('span');
      label.className = 'scene-qf-label';
      label.textContent = T('Did Kestrel sort by sharpness well?');
      box.appendChild(label);
      box.appendChild(_qfButton('thumbs-up', T('Yes'), () => {
        _qfAnswered.add(_qfSceneKey(scene));
        qfRecordThumbsUp(scene);
        box.replaceChildren();
        const t = document.createElement('span');
        t.className = 'scene-qf-label';
        t.textContent = T('Thanks!');
        box.appendChild(t);
      }));
      box.appendChild(_qfButton('thumbs-down', 'No', () => {
        qfOpenSortDialog(scene, 'down');
      }));
    }

    // ── Sort dialog ──

    function _qfEl(tag, cls, text) {
      const e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    }

    async function qfOpenSortDialog(scene, thumbs) {
      const api = window.pywebview?.api;
      if (!api?.get_quality_feedback_candidates) return;
      const root = scene?.representative?.__rootPath || scene?.images?.[0]?.__rootPath || '';
      const localId = String(scene?.id ?? '').split(':').pop();
      const filenames = (scene?.images || []).map(r => r.filename).filter(Boolean);
      let res;
      try {
        res = await api.get_quality_feedback_candidates(root, localId, filenames);
      } catch (e) {
        res = { success: false, error: String(e?.message || e) };
      }
      if (!res || !res.success || !Array.isArray(res.frames) || res.frames.length < 2) {
        showToast(T('Couldn\'t load this burst\'s crops for feedback.'), 3500);
        return;
      }
      _qf = {
        scene, thumbs, token: res.token, mode: res.mode || qfMode(),
        frames: res.frames,                                  // [{index, data_url}] in shown order
        items: res.frames.map(f => ({ index: f.index })),  // current order
        started: performance.now(),
        durationMs: 0,
        ranking: null,
        consent: false,
        submitted: false,
      };
      // "Always share" skips straight to sorting; otherwise ask first.
      if (_qf.mode === 'always') _qfRenderSort();
      else _qfRenderConsent();
      const dlg = document.getElementById('qfDlg');
      if (!dlg.open) dlg.showModal();
      _qf.started = performance.now();
    }

    function _qfClose(discard) {
      const dlg = document.getElementById('qfDlg');
      if (discard && _qf && !_qf.submitted && _qf.token) {
        try { window.pywebview?.api?.discard_quality_feedback?.(_qf.token); } catch (_) { }
      }
      _qf = null;
      try { if (dlg.open) dlg.close(); } catch (_) { }
    }

    function _qfImg(index) {
      const f = _qf.frames.find(fr => fr.index === index);
      const img = document.createElement('img');
      img.className = 'qf-crop';
      img.alt = T('Bird crop');
      img.draggable = false;
      if (f) img.src = f.data_url;
      return img;
    }

    // The dialog's size follows the step (see quality-feedback.css): compact
    // for consent / thank-you, most of the window while sorting.
    function _qfSetStep(step) {
      const dlg = document.getElementById('qfDlg');
      if (dlg) dlg.dataset.step = step;
    }

    function _qfRankingFromItems() {
      return _qf.items.map(it => [it.index]);
    }

    function _qfMove(from, to) {
      const items = _qf.items;
      if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return;
      const [it] = items.splice(from, 1);
      items.splice(to, 0, it);
    }

    // Show one crop in the large preview pane (hover / keyboard focus / click).
    function _qfPreview(index) {
      if (!_qf) return;
      _qf.previewIndex = index;
      const img = document.getElementById('qfPreviewImg');
      const cap = document.getElementById('qfPreviewCap');
      const f = _qf.frames.find(fr => fr.index === index);
      if (img && f && img.getAttribute('src') !== f.data_url) img.src = f.data_url;
      const pos = _qf.items.findIndex(it => it.index === index);
      if (cap) cap.textContent = T('Position {value} of {count}', { value: pos + 1, count: _qf.items.length });
      document.querySelectorAll('#qfBody .qf-card').forEach((c) => {
        c.classList.toggle('is-previewed', c.dataset.index === String(index));
      });
    }

    // One step, no explanations: drag the crops into order, then Submit.
    // Left: the ranking, sharpest at the top. Right: a large preview.
    function _qfRenderSort() {
      _qfSetStep('sort');
      const body = document.getElementById('qfBody');
      const footer = document.getElementById('qfFooter');
      document.getElementById('qfTitle').textContent = T('Sort these photos from sharpest to blurriest');
      document.getElementById('qfSubtitle').textContent = T('Drag them into order. Point at one to see it larger. Judge focus only, not pose.');
      body.replaceChildren();
      footer.replaceChildren();
      if (!_qf.items.some(it => it.index === _qf.previewIndex)) _qf.previewIndex = _qf.items[0].index;

      const sort = _qfEl('div', 'qf-sort');
      const rank = _qfEl('div', 'qf-rank-col');
      const list = _qfEl('div', 'qf-list');
      list.setAttribute('role', 'list');
      list.setAttribute('aria-label', T('Photos, sharpest first'));
      _qf.items.forEach((it, pos) => {
        const card = _qfEl('div', 'qf-card');
        card.setAttribute('role', 'listitem');
        card.setAttribute('aria-label', T('Position {value} of {count}', { value: pos + 1, count: _qf.items.length }));
        card.tabIndex = 0;
        card.draggable = true;
        card.dataset.pos = String(pos);
        card.dataset.index = String(it.index);
        card.appendChild(_qfEl('span', 'qf-grip', '⠿'));
        card.appendChild(_qfEl('span', 'qf-rank', String(pos + 1)));
        card.appendChild(_qfImg(it.index));
        card.addEventListener('mouseenter', () => _qfPreview(it.index));
        card.addEventListener('focus', () => _qfPreview(it.index));
        card.addEventListener('click', () => _qfPreview(it.index));
        // Arrow keys move the focused crop (keyboard fallback for drag).
        card.addEventListener('keydown', (e) => {
          const k = e.key;
          const to = (k === 'ArrowLeft' || k === 'ArrowUp') ? pos - 1
            : (k === 'ArrowRight' || k === 'ArrowDown') ? pos + 1 : null;
          if (to === null || to < 0 || to >= _qf.items.length) return;
          e.preventDefault();
          _qfMove(pos, to);
          _qfRenderSort();
          _qfFocus(to);
        });
        card.addEventListener('dragstart', (e) => {
          e.dataTransfer.effectAllowed = 'move';
          try { e.dataTransfer.setData('text/plain', String(pos)); } catch (_) { }
          card.classList.add('is-dragging');
        });
        card.addEventListener('dragend', () => card.classList.remove('is-dragging'));
        card.addEventListener('dragover', (e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; card.classList.add('is-drop-target'); });
        card.addEventListener('dragleave', () => card.classList.remove('is-drop-target'));
        card.addEventListener('drop', (e) => {
          e.preventDefault();
          const from = parseInt(e.dataTransfer.getData('text/plain'), 10);
          if (!Number.isInteger(from)) return;
          _qfMove(from, pos);
          _qfRenderSort();
        });
        list.appendChild(card);
      });
      rank.append(_qfEl('div', 'qf-end qf-end--top', T('▲ Sharpest')), list, _qfEl('div', 'qf-end qf-end--bottom', T('▼ Blurriest')));

      const view = _qfEl('div', 'qf-preview');
      const img = document.createElement('img');
      img.id = 'qfPreviewImg';
      img.className = 'qf-preview-img';
      img.alt = T('Larger view of the photo you are pointing at');
      img.draggable = false;
      const cap = _qfEl('div', 'qf-preview-cap');
      cap.id = 'qfPreviewCap';
      view.append(img, cap);

      sort.append(rank, view);
      body.appendChild(sort);
      _qfPreview(_qf.previewIndex);

      const cancel = _qfEl('button', '', T('Cancel'));
      cancel.type = 'button';
      cancel.addEventListener('click', () => _qfClose(true));
      const done = _qfEl('button', 'primary', T('Submit'));
      done.type = 'button';
      done.addEventListener('click', () => _qfFinishSort(_qfRankingFromItems()));
      footer.append(cancel, _qfEl('span', 'qf-spacer'), done);
    }

    function _qfFocus(pos) {
      const c = document.querySelector(`#qfBody .qf-card[data-pos="${pos}"]`);
      if (c) try { c.focus(); } catch (_) { }
    }

    function _qfFinishSort(ranking) {
      _qf.ranking = ranking;
      _qf.durationMs = Math.max(0, Math.round(performance.now() - _qf.started));
      if (_qf.scene) _qfAnswered.add(_qfSceneKey(_qf.scene));
      _qfSubmit(_qf.consent);
    }

    function _qfLink(text, url) {
      const a = _qfEl('a', 'qf-link', text);
      a.href = url;
      a.addEventListener('click', (e) => {
        e.preventDefault();
        try { window.pywebview?.api?.open_url?.(url); } catch (_) { }
      });
      return a;
    }

    // Asked before sorting, so nobody sorts and then declines.
    function _qfRenderConsent() {
      _qfSetStep('consent');
      document.getElementById('qfTitle').textContent = T('Would you like to help improve Kestrel’s quality scores?');
      document.getElementById('qfSubtitle').textContent = '';
      const body = document.getElementById('qfBody');
      const footer = document.getElementById('qfFooter');
      body.replaceChildren();
      footer.replaceChildren();
      body.appendChild(_qfEl('p', 'qf-consent-text',
        T('By sharing a few thumbnails with us, you can help us improve Kestrel’s quality scoring algorithm to rank photos by sharpness more effectively.')));
      const lists = _qfEl('div', 'qf-consent-lists');
      const yes = _qfEl('div', 'qf-consent-col');
      yes.append(_qfEl('div', 'qf-consent-head', T('What’s shared')),
        _qfEl('div', 'muted', T('A few bird thumbnails, your sort order, Kestrel’s scores, the species, the app version and an anonymous ID.')));
      const no = _qfEl('div', 'qf-consent-col');
      no.append(_qfEl('div', 'qf-consent-head', T('What’s never shared')),
        _qfEl('div', 'muted', T('Your full photos, location or camera data, file names, or anything tied to your account.')));
      lists.append(yes, no);
      body.appendChild(lists);
      const links = _qfEl('p', 'qf-consent-text qf-consent-links muted');
      links.append(_qfLink(T('Read more'), QF_PRIVACY_URL + '#quality-feedback'), document.createTextNode(' · '),
        _qfLink(T('Privacy policy'), QF_PRIVACY_URL));
      const remember = _qfEl('label', 'inline qf-remember');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.id = 'qfRemember';
      remember.append(cb, _qfEl('span', 'muted', ' ' + T('Remember my decision')));
      body.append(links, remember);

      const no_ = _qfEl('button', '', T('No, thanks'));
      no_.type = 'button';
      no_.addEventListener('click', () => {
        if (cb.checked) _qfSetMode('never');
        _qfClose(true);
      });
      const next = _qfEl('button', 'primary', T('Next'));
      next.type = 'button';
      next.addEventListener('click', () => {
        if (cb.checked) _qfSetMode('always');
        _qf.consent = true;
        _qfRenderSort();
        _qf.started = performance.now();
      });
      footer.append(no_, _qfEl('span', 'qf-spacer'), next);
      // Rendered before showModal(), so focus() alone is lost: autofocus makes
      // the dialog start on Next instead of the first link.
      next.autofocus = true;
      try { next.focus(); } catch (_) { }
    }

    function _qfRenderThanks() {
      _qfSetStep('thanks');
      document.getElementById('qfTitle').textContent = T('Thank you!');
      document.getElementById('qfSubtitle').textContent = '';
      const body = document.getElementById('qfBody');
      const footer = document.getElementById('qfFooter');
      body.replaceChildren(_qfEl('p', 'qf-consent-text qf-thanks-text', T('Your feedback helps Kestrel rank photos by sharpness.')));
      footer.replaceChildren();
      const close = _qfEl('button', 'primary', T('Close'));
      close.type = 'button';
      close.addEventListener('click', () => _qfClose(false));
      footer.append(_qfEl('span', 'qf-spacer'), close);
      try { close.focus(); } catch (_) { }
    }

    function _qfSetMode(mode) {
      if (!QF_MODES.includes(mode)) return;
      try { mergeSetting('quality_feedback_mode', mode); } catch (_) { }
      if (mode === 'never' && typeof _currentScene !== 'undefined' && _currentScene) {
        qfRenderSceneControl(_currentScene);
      }
    }

    async function _qfSubmit(consent) {
      if (!_qf) return;
      const payload = {
        token: _qf.token,
        ranking: _qf.ranking,
        thumbs: _qf.thumbs,
        duration_ms: _qf.durationMs,
        consent: !!consent,
      };
      _qf.submitted = true;
      const scene = _qf.scene;
      _qfRenderThanks();
      if (scene && typeof _currentScene !== 'undefined' && _currentScene && String(_currentScene.id) === String(scene.id)) {
        qfRenderSceneControl(_currentScene);
      }
      try {
        const r = await window.pywebview.api.submit_quality_feedback(payload);
        if (!r || !r.success) showToast(T('Couldn’t send feedback') + (r?.error ? ` (${r.error})` : ''), 4000);
      } catch (e) {
        showToast(T('Couldn’t send feedback'), 4000);
      }
    }

    window.onQualityFeedbackResult = function (res) {
      // Success is already thanked in the dialog; only failures need a word.
      if (!(res && res.ok)) showToast((res?.error ? T('Couldn’t send feedback ({error}) — nothing was saved.', { error: res.error }) : T('Couldn’t send feedback — nothing was saved.')), 5000);
    };

    // Keys typed in the sort dialog must not reach the scene viewer's
    // document-level shortcuts (Z/X/C cull, arrows, Space → editor …).
    (function wireQfDialog() {
      const dlg = document.getElementById('qfDlg');
      if (!dlg) return;
      dlg.addEventListener('keydown', (e) => { e.stopPropagation(); });
      dlg.addEventListener('cancel', (e) => {
        if (_qf && !_qf.submitted && _qf.token) {
          try { window.pywebview?.api?.discard_quality_feedback?.(_qf.token); } catch (_) { }
        }
        _qf = null;
      });
      const logDlg = document.getElementById('qfLogDlg');
      if (logDlg) logDlg.addEventListener('keydown', (e) => { e.stopPropagation(); });
      document.getElementById('qfLogClose')?.addEventListener('click', () => logDlg.close());
    })();

    // ── Settings: view / forget ──

    async function qfShowLog() {
      const dlg = document.getElementById('qfLogDlg');
      const list = document.getElementById('qfLogList');
      list.replaceChildren();
      let entries = [];
      try {
        const r = await window.pywebview?.api?.get_quality_feedback_log?.();
        entries = (r && Array.isArray(r.entries)) ? r.entries : [];
      } catch (_) { }
      if (!entries.length) {
        list.appendChild(_qfEl('div', 'muted', T('Nothing shared from this computer yet.')));
      } else {
        for (const en of entries) {
          const row = _qfEl('div', 'qf-log-row');
          const when = _qfEl('span', 'qf-log-time', String(en.time || '').replace('T', ' ').replace('Z', ' UTC'));
          const sp = Array.isArray(en.species) && en.species.length ? en.species.join(', ') : T('Unknown species');
          const what = _qfEl('span', 'qf-log-what', T('{sp} · {value} crops', { sp: sp, value: en.n || '?' }));
          row.append(when, what);
          list.appendChild(row);
        }
      }
      dlg.showModal();
    }

    async function qfForget() {
      if (!(await KestrelDialog.confirm('qualityFeedbackForget'))) return;
      try {
        const r = await window.pywebview?.api?.forget_quality_feedback?.();
        if (r && r.success) showToast(T.n(r.deleted || 0, 'Shared feedback deleted ({n} submission).', 'Shared feedback deleted ({n} submissions).'), 4000);
        else showToast(T('Couldn’t delete shared feedback') + (r?.error ? ` (${r.error})` : '') + '. Try again later.', 5000);
      } catch (_) {
        showToast(T('Couldn’t delete shared feedback. Try again later.'), 5000);
      }
    }

    document.getElementById('settingsQfViewLog')?.addEventListener('click', (e) => { e.preventDefault(); qfShowLog(); });
    document.getElementById('settingsQfForget')?.addEventListener('click', (e) => { e.preventDefault(); qfForget(); });
