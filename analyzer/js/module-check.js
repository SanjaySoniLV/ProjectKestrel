// DevTools diagnostic: window.__kestrelModuleCheck() prints a table of each
// module's entry-point function and whether it is defined.
window.__kestrelModuleCheck = function () {
  var checks = [
    ['state.js',           'kdebug'],
    ['image-loader.js',    'lazyLoadImg'],
    ['auth.js',            'initPerchAuth'],
    ['blob-zoom.js',       'getBlobUrlForPath'],
    ['species.js',         'parseSecondarySpecies'],
    ['crop-data.js',       'getRowCropRecords'],
    ['scenes.js',          'aggregateScenes'],
    ['scene-grid.js',      'renderScenes'],
    ['scene-zoom.js',      'startSceneZoomPreview'],
    ['scene-dialog.js',    'openSceneDialog'],
    ['settings.js',        'loadSettings'],
    ['feedback-donate.js', 'openFeedbackDialog'],
    ['folder-tree.js',     'scanFolderTree'],
    ['analyze-dialog.js',  'openAnalyzeDialog'],
    ['queue.js',           'renderQueuePanel'],
    ['multi-folder.js',    'loadMultipleFolders'],
    ['perch.js',           '_perchOpenDialog'],
    ['cloud-retirement.js', 'KestrelCloudRetirement'],
    ['cloud-compute.js',   '_ccSubmitSelectedFolders'],
    ['legal-notice.js',    'KestrelLegalNotice'],
    ['event-wiring.js',    'openCullMode'],
    ['cull-mode.js',       'KestrelCullMode'],
    ['repair.js',          'openRepairDialog'],
    ['scene-regroup.js',   'openRegroupDialog'],
    ['folder-settings.js', 'openFolderSettingsDialog'],
    ['tutorial.js',        'startMainTutorial'],
    ['welcome.js',         'WELCOME_TIPS']
  ];
  var rows = checks.map(function (c) {
    var name = c[0], sym = c[1];
    var found = false;
    try { found = typeof eval(sym) !== 'undefined'; } catch (e) { found = false; }
    return { module: name, symbol: sym, loaded: found ? 'YES' : 'MISSING' };
  });
  var missing = rows.filter(function (r) { return r.loaded === 'MISSING'; });
  console.table(rows);
  if (missing.length === 0) {
    console.log('%c[Kestrel] All ' + rows.length + ' modules loaded.', 'color:#6ec16e;font-weight:bold;');
  } else {
    console.warn('[Kestrel] ' + missing.length + ' module(s) failed to load:', missing.map(function (m) { return m.module; }));
  }
  return { total: rows.length, missing: missing.length, rows: rows };
};
