// Custom scenes: the scene viewer showing a hand-picked set of photos instead
// of one analysed scene, e.g. every favorite in a folder. The rows are the
// folder's real rows, so accept / reject, stars and hearts made here are
// saved as usual. The set has no tags, name or split of its own, keeps the
// order it was given (the quality / capture order toggle is off), and offers
// "View in scene" to jump to the photo's real scene.
//
//   KestrelCustomScene.open({ key, title, rows, startIndex })
//
// `key` names the set (e.g. 'favorites:<folder>'); `title` is shown in the
// top bar. Future presentations (video scenes, search picks) can reuse this.
(function () {
  const TEXT = {
    viewInScene: T('View in scene'),
    viewInSceneTitle: T('Open the scene this photo belongs to'),
    photos: (n) => T.n(n, '{n} photo', '{n} photos'),
  };
  const DLG_CLASS = 'is-custom-scene';

  /** The analysed scene that holds ``row``, or null. */
  function sceneOfRow(row) {
    return (typeof scenes !== 'undefined' ? scenes : []).find(s => (s.images || []).includes(row)) || null;
  }

  function viewInSceneButton() {
    let btn = document.getElementById('sceneViewInSceneBtn');
    if (btn) return btn;
    const anchor = document.getElementById('sceneTopbarTitle');
    if (!anchor) return null;
    btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'sceneViewInSceneBtn';
    btn.className = 'k-btn k-btn--quiet k-btn--sm scene-view-in-scene-btn';
    btn.textContent = TEXT.viewInScene;
    btn.title = TEXT.viewInSceneTitle;
    btn.addEventListener('click', () => { void viewCurrentInScene(); });
    anchor.after(btn);
    return btn;
  }

  async function viewCurrentInScene() {
    const row = (typeof _currentScene !== 'undefined' && _currentScene?.custom)
      ? _currentScene.images[currentImageIndex] : null;
    const real = row && sceneOfRow(row);
    if (!real) return;
    document.getElementById('closeDlg')?.click();
    await openSceneDialog(real.id, Math.max(0, real.images.indexOf(row)));
  }

  function setOrderToggleEnabled(on) {
    document.querySelectorAll('#sceneOrderToggle [data-order]').forEach(b => { b.disabled = !on; });
  }

  async function open({ key, title, rows, startIndex = 0 }) {
    const images = (rows || []).slice();
    if (!images.length) return;
    const dlg = document.getElementById('sceneDlg');
    const scene = {
      id: `custom:${key}`,
      custom: { key, title },
      images,
      sceneName: '',
      species: [],
      families: [],
      imageCount: images.length,
    };
    dlg?.classList.add(DLG_CLASS);
    viewInSceneButton();
    setOrderToggleEnabled(false);
    await openSceneDialog(scene, Math.min(Math.max(0, startIndex), images.length - 1));
    const titleEl = document.getElementById('sceneTopbarTitle');
    if (titleEl) titleEl.textContent = title + ' · ' + TEXT.photos(images.length);
  }

  // Leaving a custom scene (close, or View in scene) restores the normal viewer.
  document.getElementById('sceneDlg')?.addEventListener('close', () => {
    document.getElementById('sceneDlg').classList.remove(DLG_CLASS);
    setOrderToggleEnabled(true);
  });

  window.KestrelCustomScene = { open, sceneOfRow };
})();
