// The short animation on the card that tells people about Perch (js/asks.js):
// a few keepers on a timeline, then every scene, then the page they become.
// The motion is CSS (css/dialogs/perch-nudge.css); this only builds the picture.
//
// Exposes window.KestrelPerchNudge.
(function () {
  'use strict';

  // One per picture in css/img/perch-nudge-scenes.jpg, from the bundled Houston sample set.
  const SCENE_TIMES = ['06:15', '06:17', '06:19', '07:35', '07:37', '07:39', '07:41', '09:05', '09:07', '09:09'];
  const KEEPERS = [1, 2, 4];
  const ON_PAGE = [1, 3, 5, 6, 9];

  const TEXT = {
    keepers: T('Just your keepers'),
    timeline: T('The whole timeline'),
    page: T('One page anyone can open'),
    outing: T('Spring migration in Houston'),
  };

  function h(cls, text) {
    const n = document.createElement('div');
    n.className = cls;
    if (text) n.textContent = text;
    return n;
  }

  function _photo(i) {
    const n = h('perch-nudge-photo');
    n.style.backgroundPosition = `${(i % 5) * 25}% ${i < 5 ? 0 : 100}%`;
    return n;
  }

  function _timeline() {
    const strip = h('perch-nudge-strip');
    SCENE_TIMES.forEach((time, i) => {
      const scene = h(KEEPERS.includes(i) ? 'perch-nudge-scene' : 'perch-nudge-scene perch-nudge-scene--rest');
      scene.style.setProperty('--i', i);
      const slot = h('perch-nudge-slot');
      slot.append(_photo(i));
      scene.append(slot, h('perch-nudge-time', time));
      strip.append(scene);
    });
    return strip;
  }

  function _page() {
    const page = h('perch-nudge-page');
    const cover = h('perch-nudge-cover');
    cover.append(h('perch-nudge-cover-photo'), h('perch-nudge-title', TEXT.outing));
    const row = h('perch-nudge-row');
    row.append(...ON_PAGE.map(_photo));
    page.append(h('perch-nudge-address', 'perch.projectkestrel.org'), cover, row);
    return page;
  }

  /** The animation, ready to put in a card. Hidden from screen readers: the
   *  card's own text says the same thing. */
  function build() {
    const root = h('perch-nudge');
    root.setAttribute('aria-hidden', 'true');
    const stage = h('perch-nudge-stage');
    stage.append(_timeline(), _page());
    const captions = h('perch-nudge-captions');
    for (const key of ['keepers', 'timeline', 'page']) {
      captions.append(h(`perch-nudge-caption perch-nudge-caption--${key}`, TEXT[key]));
    }
    root.append(stage, captions);
    return root;
  }

  window.KestrelPerchNudge = { build };
})();
