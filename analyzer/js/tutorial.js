    // ====================================================================
    // Tutorial System  (Basics = short onboarding, Advanced = full tour)
    // Interactive: some steps require user action before advancing.
    // Engine supports: waitFor, waitForChain, inDialog, setupAction,
    // highlightAlso[], customBody, loadSamplesOnNext, inlineFooter, clearSearch.
    // ====================================================================

    const _tutWelcomeStep = {
      title: T('Welcome to Project Kestrel!'),
      body: T('Project Kestrel uses machine learning to organize your bird photography — helping you review photos more efficiently, search through your library, and quickly find the ones you want to edit and share.<br><br>Click <b>Next</b> and we’ll auto-load some <b>sample bird photos</b> so you can see Kestrel in action.'),
      target: null,
      loadSamplesOnNext: true,
    };

    const _tutWorkflowStep = {
      title: T('Fit Kestrel into your workflow'),
      body: '',
      target: '.folder-group-actions-trigger',
      position: 'bottom',
      customBody: 'workflowCard',
      highlightAlso: ['.culling-assistant-btn'],
      // Follows the search step: show every scene again, not the last search's results.
      clearSearch: true,
    };

    const _tutTryYourOwnStepBase = {
      title: T('Now try it with your own photos'),
      body: T('You’re ready!<br><br>• Click <b>Analyze Folders…</b> to process a new folder of photos.<br>• Click <b>Add Folders…</b> (or drop into the Folder Tree) to browse photos Kestrel has already analyzed.<br><br><b>Tip:</b> open a parent folder once to load your whole library — then search across every outing, every year.'),
      target: '#analyzeQueueBtn',
      position: 'right',
      highlightAlso: ['#pickFolder'],
    };

    const TUTORIAL_BASICS = [
      _tutWelcomeStep,
      {
        title: T('Your photos, organized by scene'),
        body: T('Kestrel organizes your photos into <b>scenes</b> — groups of similar images captured in the same burst. The scene grid shows these scenes in the order they were taken.'),
        nudge: T('Click on a scene to open it!'),
        target: '#sceneGrid .card',
        position: 'right',
        waitFor: 'clickScene',
      },
      {
        title: T('Explore your scene'),
        body: T('Within each scene, your photos are automatically <b>sorted by quality</b> — from sharpest to blurriest. Focus your attention on the best shots first.<br><br>Click on a photo in the filmstrip to view its details.'),
        nudge: T('Click a photo in the filmstrip below!'),
        target: '#imageGrid',
        position: 'top',
        inDialog: true,
        waitFor: 'clickFilmstrip',
      },
      {
        title: T('Make a culling decision, then close the scene'),
        body: T('Kestrel computes <b>star ratings</b> based on each image’s quality score. Click the stars to set your own. <span style="color:#6aa0ff">Blue stars</span> = AI rating · <span style="color:#f5c542">Gold stars</span> = your manual override.<br><br>Use the <b>Accept · Undecided · Reject</b> buttons to make a culling decision. Cull mode keeps these decisions later!<br><br>When you’re done, close the scene to continue.'),
        nudge: T('Mark a photo Accept/Reject, then close the scene.'),
        target: '#sceneInfoBar',
        position: 'top-left',
        inDialog: true,
        waitForChain: ['clickCullToggle', 'closeDialog'],
      },
      {
        title: T('Search and filter'),
        body: T('Use the <b>filter bar</b> above the timeline to narrow your scenes down:<br><br>• <b>Search</b> by bird species or family — the grid filters instantly.<br>• <b>Sort</b> by Capture Time, Quality, or Image Count.<br>• Open <b>More</b> to toggle <b>Group by folder</b> / <b>capture time</b> and more.<br><br>You can always tweak further from there.'),
        target: '#timelineFilterBar',
        position: 'bottom',
      },
      _tutWorkflowStep,
      {
        title: T('Which photo editor do you use?'),
        body: T('Pick your preferred photo editor below. Kestrel will use it when you press <b>Space</b> or click the <b>Open</b> button (top-right of the scene info bar) to launch a photo.'),
        target: null,
        customBody: 'editorPicker',
      },
      {
        title: T('Where do you usually photograph birds?'),
        body: '',
        target: null,
        customBody: 'regionPicker',
      },
      Object.assign({}, _tutTryYourOwnStepBase, {
        inlineFooter: 'advancedLink',
      }),
    ];

    const TUTORIAL_ADVANCED = [
      _tutWelcomeStep,
      {
        title: T('Your photos, organized by scene'),
        body: T('Kestrel organizes your photos into <b>scenes</b> — groups of similar images captured in the same burst. The scene grid shows these scenes in the order they were taken.'),
        nudge: T('Click on a scene to open it!'),
        target: '#sceneGrid .card',
        position: 'right',
        waitFor: 'clickScene',
      },
      {
        title: T('Explore your scene'),
        body: T('Within each scene, your photos are automatically <b>sorted by quality</b> — from sharpest to blurriest. Click on a photo in the filmstrip to view its details.'),
        nudge: T('Click a photo in the filmstrip below!'),
        target: '#imageGrid',
        position: 'top',
        inDialog: true,
        waitFor: 'clickFilmstrip',
      },
      {
        title: T('Ratings and culling decisions'),
        body: T('Kestrel computes <b>star ratings</b> based on each image’s quality score. Click the stars to set your own. <span style="color:#6aa0ff">Blue stars</span> = AI rating · <span style="color:#f5c542">Gold stars</span> = your manual override.<br><br>Use the <b>Accept · Undecided · Reject</b> buttons to make a culling decision for each photo. Cull mode keeps these decisions later!'),
        nudge: T('Mark a photo as Accepted or Rejected to continue!'),
        target: '#sceneInfoBar',
        position: 'top-left',
        inDialog: true,
        waitFor: 'clickCullToggle',
      },
      {
        title: T('Multiple birds in a scene? Switch crops.'),
        body: T('When a scene has more than one bird, the <b>◂ / ▸ crop buttons</b> appear next to the filename. Click them to cycle through each bird crop.<br><br>Equivalent keyboard shortcuts:<br>• <kbd>↑</kbd> / <kbd>↓</kbd> — previous / next crop<br>• <kbd>Enter</kbd> — promote the active crop as the scene’s primary bird<br><br>(If the current sample scene only has one bird, the crop buttons stay hidden.)'),
        target: '#sceneInfoCropNav',
        position: 'top',
        inDialog: true,
      },
      {
        title: T('Open in your photo editor'),
        body: T('Click this <b>Open</b> button (or press <kbd>Space</kbd>) to launch the original photo in your chosen photo editor. You can change which editor Kestrel uses in <b>Settings</b>.'),
        target: '#sceneInfoEditorBtn',
        position: 'top-left',
        inDialog: true,
      },
      {
        title: T('RAW zoom'),
        body: T('Want to pixel-peep the RAW? <b>Click and hold</b> on the full image to load the original RAW file and zoom in at the cursor. <b>Scroll</b> while holding to change zoom level, or use the <b>RAW Zoom</b> slider to set a default.<br><br>Release to return to the normal preview.'),
        target: '#sceneZoomWrap',
        position: 'top',
        inDialog: true,
      },
      {
        title: T('Keyboard shortcuts'),
        body: T('Kestrel has keyboard shortcuts to make reviewing photos faster. The shortcuts are listed above — try some out before continuing!'),
        target: '#sceneShortcutLegend',
        position: 'bottom',
        inDialog: true,
        setupAction: 'expandShortcuts',
      },
      {
        title: T('A few more scene features'),
        body: T('A few more things you can do once you’re browsing your <b>own photos</b> (some won’t work on the sample images):<br><br>• Edit the <b>scene name</b> and <b>tags</b> at the top<br>• Use <b>Split Scene</b> if Kestrel accidentally merged two different scenes<br>• <b>Copy</b> (clipboard) the full image or bird crop straight from the preview<br><br>Close the scene dialog to continue.'),
        nudge: T('Close the scene dialog to continue.'),
        target: '#closeDlg',
        position: 'bottom',
        inDialog: true,
        waitFor: 'closeDialog',
      },
      {
        title: T('Filtering options'),
        body: T('• <b>Search</b> for any bird species or family — the grid filters instantly as you type.<br>• Don’t see scenes after searching? Lower the <b>Confidence</b> threshold to see more results.<br>• Open <b>More</b> and enable <b>Multi-subject mode</b> if your scenes contain multiple species.<br>• <b>Sort</b> by Capture Time, Quality, Scene ID, or Image Count.<br>• Also in <b>More</b>: toggle <b>Group by folder</b> / <b>capture time</b> to reorganize the grid.'),
        target: '#timelineFilterBar',
        position: 'bottom',
      },
      {
        title: T('Merging scenes'),
        body: T('The two highlighted scenes above were actually one continuous burst that Kestrel split in two. Hold <kbd>Ctrl</kbd> and click both cards to select them, then click <b>Merge into one scene</b> to combine them back into one.<br><br>You can also <kbd>Shift</kbd>+click to range-select a group of scenes at once.'),
        target: '#sceneGrid .card:nth-child(2)',
        highlightAlso: ['#sceneGrid .card:nth-child(1)'],
        position: 'bottom',
      },
      {
        title: T('Search across your whole library'),
        body: T('Kestrel searches across <b>every loaded folder</b>. Type a species or family to filter the timeline, or describe a photo (<i>“perched on a tree”</i>, <i>“bird in flight”</i>) to smart-search it. Right-click a result and choose <b>Go to scene in timeline</b> to see it in context.<br><br><b>Tip:</b> open a <b>parent folder</b> once (via <b>Add Folders…</b> or the Folder Tree) and Kestrel loads your entire library at once — then you can search across every outing and every year without re-loading anything.'),
        target: '#smartSearchBox',
        position: 'bottom',
      },
      _tutWorkflowStep,
      {
        title: T('Write Photo Metadata'),
        body: T('Open the <b>Folder Actions</b> menu on a folder and click <b>Write Photo Metadata</b> to export Kestrel’s star ratings and Accept/Reject decisions into XMP sidecar files alongside your photos. These <code>.xmp</code> files are understood natively by <b>Adobe Lightroom</b>, <b>darktable</b>, <b>Capture One</b>, and other editors.<br><br><b>Write photo metadata <em>before</em> importing into your photo editor</b> — most catalogues ignore new sidecar files once a photo is already imported. If a sidecar was already created by another application, Kestrel will ask before overwriting it.'),
        target: '.folder-group-actions-trigger',
        position: 'bottom',
      },
      {
        title: T('Cull mode'),
        body: T('<b>Cull mode</b> takes you through every scene to accept or reject each photo, starting from picks Kestrel makes by quality, and can move the rejects into a separate folder.<br><br>Click <b>Enter Cull mode</b> to start culling this folder.'),
        target: '.culling-assistant-btn',
        position: 'bottom',
      },
      {
        title: T('Options'),
        body: T('Click <b>Settings</b> to choose your preferred <b>photo editor</b> (Lightroom, Darktable, or system default). Opening a photo with <kbd>Space</kbd> will launch it there. You can also tweak a few other options here. (Analysis choices — like detecting <b>non-bird wildlife</b> — are made per run in the <b>Analyze Folders</b> dialog, under “Review settings”.)'),
        target: '#openSettings',
        // The button is at the bottom of the sidebar: a card placed below it is
        // pushed back up on top of it.
        position: 'top',
      },
      {
        title: T('You’re all set!'),
        body: T('That’s the full tour! Quick recap:<br><br>• <b>Analyze Folders</b> to process new photos<br>• <b>Add Folders</b> to browse analyzed photos<br>• <b>Click scenes</b> to view &amp; rate photos<br>• <b>Cull mode</b> to accept or reject every photo fast<br>• <b>Write Photo Metadata</b> to export to Lightroom, darktable, etc.<br><br><b>Remember:</b> Write photo metadata <em>before</em> importing into Lightroom or Capture One for best results!<br><br>Click the <b>Tutorial</b> button anytime to replay this tour. Happy birding!'),
        target: null,
      },
      {
        title: T('Please send feedback!'),
        body: T('I (the person who made Project Kestrel) would really love to hear from you! Please tell me if you found the app useful, or if you find any bugs or have suggestions for improvements. I read every message, and suggestions often ship in the app within a month.<br><br>Thank you for trying Kestrel!'),
        target: '#openFeedback',
        position: 'top',
      },
      _tutTryYourOwnStepBase,
    ];

    let _tutStep = 0;
    let _tutSteps = [];
    let _tutBranch = '';             // '' = not started, 'basics', 'advanced', 'cull'
    let _tutSampleLoaded = false;    // track if we auto-loaded sample sets
    let _tutCleanupFn = null;        // cleanup function for current waitFor listeners
    let _tutInDialog  = false;       // true while tutorial card is inside the scene dialog
    let _tutChainIdx  = 0;           // index into step.waitForChain

    function _tutEl(sel) { return document.querySelector(sel); }

    async function checkMainTutorialSeen() {
      if (!hasPywebviewApi) return true;
      try {
        var res = await window.pywebview.api.get_settings();
        return res && res.settings && res.settings.main_tutorial_seen === true;
      } catch (e) { return false; }
    }

    async function markMainTutorialSeen() {
      if (!hasPywebviewApi) return;
      try {
        var res = await window.pywebview.api.get_settings();
        var s = (res && res.success ? res.settings : {}) || {};
        s.main_tutorial_seen = true;
        await window.pywebview.api.save_settings_data(s);
      } catch (e) { console.warn('markMainTutorialSeen:', e); }
    }

    function _tutCleanup() {
      document.querySelectorAll('.highlight-target').forEach(function(el) {
        el.classList.remove('highlight-target');
      });
      if (_tutCleanupFn) { _tutCleanupFn(); _tutCleanupFn = null; }
      if (_tutInDialog) {
        _tutInDialog = false;
        var _ovl = _tutEl('#tutorialOverlay');
        var _crd = _tutEl('#tutorialCard');
        if (_crd && _ovl && _crd.parentElement !== _ovl) { _ovl.appendChild(_crd); }
        if (_ovl) { _ovl.style.display = ''; }
      }
    }

    function startMainTutorial(branch, fromStep) {
      _tutCleanup();
      // Backward-compat: legacy callers passed 1 or 2
      if (branch === 1) branch = 'basics';
      else if (branch === 2) branch = 'advanced';
      // 'cull' is Cull mode's own tour; its steps live in js/cull-tour.js.
      _tutBranch = (branch === 'advanced' || branch === 'cull') ? branch : 'basics';
      _tutSteps = { advanced: TUTORIAL_ADVANCED, cull: window.KestrelCullTour?.STEPS }[_tutBranch] || TUTORIAL_BASICS;
      _tutStep = fromStep || 0;
      _tutChainIdx = 0;
      _tutEl('#tutorialOverlay').classList.add('active');
      _showMainTutStep(_tutStep);
    }

    function _closeMainTutorial() {
      _tutCleanup();
      _tutEl('#tutorialOverlay').classList.remove('active', 'has-backdrop');
      _tutEl('#tutorialHighlight').style.display = 'none';
      _tutEl('#tutorialNudge').classList.add('hidden');
      var branch = _tutBranch;
      _tutBranch = '';
      if (branch === 'cull') window.KestrelCullTour.closed();
      else if (branch) markMainTutorialSeen();
    }

    // Install a single waitFor listener. Returns a cleanup fn that removes it.
    // onDone is called (with no args) when the gesture is detected.
    function _installTutWaitFor(key, onDone) {
      if (key === 'clickScene') {
        var sceneGridEl = document.getElementById('sceneGrid');
        if (!sceneGridEl) return function() {};
        var handler = function(ev) {
          var cardEl = ev.target.closest('.card');
          if (cardEl) setTimeout(onDone, 400);
        };
        sceneGridEl.addEventListener('click', handler, true);
        return function() { sceneGridEl.removeEventListener('click', handler, true); };
      }
      if (key === 'clickStar') {
        var onStarClick = function(ev) {
          var starEl = ev.target.closest('.star, .stars span');
          if (starEl) setTimeout(onDone, 300);
        };
        document.addEventListener('click', onStarClick, true);
        return function() { document.removeEventListener('click', onStarClick, true); };
      }
      if (key === 'clickFilmstrip') {
        var filmstripEl = document.getElementById('imageGrid');
        if (!filmstripEl) return function() {};
        var onFilmstripClick = function(ev) {
          var cardEl = ev.target.closest('.filmstrip-card, .card');
          if (cardEl) setTimeout(onDone, 350);
        };
        filmstripEl.addEventListener('click', onFilmstripClick, true);
        return function() { filmstripEl.removeEventListener('click', onFilmstripClick, true); };
      }
      if (key === 'clickCullToggle') {
        var onCullClick = function(ev) {
          var cullBtn = ev.target.closest('.cull-btn[data-cull="accept"], .cull-btn[data-cull="reject"]');
          if (cullBtn) setTimeout(onDone, 400);
        };
        document.addEventListener('click', onCullClick, true);
        return function() { document.removeEventListener('click', onCullClick, true); };
      }
      if (key === 'closeDialog') {
        var sceneDlgEl = document.getElementById('sceneDlg');
        if (!sceneDlgEl) return function() {};
        var onDlgClose = function() {
          sceneDlgEl.removeEventListener('close', onDlgClose);
          setTimeout(onDone, 250);
        };
        sceneDlgEl.addEventListener('close', onDlgClose);
        return function() { sceneDlgEl.removeEventListener('close', onDlgClose); };
      }
      return function() {};
    }

    function _renderTutWorkflowCard(bodyEl) {
      bodyEl.innerHTML =
        '<div data-i18n class="tut-workflow-intro">Pick the workflow that fits how you already edit — Kestrel plugs into any of them.</div>' +
        '<div class="tut-workflow-tabs" role="tablist">' +
          '<button data-i18n type="button" class="tut-wf-tab active" data-tab="none">No workflow changes</button>' +
          '<button data-i18n type="button" class="tut-wf-tab" data-tab="cull">Cut the blurry bulk</button>' +
          '<button data-i18n type="button" class="tut-wf-tab" data-tab="favs">Just my favorites</button>' +
        '</div>' +
        '<div class="tut-workflow-panels">' +
          '<div class="tut-wf-panel active" data-panel="none">' +
            '<div class="tut-wf-flow">' +
              '<div data-i18n class="tut-wf-node">Your Photos</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node accent">Kestrel Analyzes</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node highlight">Write Metadata</div>' +
            '</div>' +
            '<div data-i18n class="tut-wf-caption">Just export Kestrel’s analysis as XMP sidecars, then browse them in the photo editor you already use.</div>' +
          '</div>' +
          '<div class="tut-wf-panel" data-panel="cull">' +
            '<div class="tut-wf-flow">' +
              '<div data-i18n class="tut-wf-node">Your Photos</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node accent">Kestrel Analyzes</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node highlight">Cull mode</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node">Accepts / Rejects</div>' +
            '</div>' +
            '<div data-i18n-rich class="tut-wf-caption">Use <b>Cull mode</b> to cut the blurry bulk: keep the sharp photos and set the rest aside.</div>' +
          '</div>' +
          '<div class="tut-wf-panel" data-panel="favs">' +
            '<div class="tut-wf-flow">' +
              '<div data-i18n class="tut-wf-node">Your Photos</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node accent">Kestrel Analyzes</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node">Pick Favorites</div>' +
              '<div class="tut-wf-arrow">→</div>' +
              '<div data-i18n class="tut-wf-node highlight">Open in Editor</div>' +
            '</div>' +
            '<div data-i18n-rich class="tut-wf-caption">Browse your scenes in Kestrel and press <kbd>Space</kbd> on the ones you love — they open straight in your photo editor.</div>' +
          '</div>' +
        '</div>' +
        '<div data-i18n-rich class="tut-workflow-hint">We’ve highlighted where you’ll find the two tools you’ll use most: <b>Write Photo Metadata</b> (in the <b>Folder Actions</b> menu) and <b>Enter Cull mode</b>.</div>';

      var tabs = bodyEl.querySelectorAll('.tut-wf-tab');
      var panels = bodyEl.querySelectorAll('.tut-wf-panel');
      tabs.forEach(function(tab) {
        tab.addEventListener('click', function() {
          var key = tab.getAttribute('data-tab');
          tabs.forEach(function(t) { t.classList.toggle('active', t === tab); });
          panels.forEach(function(p) { p.classList.toggle('active', p.getAttribute('data-panel') === key); });
        });
      });
    }

    function _renderTutEditorPicker(bodyEl, onChosen) {
      var intro = document.createElement('div');
      intro.className = 'tut-editor-intro';
      intro.innerHTML = T('Inside any scene, press <kbd>Space</kbd> or click the <b>Open</b> button (top-right of the info bar) to launch the original in your chosen editor.');
      bodyEl.innerHTML = '';
      bodyEl.appendChild(intro);

      var grid = document.createElement('div');
      grid.className = 'tut-editor-grid';
      var choices = [
        { key: 'lightroom',   label: 'Adobe Lightroom Classic' },
        { key: 'darktable',   label: 'Darktable' },
        { key: 'capture_one', label: 'Capture One' },
        { key: 'photoshop',   label: 'Adobe Photoshop' },
        { key: 'system',      label: T('System Default') },
        { key: '__other',     label: T('Other… (open Settings)') },
      ];
      choices.forEach(function(c) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'tut-editor-btn';
        b.setAttribute('data-key', c.key);
        b.innerHTML = '<span class="tut-editor-label">' + c.label + '</span>';
        b.addEventListener('click', function() { onChosen(c.key, b); });
        grid.appendChild(b);
      });
      bodyEl.appendChild(grid);

      var foot = document.createElement('div');
      foot.className = 'tut-editor-foot';
      foot.textContent = T('You can change this anytime in Settings.');
      bodyEl.appendChild(foot);
    }

    async function _applyChosenEditor(key) {
      try {
        var s = loadSettings();
        s.editor = key;
        saveSettings(s);
        if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
          try { await window.pywebview.api.save_settings_data(s); } catch (_) {}
        }
      } catch (e) { console.warn('[tutorial] apply editor failed', e); }
    }

    // Region picker: the same ``bird_regions`` setting as Settings → Species.
    // Species identification only chooses from birds in these regions,
    // so photographers outside the default (North America) should set it.
    function _renderTutRegionPicker(bodyEl, idx) {
      bodyEl.innerHTML = '';
      var intro = document.createElement('div');
      intro.className = 'tut-editor-intro';
      intro.innerHTML = T('Kestrel names each bird from the species found in your chosen regions. Pick where you usually photograph birds so the names are right. You can still choose a different region each time you analyze a folder.');
      bodyEl.appendChild(intro);

      var grid = document.createElement('div');
      grid.className = 'tut-region-grid';
      grid.setAttribute('role', 'group');
      grid.setAttribute('aria-label', T('Bird regions'));
      grid.innerHTML = '<span class="tut-region-empty" data-i18n>Loading regions…</span>';
      bodyEl.appendChild(grid);

      var foot = document.createElement('div');
      foot.className = 'tut-editor-foot';
      foot.innerHTML = T('You can change this later in <b>Settings → Species</b>.');
      bodyEl.appendChild(foot);

      Promise.resolve()
        .then(function() { return (typeof loadSpeciesFamilyMap === 'function') ? loadSpeciesFamilyMap() : null; })
        .catch(function(e) { console.warn('[tutorial] species map load failed', e); })
        .then(function() {
          if (_tutStep !== idx || !grid.isConnected) return;
          var meta = (typeof _birdCatalogMeta !== 'undefined' && _birdCatalogMeta) || null;
          // "Worldwide" only covers cosmopolitan species, which every region
          // already includes, so it is not offered as a home region here.
          var regions = (meta && Array.isArray(meta.regions) ? meta.regions : [])
            .filter(function(r) { return r && r.code && r.code !== 'Worldwide'; });
          if (!regions.length) {
            grid.innerHTML = '<span class="tut-region-empty" data-i18n>Region list unavailable — Kestrel will use North America for now.</span>';
            return;
          }
          var current = (typeof _getCurrentBirdRegions === 'function') ? _getCurrentBirdRegions() : ['NA'];
          var selected = new Set(current);
          grid.innerHTML = '';
          regions.forEach(function(r) {
            var lab = document.createElement('label');
            lab.className = 'tut-region-opt';
            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.className = 'tut-region-cb';
            cb.setAttribute('data-region-code', r.code);
            cb.checked = selected.has(r.code);
            var span = document.createElement('span');
            span.textContent = r.label || r.code;
            lab.appendChild(cb);
            lab.appendChild(span);
            grid.appendChild(lab);
          });
        });
    }

    async function _applyChosenRegions(bodyEl) {
      try {
        var boxes = bodyEl ? bodyEl.querySelectorAll('input.tut-region-cb') : [];
        if (!boxes.length) return;  // list never loaded: leave the setting alone
        var shown = new Set();
        var picked = [];
        boxes.forEach(function(cb) {
          var code = cb.getAttribute('data-region-code');
          if (!code) return;
          shown.add(code);
          if (cb.checked) picked.push(code);
        });
        // Nothing ticked falls back to North America, as Settings does.
        if (!picked.length) picked.push('NA');
        var s = loadSettings();
        var prev = (typeof _getCurrentBirdRegions === 'function') ? _getCurrentBirdRegions() : (s.bird_regions || ['NA']);
        // Keep any stored codes this step does not show (e.g. Worldwide).
        prev.forEach(function(code) { if (!shown.has(code) && picked.indexOf(code) < 0) picked.push(code); });
        var finalRegions = picked;
        var changed = prev.slice().sort().join(',') !== finalRegions.slice().sort().join(',');
        s.bird_regions = finalRegions;
        saveSettings(s);
        if (hasPywebviewApi && window.pywebview?.api?.save_settings_data) {
          try { await window.pywebview.api.save_settings_data(s); } catch (e) { console.warn('[tutorial] save regions failed', e); }
        }
        // Same repaint as Settings: species pills and the combobox follow the region.
        if (changed && typeof rows !== 'undefined' && rows.length > 0 && typeof renderScenes === 'function') {
          try { await renderScenes(); } catch (e) { console.warn('[tutorial] repaint failed', e); }
        }
      } catch (e) { console.warn('[tutorial] apply regions failed', e); }
    }

    function _showMainTutStep(idx) {
      _tutCleanup();
      var step = _tutSteps[idx];
      if (!step) { _closeMainTutorial(); return; }

      // Clear a leftover search first, then show the step once the full grid has
      // re-rendered, so its highlight lands on the real folder header.
      if (step.clearSearch) {
        var searchIn = document.getElementById('search');
        if (searchIn && searchIn.value.trim()) {
          searchIn.value = '';
          searchIn.blur();
          var cleared = (typeof smartSearchOnInput === 'function') ? smartSearchOnInput() : null;
          Promise.resolve(cleared).catch(function() {}).then(function() {
            setTimeout(function() { if (_tutStep === idx) _showMainTutStep(idx); }, 150);
          });
          return;
        }
      }

      var overlay = _tutEl('#tutorialOverlay');
      var hl      = _tutEl('#tutorialHighlight');
      var card    = _tutEl('#tutorialCard');
      var nudge   = _tutEl('#tutorialNudge');
      var nextBtn = _tutEl('#tutorialNext');
      var bodyEl  = _tutEl('#tutorialBody');

      card.classList.remove('tut-card-workflow', 'tut-card-editor', 'tut-card-region');

      if (step.setupAction === 'expandShortcuts') {
        var legend = document.getElementById('sceneShortcutLegend');
        if (legend && legend.classList.contains('hidden')) {
          var shortcutToggleBtn = document.getElementById('sceneShortcutBtn');
          if (shortcutToggleBtn) shortcutToggleBtn.click();
        }
      }

      _tutEl('#tutorialCounter').textContent = T('Step {step} of {total}', { step: idx + 1, total: _tutSteps.length });
      _tutEl('#tutorialTitle').innerHTML = step.title;

      if (step.customBody === 'workflowCard') {
        card.classList.add('tut-card-workflow');
        _renderTutWorkflowCard(bodyEl);
      } else if (step.customBody === 'editorPicker') {
        card.classList.add('tut-card-editor');
        _renderTutEditorPicker(bodyEl, async function(key, btnEl) {
          bodyEl.querySelectorAll('.tut-editor-btn').forEach(function(b) {
            b.classList.toggle('selected', b === btnEl);
            b.disabled = true;
          });
          if (key === '__other') {
            try { showSettings(); } catch (_) {}
            var dlg2 = document.getElementById('settingsDlg');
            var onClose = function() {
              if (dlg2) dlg2.removeEventListener('close', onClose);
              setTimeout(function() { _tutAdvance(); }, 250);
            };
            if (dlg2) dlg2.addEventListener('close', onClose);
            else setTimeout(function() { _tutAdvance(); }, 400);
          } else {
            await _applyChosenEditor(key);
            setTimeout(function() { _tutAdvance(); }, 350);
          }
        });
      } else if (step.customBody === 'regionPicker') {
        card.classList.add('tut-card-region');
        _renderTutRegionPicker(bodyEl, idx);
      } else {
        bodyEl.innerHTML = step.body || '';
        // Steps can name keys by action (data-keys) so they show the user's own bindings.
        if (window.KestrelKeys) KestrelKeys.paint(bodyEl);
      }

      // Optional inline footer link (e.g. Basics → Advanced)
      if (step.inlineFooter === 'advancedLink') {
        var foot = document.createElement('div');
        foot.className = 'tut-inline-foot';
        foot.innerHTML = T('Want the deep dive? <a href="#" id="tutStartAdvancedLink">Open the Advanced Tutorial</a>');
        bodyEl.appendChild(foot);
        var ln = foot.querySelector('#tutStartAdvancedLink');
        if (ln) ln.addEventListener('click', function(ev) {
          ev.preventDefault();
          _closeMainTutorial();
          setTimeout(function() { startMainTutorial('advanced', 0); }, 120);
        });
      }

      nudge.textContent = step.nudge || '';
      nudge.classList.toggle('hidden', !step.nudge);

      var dotsCont = _tutEl('#tutorialProgress');
      dotsCont.innerHTML = '';
      _tutSteps.forEach(function(_, i) {
        var d = document.createElement('div');
        d.className = 'tutorial-dot' + (i === idx ? ' active' : '');
        dotsCont.appendChild(d);
      });

      _tutEl('#tutorialBack').disabled = (idx === 0);
      var isLast = (idx === _tutSteps.length - 1);
      nextBtn.textContent = isLast ? T('Finish ✓') : T('Next →');

      var hasWaitFor = !!step.waitFor || !!(step.waitForChain && step.waitForChain.length);
      // customBody === 'editorPicker' manages its own advance via buttons.
      var customManagesAdvance = (step.customBody === 'editorPicker');
      nextBtn.style.display = (hasWaitFor || customManagesAdvance) ? 'none' : '';

      var target = step.target ? document.querySelector(step.target) : null;

      var _inDialogActive = false;
      if (step.inDialog) {
        var dlg = document.getElementById('sceneDlg');
        if (!dlg || !dlg.open) {
          bodyEl.insertAdjacentHTML('beforeend', '<br><br><span style="color:var(--brand);font-weight:600" data-i18n>Open a scene first, then this step will highlight the right element.</span>');
          nudge.classList.add('hidden');
          nextBtn.style.display = '';  // show Next even if waitFor was set
          target = null;
          hasWaitFor = false;
        } else {
          _inDialogActive = true;
          _tutInDialog = true;
          if (card.parentElement !== dlg) { dlg.appendChild(card); }
          overlay.style.display = 'none';
        }
      }

      // Generalized multi-target highlight (replaces the old single highlightFirst)
      var extraTargets = [];
      if (step.highlightFirst) extraTargets.push(step.highlightFirst);
      if (Array.isArray(step.highlightAlso)) extraTargets = extraTargets.concat(step.highlightAlso);
      if (!_inDialogActive) {
        extraTargets.forEach(function(sel) {
          var el = document.querySelector(sel);
          if (el) el.classList.add('highlight-target');
        });
      }

      if (!target || (target.offsetWidth === 0 && target.offsetHeight === 0)) {
        hl.style.display = 'none';
        overlay.classList.add('has-backdrop');
        card.style.transform = 'translate(-50%, -50%)';
        card.style.top  = '50%';
        card.style.left = '50%';
      } else {
        hl.style.display = _inDialogActive ? 'none' : '';
        overlay.classList.remove('has-backdrop');
        card.style.transform = '';

        target.classList.add('highlight-target');

        var pad = 8;
        var r = target.getBoundingClientRect();
        if (!_inDialogActive) {
          hl.style.top    = (r.top  - pad) + 'px';
          hl.style.left   = (r.left - pad) + 'px';
          hl.style.width  = (r.width  + pad * 2) + 'px';
          hl.style.height = (r.height + pad * 2) + 'px';
        }

        var pos    = step.position || 'right';
        var margin = 18;
        var vw     = window.innerWidth;
        var vh     = window.innerHeight;
        var cw     = (card.offsetWidth || 380) + margin;
        var ch     = card.offsetHeight || 220;
        var topV, leftV;
        if (pos === 'right')        { leftV = r.right + margin;                  topV = r.top + r.height / 2 - ch / 2; }
        else if (pos === 'left')    { leftV = r.left - cw - margin;              topV = r.top + r.height / 2 - ch / 2; }
        else if (pos === 'bottom')  { leftV = r.left + r.width / 2 - cw / 2;     topV = r.bottom + margin; }
        else if (pos === 'top-left'){ leftV = r.left;                            topV = r.top - ch - margin; }
        else                         { leftV = r.left + r.width / 2 - cw / 2;    topV = r.top - ch - margin; } // 'top'
        leftV = Math.max(margin, Math.min(leftV, vw - cw - margin));
        topV  = Math.max(margin, Math.min(topV,  vh - ch - margin));
        card.style.left = leftV + 'px';
        card.style.top  = topV  + 'px';
      }

      // ---- Interactive waitFor / waitForChain ----
      if (hasWaitFor) {
        if (step.waitForChain && step.waitForChain.length) {
          _tutChainIdx = 0;
          var installChain;
          installChain = function() {
            if (_tutChainIdx >= step.waitForChain.length) { _tutAdvance(); return; }
            var key = step.waitForChain[_tutChainIdx];
            _tutCleanupFn = _installTutWaitFor(key, function() {
              if (_tutCleanupFn) { _tutCleanupFn(); _tutCleanupFn = null; }
              _tutChainIdx++;
              installChain();
            });
          };
          installChain();
        } else if (step.waitFor) {
          _tutCleanupFn = _installTutWaitFor(step.waitFor, function() { _tutAdvance(); });
        }
      }
    }

    async function _handleLoadSamplesOnNext() {
      var bodyEl = _tutEl('#tutorialBody');
      var nextBtn = _tutEl('#tutorialNext');
      var backBtn = _tutEl('#tutorialBack');
      var skipBtn = _tutEl('#tutorialSkip');
      nextBtn.disabled = true; backBtn.disabled = true; skipBtn.disabled = true;
      var loading = document.createElement('div');
      loading.className = 'tut-loading';
      loading.innerHTML = '<span class="tut-spinner"></span> ' + escapeHtml(T('Loading sample photos…'));
      bodyEl.appendChild(loading);
      try {
        await _autoLoadSamples();
      } finally {
        nextBtn.disabled = false; backBtn.disabled = false; skipBtn.disabled = false;
      }
      _tutStep++;
      _showMainTutStep(_tutStep);
    }

    function _tutAdvance() {
      var cur = _tutSteps[_tutStep];
      if (cur && cur.loadSamplesOnNext && !_tutSampleLoaded) {
        _handleLoadSamplesOnNext();
        return;
      }
      if (cur && cur.customBody === 'regionPicker') {
        var fromStep = _tutStep;
        var nb = _tutEl('#tutorialNext');
        if (nb) nb.disabled = true;
        _applyChosenRegions(_tutEl('#tutorialBody')).then(function() {
          if (nb) nb.disabled = false;
          if (_tutStep !== fromStep || !_tutBranch) return;
          _tutStep++;
          if (_tutStep >= _tutSteps.length) _closeMainTutorial();
          else _showMainTutStep(_tutStep);
        });
        return;
      }
      _tutStep++;
      if (_tutStep >= _tutSteps.length) {
        _closeMainTutorial();
      } else {
        _showMainTutStep(_tutStep);
      }
    }

    function _tutGoBack() {
      if (_tutStep > 0) { _tutStep--; _showMainTutStep(_tutStep); }
    }

    // Load sample photos (once per session). Returns when samples are ready.
    async function _autoLoadSamples() {
      if (_tutSampleLoaded) return;
      if (!hasPywebviewApi) { _tutSampleLoaded = true; return; }
      try {
        var res = await window.pywebview.api.get_sample_sets_paths();
        if (res && res.success && res.paths && res.paths.length > 0) {
          _tutSampleLoaded = true;
          var sampleParent = res.paths[0].replace(/[/\\][^/\\]+$/, '');
          try { await scanFolderTree(sampleParent); } catch (e) { console.warn('[tutorial] scanFolderTree:', e); }
          try { await loadMultipleFolders(res.paths); }
          catch (e) { console.warn('[tutorial] loadMultipleFolders:', e); }
          await new Promise(function(r) { setTimeout(r, 500); });
        } else {
          console.warn('[tutorial] No sample sets found');
        }
      } catch (e) {
        console.warn('[tutorial] _autoLoadSamples error:', e);
      }
    }

    // Chooser dialog: click Tutorial button (or Welcome Start Tutorial) to pick branch.
    function openTutorialChooser() {
      var dlg = document.getElementById('tutorialChooserDlg');
      if (!dlg) { startMainTutorial('basics', 0); return; }
      try { dlg.showModal(); } catch (_) { try { dlg.show(); } catch(__) {} }
    }
    // Expose on window so inline onclick handlers can reach it.
    window.openTutorialChooser = openTutorialChooser;
    window.startMainTutorial = startMainTutorial;

    var _tutChooserDlg = document.getElementById('tutorialChooserDlg');
    if (_tutChooserDlg) {
      var _chooseBasics = _tutChooserDlg.querySelector('#tutChooseBasics');
      var _chooseAdv    = _tutChooserDlg.querySelector('#tutChooseAdvanced');
      var _chooseCancel = _tutChooserDlg.querySelector('#tutChooseCancel');
      if (_chooseBasics) _chooseBasics.addEventListener('click', function() {
        try { _tutChooserDlg.close(); } catch (_) {}
        startMainTutorial('basics', 0);
      });
      if (_chooseAdv) _chooseAdv.addEventListener('click', function() {
        try { _tutChooserDlg.close(); } catch (_) {}
        startMainTutorial('advanced', 0);
      });
      if (_chooseCancel) _chooseCancel.addEventListener('click', function() {
        try { _tutChooserDlg.close(); } catch (_) {}
      });
    }

    var helpBtnMain = document.getElementById('helpBtnMain');
    if (helpBtnMain) {
      helpBtnMain.addEventListener('click', function() { openTutorialChooser(); });
    }

    _tutEl('#tutorialNext').addEventListener('click', _tutAdvance);
    _tutEl('#tutorialBack').addEventListener('click', _tutGoBack);
    _tutEl('#tutorialSkip').addEventListener('click', function() {
      _closeMainTutorial();
    });

    // Escape closes tutorial
    document.addEventListener('keydown', function(ev) {
      if (!_tutEl('#tutorialOverlay').classList.contains('active')) return;
      if (!_tutBranch) return;
      if (ev.key === 'Escape') { _closeMainTutorial(); }
    });

    // Welcome panel Tutorial link
    var welcomeTutLink = document.getElementById('welcomeTutorialLink');
    if (welcomeTutLink) {
      welcomeTutLink.addEventListener('click', function(e) {
        e.preventDefault();
        openTutorialChooser();
      });
    }

    // Auto-start tutorial on first launch (pywebview mode only) — Basics branch.
    (async function() {
      if (!hasPywebviewApi) return;
      await new Promise(function(r) { setTimeout(r, 800); });
      var seen = await checkMainTutorialSeen();
      if (!seen) {
        startMainTutorial('basics', 0);
      }
    })();

