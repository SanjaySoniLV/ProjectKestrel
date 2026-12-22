"""When Kestrel asks for feedback, a donation or a story (js/asks.js).

Runs the real module in Node: the date rules through the pure helpers, and the
"only when someone is there" behaviour through a stubbed page with a fake clock.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import settings_utils

pytestmark = pytest.mark.unit

ANALYZER = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")

_HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');

function page(opts) {
  const s = { settings: { ask_history: opts.hist || {} }, cards: [], events: [], opened: [], links: [], busy: !!opts.busy, now: opts.now };
  const handlers = {}; let timers = [];
  class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [s.now + 'T12:00:00'])); } }
  const ctx = vm.createContext({
    T: globalThis.T, console, Date: FakeDate,
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    getSetting: (k, d) => (k in s.settings ? s.settings[k] : d),
    mergeSetting: (k, v) => { s.settings[k] = v; },
    recordDonateEvent: async (e, m, k) => { s.events.push(e + ':' + k); },
    openSupportLink: async (from) => { s.links.push(from); },
    openFeedbackDialog: (t) => { s.opened.push(t); },
    canShowDonate: async () => opts.canDonate !== false,
    showToast: () => {},
    document: {
      addEventListener: (n, f) => { handlers[n] = f; },
      querySelector: () => (s.busy ? {} : null),
      body: { classList: { contains: () => false } },
    },
    window: { pywebview: { api: { open_url: async (u) => { s.links.push(u); return { success: true }; } } },
      KestrelPerchNudge: { build: () => 'animation' },
      KestrelNotice: { isOpen: () => false, show: (o) => { s.cards.push(o); return true; } } },
  });
  vm.runInContext(src, ctx);
  s.asks = ctx.window.KestrelAsks;
  s.flush = async () => { const t = timers; timers = []; t.forEach((f) => f()); await new Promise((r) => setImmediate(r)); };
  s.click = async () => { handlers.pointerdown(); await s.flush(); };
  return s;
}
const A = page({ now: '2027-01-01' }).asks;
(async () => { console.log(JSON.stringify(await eval('(async () => {' + process.argv[2] + '})()'))); })()
  .catch((e) => { console.error(e); process.exit(1); });
"""


def js(body: str):
    if NODE is None:
        pytest.skip("node not installed")
    res = subprocess.run([NODE, "-e", _HARNESS, str(ANALYZER / "js" / "asks.js"), body],
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _hist(days, first="2027-01-01", **kw):
    return json.dumps({"first_day": first, "used_days": [f"d{i}" for i in range(days)], **kw})


@pytest.mark.parametrize("days, today, can_donate, expected", [
    (2, "2027-01-02", True, ""),             # too early for anything
    (3, "2027-01-03", True, "feedback"),
    (5, "2027-01-20", True, "feedback"),     # feedback was never asked, and goes first
])
def test_first_asks(days, today, can_donate, expected):
    assert js(f"return A.dueKind({_hist(days)}, '{today}', {json.dumps(can_donate)})") == expected


def test_donation_waits_for_a_month_and_a_donation_page():
    h = _hist(6, next_feedback="2027-07-04", next_perch="2027-07-04")
    assert js(f"return A.dueKind({h}, '2027-01-30', true)") == ""
    assert js(f"return A.dueKind({h}, '2027-01-31', true)") == "donate"
    assert js(f"return A.dueKind({h}, '2027-01-31', false)") == ""


def test_a_year_of_daily_use_asks_each_kind_about_every_six_months():
    asked = js("""
      let h = {}, out = [];
      for (let i = 0, d = '2027-01-01'; i < 365; i++, d = A.addDays(d, 1)) {
        h = A.afterUse(h, d);
        const k = A.dueKind(h, d, true);
        if (k) { h = A.afterShown(h, d, k); out.push([i, k]); }
      }
      return out;""")
    assert [k for _, k in asked] == ["feedback", "donate", "perch", "story"] * 2
    days = [i for i, _ in asked]
    assert days[0] == 2 and all(b - a >= 30 for a, b in zip(days, days[1:], strict=False))
    assert all(days[i + 4] - days[i] >= 182 for i in range(4))


def test_donating_holds_donation_asks_for_six_months():
    h = f"A.afterDonated({_hist(6, next_feedback='2028-01-01', next_perch='2028-01-01')}, '2027-02-01')"
    assert js(f"return [A.dueKind({h}, '2027-08-01', true), A.dueKind({h}, '2027-08-02', true)]") == ["", "donate"]
    assert js(f"return [A.donatedRecently({h}, '2027-08-01'), A.donatedRecently({h}, '2027-08-02')]") == [True, False]


def test_a_date_written_by_a_wrong_clock_does_not_block_asks_for_years():
    h = _hist(3, last_ask="2035-01-01", next_feedback="2035-07-02")
    assert js(f"return A.dueKind({h}, '2027-01-03', true)") == "feedback"


def test_card_waits_for_a_click_and_a_free_screen():
    r = js(f"""
      const p = page({{ now: '2027-01-05', hist: {_hist(3)}, busy: true }});
      p.asks.start(); await p.flush();
      const idle = p.cards.length;
      await p.click();
      const busy = p.cards.length;
      p.busy = false; await p.click();
      const free = p.cards.length;
      await p.click();
      p.cards[0].buttons[0].onClick();
      return {{ idle, busy, free, total: p.cards.length, opened: p.opened, events: p.events,
               last: p.settings.ask_history.last_ask, next: p.settings.ask_history.next_feedback }};""")
    assert (r["idle"], r["busy"], r["free"], r["total"]) == (0, 0, 1, 1)
    assert r["opened"] == ["suggestion"]
    assert r["events"] == ["ask_shown:feedback", "ask_yes:feedback"]
    assert (r["last"], r["next"]) == ("2027-01-05", "2027-07-06")


def test_already_donated_is_remembered():
    r = js(f"""
      const p = page({{ now: '2027-03-01', hist: {_hist(6, next_feedback='2027-07-01')} }});
      p.asks.start(); await p.flush(); await p.click();
      p.cards[0].buttons[2].onClick();
      return {{ events: p.events, donated: p.asks.hasDonatedRecently() }};""")
    assert r == {"events": ["ask_shown:donate", "ask_donated:donate"], "donated": True}


@pytest.mark.parametrize("can_donate, url", [
    (True, "https://projectkestrel.org/perch/"),
    (False, "https://perch.projectkestrel.org/"),   # the other page mentions donations
])
def test_perch_card_opens_a_page_the_build_may_link_to(can_donate, url):
    r = js(f"""
      const p = page({{ now: '2027-03-01', canDonate: {json.dumps(can_donate)},
                       hist: {_hist(6, next_feedback='2027-07-01', next_donate='2027-08-01')} }});
      p.asks.start(); await p.flush(); await p.click();
      p.cards[0].buttons[0].onClick(); await p.flush();
      return {{ media: p.cards[0].media, links: p.links, events: p.events, next: p.settings.ask_history.next_perch }};""")
    assert r == {"media": "animation", "links": [url], "events": ["ask_shown:perch", "ask_yes:perch"],
                 "next": "2027-08-30"}


def test_someone_who_opens_share_with_perch_is_not_told_about_it():
    h = _hist(6, next_feedback="2027-08-01", next_donate="2027-08-01")
    assert js(f"return A.dueKind({h}, '2027-03-01', true)") == "perch"
    assert js(f"return A.dueKind(A.afterAnswered({h}, '2027-02-28', 'perch'), '2027-03-01', true)") == ""


def test_milestone_shares_the_thirty_day_gap():
    body = """
      const p = page({{ now: '2027-03-01', hist: {hist} }});
      let shown = 0;
      p.asks.start(); await p.flush();
      p.asks.offerMilestone(() => {{ shown++; return true; }});
      const before = shown;
      await p.click(); await p.click();
      return {{ before, shown, cards: p.cards.length, last: p.settings.ask_history.last_ask }};"""
    recent = js(body.format(hist=_hist(3, last_ask="2027-02-10")))
    assert recent == {"before": 0, "shown": 0, "cards": 0, "last": "2027-02-10"}
    # The pop-up takes the turn, so the feedback card that was also due waits.
    due = js(body.format(hist=_hist(3)))
    assert due == {"before": 0, "shown": 1, "cards": 0, "last": "2027-03-01"}


def test_ask_history_is_sanitized():
    clean = settings_utils._sanitize_settings_payload
    good = {"first_day": "2027-01-01", "last_ask": "2027-02-01", "next_perch": "2027-08-01", "used_days": ["2027-01-01"]}
    assert clean({"ask_history": good})["ask_history"] == good
    bad = {"first_day": "soon", "donated": 5, "extra": "x", "used_days": ["2027-01-01", 3, "x"] + ["2027-01-02"] * 20}
    assert clean({"ask_history": bad})["ask_history"] == {"used_days": ["2027-01-01"] + ["2027-01-02"] * 9}
    assert clean({"ask_history": "junk"})["ask_history"] == {}
