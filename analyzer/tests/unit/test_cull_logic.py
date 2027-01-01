"""Cull mode's starting picks and strip order (js/cull-logic.js), run under node."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.skipif(shutil.which("node") is None, reason="no node runtime")]

_LOGIC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "js", "cull-logic.js")


def _run(body: str):
    script = textwrap.dedent(
        """
        const fs = require('fs');
        global.window = global;
        eval(fs.readFileSync(process.argv[1], 'utf8'));
        const L = window.KestrelCullLogic;
        const P = (key, q, extra = {}) => ({ key, q, manual: null, fav: false, time: NaN, ...extra });
        const plan = (...a) => { const r = L.planScene(...a); return { ...r, decisions: Object.fromEntries(r.decisions) }; };
        const out = (() => {
        """
    ) + textwrap.dedent(body) + "\n})();\nconsole.log(JSON.stringify(out));\n"
    res = subprocess.run([shutil.which("node"), "-e", script, _LOGIC], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


RULES = "{ threshold: 0.5, min_per_scene: 1, no_bird: 'reject' }"


def test_threshold_splits_the_pool_and_orders_the_strip():
    out = _run(f"""
        return plan([P('a', 0.3), P('b', 0.9), P('c', 0.6), P('d', null)], {RULES}, null, 'quality');
    """)
    assert out["decisions"] == {"b": "accept", "c": "accept", "a": "reject", "d": "reject"}
    assert out["order"] == ["b", "c", "a", "d"]
    assert out["divider"] == 2


def test_accept_at_least_tops_up_sharpest_first():
    out = _run(f"return plan([P('a', 0.2), P('b', 0.3)], {RULES}, null, 'quality');")
    assert out["decisions"] == {"b": "accept", "a": "reject"}


def test_user_decisions_are_kept_and_count_toward_the_minimum():
    out = _run(f"""
        return plan([P('a', 0.2, {{ manual: 'accept' }}), P('b', 0.3), P('c', 0.95, {{ manual: 'reject' }})],
                    {RULES}, null, 'quality');
    """)
    assert out["decisions"] == {"b": "reject"}
    assert out["order"] == ["a", "b", "c"]
    assert out["divider"] == 1


def test_favorites_always_start_accepted():
    out = _run(f"return plan([P('a', 0.9), P('b', 0.1, {{ fav: true }})], {RULES}, 0, 'quality');")
    assert out["decisions"] == {"b": "accept", "a": "reject"}


def test_keep_at_most_caps_accepts_but_keeps_favorites():
    out = _run("""
        const R = { threshold: 0.5, min_per_scene: 1, max_per_scene: 2, no_bird: 'reject' };
        return [plan([P('a', 0.9), P('b', 0.8), P('c', 0.7), P('d', 0.6)], R, null, 'quality').decisions,
                plan([P('a', 0.9, { manual: 'accept' }), P('b', 0.8), P('c', 0.7)], R, null, 'quality').decisions,
                plan([P('a', 0.9), P('b', 0.8), P('c', 0.1, { fav: true }), P('d', 0.2, { fav: true }),
                      P('e', 0.3, { fav: true })], R, null, 'quality').decisions,
                plan([P('a', 0.9), P('b', 0.8), P('c', 0.7)], { ...R, max_per_scene: 0 }, null, 'quality').decisions];
    """)
    assert out[0] == {"a": "accept", "b": "accept", "c": "reject", "d": "reject"}
    assert out[1] == {"b": "accept", "c": "reject"}
    assert sorted(k for k, v in out[2].items() if v == "accept") == ["c", "d", "e"]
    assert set(out[3].values()) == {"accept"}


def test_cut_overrides_threshold_and_no_bird_rule_applies():
    out = _run("""
        return plan([P('a', 0.9), P('b', 0.8), P('c', 0.7), P('d', null)],
                    { threshold: 0.5, min_per_scene: 1, no_bird: 'accept' }, 1, 'quality');
    """)
    assert out["decisions"] == {"a": "accept", "b": "reject", "c": "reject", "d": "accept"}


def test_capture_order_has_no_divider():
    out = _run(f"return plan([P('b', 0.9, {{ time: 2 }}), P('a', 0.1, {{ time: 1 }})], {RULES}, null, 'time');")
    assert out["order"] == ["a", "b"] and out["divider"] is None


def test_next_threshold_and_snapping_use_star_edges():
    out = _run("""
        const e = { two: 0.15, three: 0.4, four: 0.6, five: 0.85 };
        return [L.nextThreshold(0.5, e), L.nextThreshold(0.9, e), L.snapToEdge(0.47, e), L.starFor(0.61, e),
                L.cutFromLeftKeys([P('a', 0.9), P('b', 0.5), P('c', 0.1)], ['a', 'b'])];
    """)
    assert out == [0.6, 0.95, 0.4, 4, 2]


def test_strip_layout_fits_three_rows_then_scrolls():
    out = _run("return [L.stripLayout(6, 900, 80, 140, 8), L.stripLayout(60, 900, 80, 140, 8)];")
    assert out[0]["rows"] == 1 and out[0]["scroll"] is False and out[0]["w"] == 140
    assert out[1]["scroll"] is True and out[1]["w"] == 80


def test_bands_name_the_groups_of_the_quality_order():
    out = _run(f"""
        return plan([P('a', 0.44, {{ manual: 'accept' }}), P('b', 0.93), P('c', 0.2),
                     P('d', 0.95, {{ manual: 'reject' }}), P('e', null)], {RULES}, null, 'quality');
    """)
    assert out["order"] == ["a", "b", "c", "d", "e"]
    assert out["bands"] == [
        {"id": "yours-accept", "start": 0, "count": 1},
        {"id": "kestrel", "start": 1, "count": 2},
        {"id": "yours-reject", "start": 3, "count": 1},
        {"id": "no-bird", "start": 4, "count": 1},
    ]


def test_bands_skip_empty_groups_and_capture_order_has_none():
    out = _run(f"return plan([P('a', 0.3), P('b', 0.9)], {RULES}, null, 'quality');")
    assert out["bands"] == [{"id": "kestrel", "start": 0, "count": 2}]
    out = _run(f"return plan([P('a', 0.3, {{ manual: 'accept' }})], {RULES}, null, 'time');")
    assert out["bands"] is None


def test_reject_undecided_keeps_the_users_decisions_and_favorites():
    out = _run("""
        return L.undecidedKeys([
          P('auto', 0.9), P('blank', 0.2), P('kept', 0.1, { manual: 'accept' }),
          P('gone', 0.8, { manual: 'reject' }), P('fav', 0.3, { fav: true }), P('nobird', null),
        ]);
    """)
    assert out == ["auto", "blank", "nobird"]


def test_reject_undecided_with_everything_decided_rejects_nothing():
    out = _run("return L.undecidedKeys([P('a', 0.5, { manual: 'accept' }), P('b', 0.4, { fav: true })]);")
    assert out == []


def test_scene_changes_tell_new_grown_reshaped_and_gone_scenes():
    out = _run("""
        return L.sceneChanges(
          { 1: ['a', 'b'], 2: ['c'], 3: ['d', 'e'], 5: ['f'] },
          { 1: ['a', 'b'], 2: ['c', 'x'], 3: ['d'], 4: ['y'], 6: ['f'] },
        );
    """)
    assert out == {"added": ["4", "6"], "changed": ["2", "3"], "grown": ["2"], "gone": ["5"]}


def test_stay_on_follows_the_selected_photo():
    out = _run("""
        const after = { 1: ['a'], 4: ['b', 'c'] };
        return [L.stayOn('1', 'a', after), L.stayOn('2', 'b', after), L.stayOn('1', 'b', after),
                L.stayOn('1', 'gone', after), L.stayOn('9', 'gone', after), L.stayOn('1', null, after)];
    """)
    assert out == ["1", "4", "4", "1", None, "1"]
