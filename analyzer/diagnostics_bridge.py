"""Bridge methods for the advanced diagnostics (``advanced_diagnostics.py``).

``api_bridge.Api`` inherits ``DiagnosticsBridgeMixin``. The run takes a
minute or two, so it runs on a worker thread and the UI polls
``get_advanced_diagnostics_status``. The finished report is kept in memory
for this session (and written to the log folder), and ``send_feedback``
attaches it when the bug report asks for it.
"""
from __future__ import annotations

import json
import os
import threading
import time

import advanced_diagnostics
import gpu_crash_watch
from kestrel_analyzer.logging_utils import resolve_log_dir
from queue_manager import _queue_manager
from settings_utils import error, info, load_persisted_settings

# A report older than this is not attached to a bug report; run it again.
REPORT_MAX_AGE_SEC = 30 * 60

_lock = threading.Lock()
_state: dict = {'running': False, 'progress': 0.0, 'message': '', 'report': None,
                'finished_monotonic': None, 'error': '', 'cancel': None}


def _summary(report: dict | None) -> dict:
    if not report:
        return {}
    return {'verdict': report.get('verdict'), 'checks': report.get('checks') or [],
            'finished_at': report.get('finished_at'), 'cancelled': bool(report.get('cancelled'))}


KEEP_REPORT_FILES = 10


def _save_report(report: dict) -> str:
    """Write the report beside the logs and keep only the newest few."""
    log_dir = resolve_log_dir(None)
    path = os.path.join(log_dir, f"kestrel_diagnostics_{time.strftime('%Y%m%dT%H%M%S')}.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=1, default=str)
    old = sorted(n for n in os.listdir(log_dir) if n.startswith('kestrel_diagnostics_') and n.endswith('.json'))
    for name in old[:-KEEP_REPORT_FILES]:
        try:
            os.remove(os.path.join(log_dir, name))
        except OSError as e:
            info(f'[diagnostics] could not remove an old report: {e}')
    return path


def _worker(app_version: str, cancel: threading.Event) -> None:
    def progress(msg, frac):
        with _lock:
            _state['message'], _state['progress'] = msg, float(frac)

    report, err = None, ''
    try:
        report = advanced_diagnostics.run_diagnostics(load_persisted_settings() or {}, app_version,
                                                      progress=progress, cancel_event=cancel)
    except Exception as e:  # worker-thread boundary: the UI shows the error
        err = f'{type(e).__name__}: {e}'
        error(f'[diagnostics] run failed: {err}')
    if report is not None:
        try:
            info(f"[diagnostics] finished: {report.get('verdict')} ({_save_report(report)})")
        except OSError as e:  # the report is still shown and can still be sent
            error(f'[diagnostics] could not save the report: {e}')
    with _lock:
        _state.update(running=False, progress=1.0, report=report, error=err,
                      finished_monotonic=time.monotonic(), cancel=None)


def latest_report_text() -> str:
    """The last finished report as text, or '' when there is none recent enough to attach."""
    with _lock:
        report, done = _state['report'], _state['finished_monotonic']
    if not _attachable(report, done):
        return ''
    return advanced_diagnostics.report_text(report)


def _attachable(report, done) -> bool:
    return bool(report) and not report.get('cancelled') and done is not None \
        and time.monotonic() - done <= REPORT_MAX_AGE_SEC


def is_running() -> bool:
    with _lock:
        return bool(_state['running'])


def latest_report_summary() -> dict:
    with _lock:
        return _summary(_state['report'])


class DiagnosticsBridgeMixin:
    def start_advanced_diagnostics(self):
        """Start a run. Refused while an analysis is running (both would load the models)."""
        try:
            if _queue_manager.is_running:
                return {'success': False, 'error': 'analysis_running'}
            with _lock:
                if _state['running']:
                    return {'success': True, 'already_running': True}
                cancel = threading.Event()
                _state.update(running=True, progress=0.0, message='', report=None, error='',
                              finished_monotonic=None, cancel=cancel)
            try:
                import kestrel_telemetry
                version = kestrel_telemetry._read_version()
            except Exception:  # the report just says 'unknown'
                version = 'unknown'
            threading.Thread(target=_worker, args=(version, cancel), daemon=True,
                             name='kestrel-diagnostics').start()
            return {'success': True}
        except Exception as e:
            error(f'[API] start_advanced_diagnostics: {e}')
            with _lock:
                _state['running'] = False
            return {'success': False, 'error': str(e)}

    def get_advanced_diagnostics_status(self):
        with _lock:
            return {'success': True, 'running': _state['running'], 'progress': _state['progress'],
                    'message': _state['message'], 'error': _state['error'],
                    'attachable': _attachable(_state['report'], _state['finished_monotonic']),
                    **_summary(_state['report'])}

    def cancel_advanced_diagnostics(self):
        with _lock:
            cancel = _state['cancel']
        if cancel is not None:
            cancel.set()
        return {'success': True}

    # Repeated graphics-driver crashes (``gpu_crash_watch``). The launch probe
    # runs on a thread, so the getter waits for it, bounded, before answering.
    def get_gpu_crash_notice(self):
        try:
            return {'success': True, 'notice': gpu_crash_watch.get_notice()}
        except Exception as e:
            error(f'[API] get_gpu_crash_notice: {e}')
            return {'success': False, 'error': str(e)}

    def answer_gpu_crash_notice(self, latest: str, choice: str):
        if choice not in ('cpu', 'guide', 'keep'):
            return {'success': False, 'error': 'unknown choice'}
        return {'success': gpu_crash_watch.acknowledge(str(latest or '')[:40], choice)}
