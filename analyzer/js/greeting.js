// The start screen's heading: a different birding greeting on each launch.
// Someone who has never opened a folder sees the plain welcome from the HTML,
// which says what the app is; everyone else has photos to come back to.
(function () {
  'use strict';

  const ANYTIME = [
    T('Happy birding!'),
    T('Another birding adventure?'),
    T('Found a lifer?'),
    T('Revisit your outings'),
    T('Seen anything good?'),
    T('How was the light today?'),
    T('Back from the field?'),
  ];
  const EARLY = T('Up with the birds?');
  const SPRING = T('Enjoying spring migration?');
  const FALL = T('Enjoying fall migration?');

  // Longest wait for the settings before the heading shows anyway.
  const SETTLE_MS = 1500;

  // Time zones where spring and fall migration fall in the months below: Europe,
  // the United States and Canada. The time zone is the only hint of where
  // someone is, and it never leaves the computer.
  const MIGRATION_ZONES = new RegExp('^(Europe/|America/(' + [
    'New_York', 'Detroit', 'Indiana', 'Kentucky', 'Chicago', 'Menominee', 'North_Dakota', 'Denver', 'Boise',
    'Phoenix', 'Los_Angeles', 'Anchorage', 'Juneau', 'Toronto', 'Montreal', 'Winnipeg', 'Regina', 'Edmonton',
    'Vancouver', 'Halifax', 'Moncton', 'St_Johns', 'Whitehorse',
  ].join('|') + ')(/|$))');

  function migration(now, zone) {
    if (!MIGRATION_ZONES.test(zone)) return null;
    const day = (now.getMonth() + 1) * 100 + now.getDate();
    if (day >= 315 && day <= 531) return SPRING;
    if (day >= 815 && day <= 1031) return FALL;
    return null;
  }

  /** Every greeting that makes sense at `now` in `zone`. */
  function choices(now, zone) {
    const list = ANYTIME.slice();
    const season = migration(now, zone);
    if (season) list.push(season);
    if (now.getHours() >= 5 && now.getHours() < 9) list.push(EARLY);
    return list;
  }

  /** The greeting for this launch, or null to keep the plain welcome. */
  function pick(settings, now, zone, random) {
    const recents = settings && settings.folder_recents;
    if (!Array.isArray(recents) || !recents.length) return null;
    const list = choices(now, zone);
    return list[Math.floor(random * list.length)];
  }

  async function readSettings() {
    await waitForPywebview();
    const res = await window.pywebview.api.get_settings();
    return res && res.settings;
  }

  // The heading stays invisible until the choice is made, so the welcome text
  // never flashes before a greeting. Once shown it does not change.
  async function start() {
    const heading = document.getElementById('welcomeGreeting');
    if (!heading) return;
    heading.classList.add('is-choosing');
    const timeout = new Promise((resolve) => setTimeout(resolve, SETTLE_MS, null));
    try {
      const settings = await Promise.race([readSettings(), timeout]);
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
      const text = pick(settings, new Date(), zone, Math.random());
      if (text) heading.textContent = text;
    } catch (e) {
      console.warn('[greeting] settings unavailable, keeping the welcome text:', e);
    }
    heading.classList.remove('is-choosing');
  }

  window.KestrelGreeting = { choices, pick };
  void start();
})();
