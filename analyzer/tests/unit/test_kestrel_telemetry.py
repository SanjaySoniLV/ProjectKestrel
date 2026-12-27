"""Unit tests for kestrel_telemetry.py — log payload redaction integration."""

import json
import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import kestrel_telemetry
import log_redactor


pytestmark = pytest.mark.unit


@pytest.fixture
def pinned_user(monkeypatch):
    """Pin the resolved username to 'Sanja' with a Windows-style home dir."""
    state = {'home': r'C:\Users\Sanja'}

    def _expanduser(path):
        if path == '~' or path.startswith('~'):
            return state['home'] + path[1:]
        return path

    monkeypatch.setattr(log_redactor.os.path, 'expanduser', _expanduser)
    monkeypatch.setattr(
        kestrel_telemetry.os.path, 'expanduser', _expanduser
    )
    monkeypatch.setenv('USERNAME', 'Sanja')
    monkeypatch.setenv('USER', 'Sanja')
    log_redactor._cache_key = ('', '')
    log_redactor._cache_username_pattern = None
    log_redactor._cache_home_pattern = None
    yield state
    log_redactor._cache_key = ('', '')


class TestCrashReportOptOut:
    """send_crash_report() must respect the crash_reports_enabled flag.

    Gating happens for the two automatic call sites; the flag defaults to
    True so a failed settings read still sends.
    """

    @pytest.fixture
    def captured_posts(self, monkeypatch):
        """Force frozen mode and capture outbound POSTs instead of sending."""
        posts = []
        monkeypatch.setattr(kestrel_telemetry, 'is_frozen', lambda: True)
        monkeypatch.setattr(
            kestrel_telemetry,
            '_post_json_async',
            lambda endpoint, payload: posts.append((endpoint, payload)),
        )
        return posts

    def test_sends_when_enabled(self, captured_posts):
        kestrel_telemetry.send_crash_report(
            exc=ValueError('boom'), crash_reports_enabled=True
        )
        assert len(captured_posts) == 1
        assert captured_posts[0][0] == '/api/crash'

    def test_sends_by_default(self, captured_posts):
        # No explicit flag -> defaults to True (failsafe-on).
        kestrel_telemetry.send_crash_report(exc=ValueError('boom'))
        assert len(captured_posts) == 1

    def test_suppressed_when_disabled(self, captured_posts):
        kestrel_telemetry.send_crash_report(
            exc=ValueError('boom'), crash_reports_enabled=False
        )
        assert captured_posts == []

    def test_not_sent_when_not_frozen(self, monkeypatch):
        posts = []
        monkeypatch.setattr(kestrel_telemetry, 'is_frozen', lambda: False)
        monkeypatch.setattr(
            kestrel_telemetry,
            '_post_json_async',
            lambda endpoint, payload: posts.append((endpoint, payload)),
        )
        # Even with the flag on, source/dev builds never send.
        kestrel_telemetry.send_crash_report(
            exc=ValueError('boom'), crash_reports_enabled=True
        )
        assert posts == []


class TestCrashReportSessionAnalyticsRedaction:
    """session_analytics (e.g. the active analysis folder) is redacted too."""

    def test_active_analysis_path_redacted(self, pinned_user, monkeypatch):
        posts = []
        monkeypatch.setattr(kestrel_telemetry, 'is_frozen', lambda: True)
        monkeypatch.setattr(
            kestrel_telemetry,
            '_post_json_async',
            lambda endpoint, payload: posts.append((endpoint, payload)),
        )
        kestrel_telemetry.send_crash_report(
            exc=None,
            tb_str='Recovered unclean shutdown report requested by user.',
            session_analytics={
                'recovery_report': True,
                'active_analysis_path': r'C:\Users\Sanja\Desktop\Birds',
            },
        )
        assert len(posts) == 1
        sa = posts[0][1]['session_analytics']
        assert sa['active_analysis_path'] == r'C:\Users\[REDACTED]\Desktop\Birds'
        assert sa['recovery_report'] is True


class TestGetRecentLogTailRedaction:
    """Integration: planted log files should come back through
    get_recent_log_tail() with username PII stripped."""

    def test_redacts_username_in_payload(self, pinned_user, tmp_path):
        kestrel_dir = tmp_path / '.kestrel'
        kestrel_dir.mkdir()

        # Planted structured analysis log.
        analysis_log = kestrel_dir / 'kestrel_error_20260516T000000Z.json'
        entries = [
            {
                'timestamp_utc': '2026-05-16T00:00:00Z',
                'level': 'error',
                'stage': 'pipeline',
                'context': {'folder': r'C:\Users\Sanja\Pictures\Wildlife'},
                'exception_type': 'FileNotFoundError',
                'exception_message': (
                    r"[Errno 2] No such file or directory: "
                    r"'C:\Users\Sanja\Pictures\IMG_3333.CR2'"
                ),
                'traceback': (
                    'Traceback (most recent call last):\n'
                    '  File "C:\\Users\\Sanja\\AppData\\Local\\Programs\\'
                    'Python\\Python311\\Lib\\site-packages\\tensorflow\\'
                    '__init__.py", line 42, in <module>\n'
                ),
            }
        ]
        analysis_log.write_text(json.dumps(entries, indent=2), encoding='utf-8')

        # Planted runtime stdout/stderr tail.
        logs_dir = kestrel_dir / 'logs'
        logs_dir.mkdir()
        runtime_log = logs_dir / 'kestrel_runtime_20260516T000000Z.log'
        runtime_log.write_text(
            'starting analysis on C:\\Users\\Sanja\\Pictures\\Wildlife\n'
            'wrote output to C:\\Users\\Sanja\\Pictures\\Wildlife\\.kestrel\n'
            'all done\n',
            encoding='utf-8',
        )

        result = kestrel_telemetry.get_recent_log_tail(
            folder=str(tmp_path), runtime_log_files=1
        )
        assert result, 'expected a non-empty JSON payload'

        # The serialised payload must not leak the username anywhere.
        assert 'Sanja' not in result
        assert '[REDACTED]' in result

        payload = json.loads(result)

        # Structured entry: ML traceback context preserved, username gone.
        entry = payload['analysis_entries'][0]
        assert 'site-packages\\tensorflow\\__init__.py' in entry['traceback']
        assert 'FileNotFoundError' == entry['exception_type']
        assert 'Sanja' not in entry['exception_message']
        assert '[REDACTED]' in entry['exception_message']
        assert 'Sanja' not in entry['context']['folder']
        # Non-string fields untouched.
        assert entry['level'] == 'error'
        assert entry['stage'] == 'pipeline'

        # Runtime tail: username gone, structural content kept.
        runtime_tails = payload['runtime_output_tails']
        assert len(runtime_tails) == 1
        tail_text = runtime_tails[0]['tail']
        assert 'Sanja' not in tail_text
        assert 'starting analysis on' in tail_text
        assert 'all done' in tail_text
        # Filename preserved in the runtime entry.
        assert runtime_tails[0]['file'] == 'kestrel_runtime_20260516T000000Z.log'


class TestDistChannelTag:
    """Every outbound payload must carry the distribution channel (see _post_json)."""

    @pytest.fixture
    def capture_post(self, monkeypatch):
        """Intercept the JSON body that _post_json would serialise and POST."""
        monkeypatch.delenv(kestrel_telemetry.TELEMETRY_DISABLED_ENV, raising=False)
        captured = {}

        class _FakeReq:
            def __init__(self, url, data=None, headers=None, method=None):
                captured['data'] = data

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(kestrel_telemetry.urllib.request, 'Request', _FakeReq)
        monkeypatch.setattr(
            kestrel_telemetry.urllib.request, 'urlopen', lambda *a, **k: _FakeResp()
        )

        def _body():
            return json.loads(captured['data'].decode('utf-8'))

        return _body

    def test_channel_injected(self, capture_post, monkeypatch):
        monkeypatch.setattr(kestrel_telemetry, '_get_dist_channel', lambda: 'appstore')
        kestrel_telemetry._post_json('/api/test', {'foo': 'bar'})
        body = capture_post()
        assert body['channel'] == 'appstore'
        assert body['foo'] == 'bar'

    def test_explicit_channel_preserved(self, capture_post, monkeypatch):
        monkeypatch.setattr(kestrel_telemetry, '_get_dist_channel', lambda: 'appstore')
        kestrel_telemetry._post_json('/api/test', {'channel': 'special'})
        assert capture_post()['channel'] == 'special'

    def test_caller_dict_not_mutated(self, capture_post, monkeypatch):
        monkeypatch.setattr(kestrel_telemetry, '_get_dist_channel', lambda: 'appstore')
        payload = {'foo': 'bar'}
        kestrel_telemetry._post_json('/api/test', payload)
        assert 'channel' not in payload  # shallow-copied, original untouched

    def test_get_dist_channel_defaults_direct(self, monkeypatch):
        monkeypatch.setattr(kestrel_telemetry, '_dist_channel_mod', None)
        assert kestrel_telemetry._get_dist_channel() == 'direct'


class TestPostDeliveryRules:
    """Test runs send nothing; a post is retried once only when it wasn't stored."""

    @pytest.fixture
    def fake_net(self, monkeypatch):
        monkeypatch.delenv(kestrel_telemetry.TELEMETRY_DISABLED_ENV, raising=False)
        monkeypatch.setattr(kestrel_telemetry, '_RETRY_DELAY_SECONDS', 0)
        monkeypatch.setattr(kestrel_telemetry, '_build_auth_headers', lambda: None)
        state = {'calls': 0, 'outcomes': []}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def _urlopen(req, timeout=None, context=None):
            state['calls'] += 1
            outcome = state['outcomes'].pop(0) if state['outcomes'] else None
            if outcome is not None:
                raise outcome
            return _Resp()

        monkeypatch.setattr(kestrel_telemetry.urllib.request, 'urlopen', _urlopen)
        return state

    @staticmethod
    def _http(code):
        return kestrel_telemetry.urllib.error.HTTPError('u', code, 'x', {}, None)

    def test_disabled_env_sends_nothing(self, fake_net, monkeypatch):
        monkeypatch.setenv(kestrel_telemetry.TELEMETRY_DISABLED_ENV, '1')
        kestrel_telemetry._post_json('/api/completion', {'machine_id': 'm'})
        assert fake_net['calls'] == 0

    def test_suite_runs_with_telemetry_disabled(self):
        assert kestrel_telemetry.telemetry_disabled()

    def test_success_posts_once(self, fake_net):
        kestrel_telemetry._post_json('/api/open', {'machine_id': 'm'})
        assert fake_net['calls'] == 1

    def test_retries_once_when_not_stored(self, fake_net):
        fake_net['outcomes'] = [self._http(503), self._http(503)]
        kestrel_telemetry._post_json('/api/open', {'machine_id': 'm'})
        assert fake_net['calls'] == 2

    def test_retries_once_on_connection_failure(self, fake_net):
        fake_net['outcomes'] = [kestrel_telemetry.urllib.error.URLError(ConnectionRefusedError())]
        kestrel_telemetry._post_json('/api/open', {'machine_id': 'm'})
        assert fake_net['calls'] == 2

    @pytest.mark.parametrize('code', [400, 401, 429, 500])
    def test_no_retry_when_the_event_may_be_stored_or_is_rejected(self, fake_net, code):
        fake_net['outcomes'] = [self._http(code)]
        kestrel_telemetry._post_json('/api/open', {'machine_id': 'm'})
        assert fake_net['calls'] == 1

    def test_no_retry_on_timeout(self, fake_net):
        fake_net['outcomes'] = [kestrel_telemetry.urllib.error.URLError(TimeoutError())]
        kestrel_telemetry._post_json('/api/open', {'machine_id': 'm'})
        assert fake_net['calls'] == 1


class TestFolderAnalyticsCompletedAt:
    """A session held for the consent prompt carries its folder's completion time."""

    def test_completed_at_sent_when_given(self, monkeypatch):
        sent = []
        monkeypatch.setattr(kestrel_telemetry, '_post_json_async', lambda ep, p: sent.append((ep, p)))
        kestrel_telemetry.send_folder_analytics(
            folder_path='/x/y', files_analyzed=3, total_files=3, active_compute_time_s=1.0,
            file_sizes_kb=[1.0], file_formats={'.jpg': 3}, machine_id='m',
            completed_at='2026-12-19T10:00:00Z',
        )
        assert sent[0][0] == '/api/analytics'
        assert sent[0][1]['completed_at'] == '2026-12-19T10:00:00Z'

    def test_old_pending_payload_without_completed_at_still_sends(self, monkeypatch):
        sent = []
        monkeypatch.setattr(kestrel_telemetry, '_post_json_async', lambda ep, p: sent.append((ep, p)))
        kestrel_telemetry.send_folder_analytics(
            folder_path='/x/y', files_analyzed=3, total_files=3, active_compute_time_s=1.0,
            file_sizes_kb=[], file_formats={}, machine_id='m',
        )
        assert 'completed_at' not in sent[0][1]
