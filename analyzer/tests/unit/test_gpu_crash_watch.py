"""Repeated graphics-driver crashes: classifying the faulting module, keeping the
history, and deciding when the startup notice is due."""

import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import gpu_crash_watch as gcw  # noqa: E402

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 26, 12, 0, 0)


def _crash(module, time, version='31.0.101.1234', kind='crash'):
    return {'kind': kind, 'ModuleName': module, 'ModuleVersion': version, 'time': time}


@pytest.mark.parametrize('module,vendor', [
    ('igd12umd64.dll', 'intel'), ('igd10iumd64.dll', 'intel'), ('IGXELPICD64.DLL', 'intel'),
    ('nvwgf2umx.dll', 'nvidia'), ('nvd3dumx.dll', 'nvidia'),
    ('amdxx64.dll', 'amd'), ('atidxx64.dll', 'amd'),
    ('qcdx12arm64xum.dll', 'qualcomm'),
    ('DirectML.dll', 'directml'),
    (r'C:\Windows\System32\DriverStore\igd12umd64.dll', 'intel'),
    ('onnxruntime_pybind11_state.pyd', None), ('ucrtbase.dll', None), ('python311.dll', None),
    ('ntdll.dll', None), ('', None), (None, None),
])
def test_classify_module(module, vendor):
    assert gcw.classify_module(module) == vendor


def test_only_driver_crashes_are_recorded(tmp_path):
    path = str(tmp_path / 'h.json')
    events = [
        _crash('igd12umd64.dll', '2026-12-10T08:15:00.1234567Z'),
        _crash('ucrtbase.dll', '2026-12-21T10:00:00.0000000Z'),
        {'kind': 'hang', 'time': '2026-12-22T10:00:00.0000000Z'},
    ]
    assert gcw.record_events(events, path=path, now=NOW) == 1
    h = gcw.load_history(path)
    assert h['crashes'] == [{'time': '2026-12-10T08:15:00Z', 'module': 'igd12umd64.dll',
                             'module_version': '31.0.101.1234', 'vendor': 'intel'}]
    # The same event seen again (a second launch reading the same log) is not counted twice.
    assert gcw.record_events(events, path=path, now=NOW) == 0


def test_no_paths_are_stored(tmp_path):
    path = str(tmp_path / 'h.json')
    gcw.record_events([_crash(r'C:\Users\someone\drivers\igd12umd64.dll', '2026-12-10T08:15:00Z')],
                      path=path, now=NOW)
    assert 'someone' not in (tmp_path / 'h.json').read_text()


def test_one_crash_is_not_enough(tmp_path):
    path = str(tmp_path / 'h.json')
    gcw.record_events([_crash('igd12umd64.dll', '2026-12-10T08:15:00Z')], path=path, now=NOW)
    assert gcw.pending_notice(gcw.load_history(path), now=NOW) is None


def test_second_crash_raises_the_notice_until_answered(tmp_path):
    path = str(tmp_path / 'h.json')
    gcw.record_events([_crash('igd12umd64.dll', '2026-12-10T08:15:00Z')], path=path, now=NOW)
    gcw.record_events([_crash('igd12umd64.dll', '2026-12-12T19:40:00Z')], path=path, now=NOW)
    notice = gcw.pending_notice(gcw.load_history(path), now=NOW)
    assert notice == {'count': 2, 'vendor': 'intel', 'module': 'igd12umd64.dll',
                      'module_version': '31.0.101.1234', 'latest': '2026-12-12T19:40:00Z'}

    assert gcw.acknowledge(notice['latest'], 'keep', path=path)
    assert gcw.pending_notice(gcw.load_history(path), now=NOW) is None

    # Another crash after "keep using the GPU" asks again.
    gcw.record_events([_crash('igd12umd64.dll', '2026-12-14T09:00:00Z')], path=path, now=NOW)
    assert gcw.pending_notice(gcw.load_history(path), now=NOW)['count'] == 3


def test_old_crashes_age_out(tmp_path):
    path = str(tmp_path / 'h.json')
    gcw.record_events([_crash('nvwgf2umx.dll', '2026-10-01T00:00:00Z'),
                       _crash('nvwgf2umx.dll', '2026-12-20T00:00:00Z')], path=path, now=NOW)
    h = gcw.load_history(path)
    assert [c['time'] for c in h['crashes']] == ['2026-12-20T00:00:00Z']
    assert gcw.pending_notice(h, now=NOW) is None


def test_unreadable_history_starts_fresh(tmp_path):
    path = tmp_path / 'h.json'
    path.write_text('{not json')
    assert gcw.load_history(str(path)) == {'crashes': [], 'acknowledged': ''}
    assert gcw.record_events([_crash('igd12umd64.dll', '2026-12-20T00:00:00Z')], path=str(path), now=NOW) == 1


def test_get_notice_waits_for_the_launch_probe(tmp_path):
    path = str(tmp_path / 'h.json')
    gcw.record_events([_crash('amdxx64.dll', '2026-12-20T00:00:00Z')], path=path, now=NOW)
    gcw.probe_started()

    def probe():
        gcw.record_events([_crash('amdxx64.dll', gcw._utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'))], path=path)
        gcw.probe_finished()

    threading.Timer(0.2, probe).start()
    try:
        notice = gcw.get_notice(wait_s=5, path=path)
    finally:
        gcw.probe_finished()
    assert notice is not None and notice['vendor'] == 'amd' and notice['count'] == 2


def test_get_notice_does_not_wait_forever(tmp_path):
    gcw.probe_started()
    try:
        assert gcw.get_notice(wait_s=0.05, path=str(tmp_path / 'none.json')) is None
    finally:
        gcw.probe_finished()
