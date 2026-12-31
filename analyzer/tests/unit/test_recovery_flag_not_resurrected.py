"""A stale frontend settings snapshot must not undo clear_recovery_state.

The frontend copies the whole get_settings() result into localStorage at
startup (settings.js hydrateSettingsFromServer) and later sends that copy
back whole through save_settings_data (folder recents, mergeSetting, the
settings dialog). If the startup snapshot carried last_unclean_shutdown_utc,
that save re-added the flag after the user had already answered the
recovery prompt, and a later launch offered the same unclean shutdown for
reporting again.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

try:
    import api_bridge
    import settings_bridge
    import visualizer
except Exception as e:  # pragma: no cover - environment-dependent
    pytest.skip(f'bridge/visualizer not importable in this env: {e}', allow_module_level=True)


pytestmark = pytest.mark.unit

UNCLEAN = '2026-01-01T05:00:00.000000Z'


@pytest.fixture
def store(monkeypatch):
    data = {}

    def _load():
        return dict(data)

    def _save(d):
        data.clear()
        data.update(d)

    for mod in (api_bridge, settings_bridge, visualizer):
        monkeypatch.setattr(mod, 'load_persisted_settings', _load)
        monkeypatch.setattr(mod, 'save_persisted_settings', _save)
    monkeypatch.setattr(visualizer, '_start_native_crash_probe', lambda *a, **k: None)
    return data


def test_stale_snapshot_does_not_resurrect_unclean_flag(store):
    api = api_bridge.Api()
    store.update({
        'last_unclean_shutdown_utc': UNCLEAN,
        'last_exit_reason': 'unknown',
        'editor': 'darktable',
    })
    # Startup: the frontend caches the full settings, flag included.
    snapshot = api.get_settings()['settings']
    assert snapshot['last_unclean_shutdown_utc'] == UNCLEAN

    # The user answers the recovery prompt.
    assert api.clear_recovery_state(False)['success']
    assert 'last_unclean_shutdown_utc' not in store

    # Later, e.g. picking a folder bumps folder_recents and sends the cached copy back.
    snapshot['folder_recents'] = ['/photos/a']
    assert api.save_settings_data(snapshot)['success']

    assert 'last_unclean_shutdown_utc' not in store
    assert store['folder_recents'] == ['/photos/a']
    assert api.get_recovery_status()['unclean_shutdown'] is False


def test_session_keys_owned_by_python(store):
    api = api_bridge.Api()
    store.update({
        'app_session_started_utc': 'NEW',
        'app_session_pid': 222,
        'app_session_exit_reason': 'unknown',
        'last_session_closed_utc': 'LATEST',
    })
    stale = {
        'app_session_started_utc': 'OLD',
        'app_session_pid': 111,
        'app_session_exit_reason': 'clean',
        'last_session_closed_utc': 'EARLIER',
        'last_exit_reason': 'crash',
        'exit_reason_migrated_v1': False,
        'app_session_closed_cleanly': True,
        'last_unclean_shutdown_utc': UNCLEAN,
        'editor': 'gimp',
    }
    assert api.save_settings_data(stale)['success']
    assert store == {
        'app_session_started_utc': 'NEW',
        'app_session_pid': 222,
        'app_session_exit_reason': 'unknown',
        'last_session_closed_utc': 'LATEST',
        'editor': 'gimp',
    }


def test_second_instance_does_not_reprompt_after_clear(store, monkeypatch):
    """The field sequence: launch flags the prior session, the user reports and
    clears, a folder pick saves the stale snapshot, then a second launch finds
    the first one still running and leaves any pending flag in place."""
    api = api_bridge.Api()
    store.update({
        'app_session_exit_reason': 'unknown',
        'exit_reason_migrated_v1': True,
        'app_session_started_utc': UNCLEAN,
        'app_session_pid': 1,
    })
    monkeypatch.setattr(visualizer, '_prior_session_still_running', lambda *a: False)
    monkeypatch.setattr(visualizer, '_prior_session_too_stale_to_prompt', lambda *a: False)
    visualizer._mark_session_start()
    assert store['last_unclean_shutdown_utc'] == UNCLEAN

    snapshot = api.get_settings()['settings']
    assert api.get_recovery_status()['unclean_shutdown'] is True
    api.clear_recovery_state(False)
    snapshot['folder_recents'] = ['/photos/b']
    api.save_settings_data(snapshot)

    monkeypatch.setattr(visualizer, '_prior_session_still_running', lambda *a: True)
    visualizer._mark_session_start()
    assert api.get_recovery_status()['unclean_shutdown'] is False


def test_stale_snapshot_does_not_turn_enhanced_gpu_off(store, monkeypatch):
    """Setup turns enhanced GPU on in Python; a whole-object frontend save that still
    carries the older ``false`` (for example mergeSetting from the filmstrip toggle)
    must not switch it off. The checkbox writes through enhanced_gpu_set_enabled."""
    api = api_bridge.Api()
    store.update({'enhanced_gpu_enabled': False, 'editor': 'darktable'})
    snapshot = api.get_settings()['settings']
    store['enhanced_gpu_enabled'] = True          # what a successful setup writes
    snapshot['filmstrip_order'] = 'capture'
    assert api.save_settings_data(snapshot)['success']
    assert store['enhanced_gpu_enabled'] is True
    assert store['filmstrip_order'] == 'capture'

    class _EG:  # the toggle path stays authoritative
        @staticmethod
        def reset_cache():
            pass
    monkeypatch.setattr(api, '_eg_module', lambda: _EG)
    assert api.enhanced_gpu_set_enabled(False)['success']
    assert store['enhanced_gpu_enabled'] is False


def test_pending_analytics_sent_once_with_its_completion_time(tmp_path, monkeypatch):
    """The session held for the consent prompt goes out once, stamped with the folder's
    completion time, however often the frontend saves its cached settings afterwards."""
    import settings_utils

    path = str(tmp_path / 'settings.json')
    monkeypatch.setattr(settings_utils, '_get_settings_path', lambda: path)
    sent = []
    monkeypatch.setattr(settings_utils._telemetry, 'send_folder_analytics', lambda **kw: sent.append(kw))

    api = api_bridge.Api()
    settings_utils.save_persisted_settings({
        'analytics_consent_shown': False,
        'pending_analytics': {
            'folder_path': '/photos/a', 'files_analyzed': 406, 'total_files': 406,
            'active_compute_time_s': 90.0, 'file_sizes_kb': [1.0], 'file_formats': {'.cr3': 406},
            'was_cancelled': False, 'machine_id': 'm', 'version': 'v',
            'completed_at': '2026-12-30T03:22:40Z',
        },
    })
    snapshot = api.get_settings()['settings']

    snapshot.update(analytics_consent_shown=True, analytics_opted_in=True)
    for recents in (['/photos/a'], ['/photos/b'], ['/photos/c']):
        snapshot['folder_recents'] = recents
        assert api.save_settings_data(dict(snapshot))['success']

    assert [s['completed_at'] for s in sent] == ['2026-12-30T03:22:40Z']
    assert 'pending_analytics' not in settings_utils.load_persisted_settings()
