// When Kestrel may show a card: asking for feedback, a donation or how someone
// uses the app, or telling them about Perch. All four share one schedule, so
// nobody gets two in a row, and a card appears only after a click or key press,
// never to an empty chair.
//
// The history lives in the ask_history setting: YYYY-MM-DD strings, sanitized by
// settings_utils._sanitize_ask_history.
//
// Exposes window.KestrelAsks. dueKind() and the after*() helpers read only their
// arguments, so they can be tested under Node.
(function () {
  'use strict';

  const SETTING = 'ask_history';
  const REPEAT_DAYS = 182;     // each kind, about every six months
  const GAP_DAYS = 30;         // between any two asks, milestone pop-up included
  const START_DELAY_MS = 8000; // leaves the corner to the Rewind notice at launch
  const PRESENT_DELAY_MS = 1500;

  // Days of use, and days since the first one, before each kind is first asked.
  // On a tie the earlier kind in this list goes first.
  const KINDS = [
    { kind: 'feedback', usedDays: 3, age: 0 },
    { kind: 'donate', usedDays: 5, age: 30 },
    { kind: 'perch', usedDays: 5, age: 0 },
    { kind: 'story', usedDays: 10, age: 0 },
  ];
  const MAX_USED_DAYS = 10;

  const TEXT = {
    feedback: {
      title: T('What should Kestrel do better?'),
      body: T('I build Kestrel on my own, and I read every message. Many suggestions ship in the app within a month, so please tell me what would help you.'),
      yes: T('Write to me'),
    },
    donate: {
      title: T('Kestrel is free because people donate.'),
      body: T('I’m a student and a bird photographer, and I build Kestrel on my own. If it has been useful to you, please consider donating.'),
      yes: T('Donate'),
    },
    perch: {
      title: T('Share your whole outing on Perch'),
      body: T('Send the whole timeline, not just your keepers. A perch is a free web page that shows every scene from your outing, in order.'),
      yes: T('Learn more'),
    },
    story: {
      title: T('How do you use Kestrel?'),
      body: T('I’d love to hear what you photograph and how Kestrel fits in. I read every message.'),
      yes: T('Tell my story'),
    },
    notNow: T('Not now'),
    alreadyDonated: T('I’ve already donated'),
    linkFailed: T('Could not open the link.'),
    thanks: T('Thank you for keeping Kestrel going!'),
  };

  // ── Schedule (pure) ─────────────────────────────────────────────────────

  function dayString(date) {
    const p = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
  }

  function _ms(day) { return Date.parse(day + 'T00:00:00Z'); }
  function addDays(day, n) { return new Date(_ms(day) + n * 86400000).toISOString().slice(0, 10); }
  function daysBetween(a, b) { return Math.round((_ms(b) - _ms(a)) / 86400000); }

  /** True when `day` is set and fewer than `n` days before `today`. A date in the
   *  future (the clock was wrong once) counts as not set. */
  function _within(day, today, n) {
    if (!day) return false;
    const d = daysBetween(day, today);
    return d >= 0 && d < n;
  }

  function gapOpen(hist, today) { return !_within(hist.last_ask, today, GAP_DAYS); }
  function donatedRecently(hist, today) { return _within(hist.donated, today, REPEAT_DAYS); }

  /** The kind of card to show today, or '' for none. */
  function dueKind(hist, today, canDonate) {
    if (!hist.first_day || !gapOpen(hist, today)) return '';
    const age = daysBetween(hist.first_day, today);
    const due = KINDS.filter((k) => {
      if (k.kind === 'donate' && (!canDonate || donatedRecently(hist, today))) return false;
      if ((hist.used_days || []).length < k.usedDays || age < k.age) return false;
      const next = hist['next_' + k.kind];
      return !next || next <= today || daysBetween(today, next) > REPEAT_DAYS;
    });
    // '' (never asked) sorts before any date, and sort() keeps the KINDS order on ties.
    due.sort((a, b) => (hist['next_' + a.kind] || '').localeCompare(hist['next_' + b.kind] || ''));
    return due.length ? due[0].kind : '';
  }

  function afterUse(hist, today) {
    const used = hist.used_days || [];
    const first = hist.first_day && hist.first_day <= today ? hist.first_day : today;
    const counted = used.includes(today) || used.length >= MAX_USED_DAYS;
    if (counted && first === hist.first_day) return hist;
    return { ...hist, used_days: counted ? used : [...used, today], first_day: first };
  }

  /** An ask counts as made once it is on screen, answered or not. */
  function afterShown(hist, today, kind) {
    return { ...afterAnswered(hist, today, kind), last_ask: today };
  }

  /** The person did this without (or after) being asked, so don't ask again soon. */
  function afterAnswered(hist, today, kind) {
    return { ...hist, ['next_' + kind]: addDays(today, REPEAT_DAYS) };
  }

  function afterDonated(hist, today) {
    return { ...afterAnswered(hist, today, 'donate'), donated: today };
  }

  // ── State ───────────────────────────────────────────────────────────────

  let pendingMilestone = null;  // shows the pop-up; returns true once it is open
  let armed = false;
  let timer = 0;
  let quietDay = '';            // the day already found to have nothing due

  function _today() { return dayString(new Date()); }
  function _history() {
    const v = getSetting(SETTING, null);
    return v && typeof v === 'object' ? v : {};
  }
  function _update(fn) {
    const before = _history();
    const after = fn(before);
    if (after !== before) mergeSetting(SETTING, after);
  }

  /** True while something else has the person's attention. */
  function _busy() {
    return !!document.querySelector('dialog[open], #tutorialOverlay.active, #legalNotice:not(.hidden)')
      || document.body.classList.contains('cull-mode-on')
      || !!window.__queueRunning
      || window.KestrelNotice.isOpen();
  }

  function _record(event, kind) { void recordDonateEvent(event, 0, kind); }

  /** The Kestrel website's Perch page mentions donations, so builds that may not
   *  link to a donation page open the Perch website instead. */
  async function _openPerchPage() {
    const url = await canShowDonate() ? 'https://projectkestrel.org/perch/' : 'https://perch.projectkestrel.org/';
    const r = await window.pywebview?.api?.open_url?.(url);
    if (!r?.success) showToast(TEXT.linkFailed, 5000);
  }

  function _answerYes(kind) {
    _record('ask_yes', kind);
    if (kind === 'donate') void openSupportLink('app_card');
    else if (kind === 'perch') void _openPerchPage();
    else openFeedbackDialog(kind === 'story' ? 'story' : 'suggestion');
  }

  function _showCard(kind) {
    const text = TEXT[kind];
    const later = () => _record('ask_later', kind);
    const buttons = [
      { label: text.yes, primary: true, cls: kind === 'donate' ? 'corner-notice-donate' : '', onClick: () => _answerYes(kind) },
      { label: TEXT.notNow, onClick: later },
    ];
    if (kind === 'donate') {
      buttons.push({
        label: TEXT.alreadyDonated,
        onClick: () => { _record('ask_donated', kind); noteDonated(); showToast(TEXT.thanks, 4000); },
      });
    }
    const media = kind === 'perch' ? window.KestrelPerchNudge.build() : null;
    if (!window.KestrelNotice.show({ title: text.title, body: text.body, media, buttons, onClose: later })) return;
    _update((hist) => afterShown(hist, _today(), kind));
    _record('ask_shown', kind);
  }

  async function _tryAsk() {
    const canDonate = await canShowDonate();
    if (_busy()) return;
    const today = _today();
    // One held back by the gap is offered again at the next launch.
    const show = pendingMilestone;
    pendingMilestone = null;
    if (show && gapOpen(_history(), today) && show()) {
      _update((hist) => ({ ...hist, last_ask: today }));
      return;
    }
    const kind = dueKind(_history(), today, canDonate);
    if (kind) _showCard(kind);
    else quietDay = today;
  }

  function _onPresent() {
    const today = _today();
    if (quietDay !== today) _update((hist) => afterUse(hist, today));
    if (timer || !armed || (quietDay === today && !pendingMilestone)) return;
    timer = setTimeout(() => { timer = 0; void _tryAsk(); }, PRESENT_DELAY_MS);
  }

  // ── API ─────────────────────────────────────────────────────────────────

  /** Call once the settings have been read from disk. */
  function start() {
    void canShowDonate();   // the top-strip button reads "Support" until this confirms a donation page
    document.addEventListener('pointerdown', _onPresent, true);
    document.addEventListener('keydown', _onPresent, true);
    setTimeout(() => { armed = true; }, START_DELAY_MS);
  }

  /** Hold a milestone pop-up until someone is there and the last ask is long enough ago. */
  function offerMilestone(show) { pendingMilestone = show; }

  function noteAnswered(kind) { _update((hist) => afterAnswered(hist, _today(), kind)); }
  function noteDonated() { _update((hist) => afterDonated(hist, _today())); }
  function hasDonatedRecently() { return donatedRecently(_history(), _today()); }

  window.KestrelAsks = {
    start, offerMilestone, noteAnswered, noteDonated, hasDonatedRecently,
    dueKind, gapOpen, donatedRecently, afterUse, afterShown, afterAnswered, afterDonated, addDays, dayString,
  };
})();
