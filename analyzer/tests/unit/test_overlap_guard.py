"""Overlap goes off after a GPU failure, stays off for later runs, and comes back."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import overlap_guard as og  # noqa: E402
from kestrel_analyzer.ml import provider_coordinator as pc  # noqa: E402

pytestmark = pytest.mark.unit


def _guard(gpu=True, coord=None):
    log = []
    guard = og.OverlapGuard(gpu, coord, log.append)
    guard.log = log
    return guard


def _markers():
    return list(og._state_path().parent.glob(og._MARKER_PREFIX + "*"))


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(og.time, "time", lambda: now[0])
    return now


def test_a_clean_run_keeps_overlap_and_leaves_nothing_behind():
    guard = _guard()
    assert guard.allowed() and len(_markers()) == 1
    guard.finish()
    assert not _markers() and _guard().allowed()


def test_a_lost_gpu_switches_overlap_off_now_and_for_later_runs(monkeypatch):
    monkeypatch.setattr(pc, "gpu_providers", lambda: ["DmlExecutionProvider", "CPUExecutionProvider"])
    coord = pc.ProviderCoordinator(user_gpu_enabled=True)
    guard = _guard(coord=coord)
    coord.on_run_failure(RuntimeError("887A0005 The GPU device instance has been suspended."))
    assert not guard.allowed() and "887A0005" in guard.log[0]
    guard.finish()
    later = _guard()
    assert not later.allowed() and "887A0005" in later.log[0]


def test_one_vendor_model_failing_only_affects_this_run():
    guard = _guard()
    guard.gpu_failed("sam_enc: RuntimeError", lasting=False)
    assert not guard.allowed()
    guard.finish()
    assert _guard().allowed()


def test_pauses_get_longer_and_an_update_ends_them(clock, monkeypatch):
    for days in (1, 7):
        guard = _guard()
        guard.gpu_failed("lost", lasting=True)
        guard.gpu_failed("lost again in the same run", lasting=True)
        guard.finish()
        clock[0] += days * 86400 - 60
        assert not _guard().allowed()
        clock[0] += 120
    guard = _guard()
    assert guard.allowed()
    guard.gpu_failed("lost", lasting=True)
    guard.finish()
    clock[0] += 1000 * 86400
    assert not _guard().allowed()
    monkeypatch.setattr(og, "read_app_version", lambda: "a newer version")
    assert _guard().allowed()


def test_a_crashed_process_counts_as_one_failure(clock):
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    (og._state_path().parent / f"{og._MARKER_PREFIX}{proc.pid}").write_text("{}")
    guard = _guard()
    assert not guard.allowed() and "ended without closing" in guard.log[0] and not _markers()
    clock[0] += 86400 + 60
    assert _guard().allowed()


def test_another_running_kestrel_is_not_a_crash():
    other = og._state_path().parent / f"{og._MARKER_PREFIX}{os.getppid()}"
    other.write_text("{}")
    assert _guard().allowed() and other.exists()


def test_a_cpu_run_overlaps_without_any_record():
    og._record_failure("lost")
    guard = _guard(gpu=False)
    assert guard.allowed() and not _markers()
