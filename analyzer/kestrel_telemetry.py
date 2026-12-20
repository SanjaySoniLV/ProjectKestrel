"""
Project Kestrel — Telemetry Module

Handles all outbound communication with the Cloudflare Worker API:
  - Feedback / bug reports
  - Crash reports
  - Anonymous per-folder usage analytics

DESIGN RULES:
  1. Every public function is **failsafe** — never raises, never blocks the UI.
  2. All HTTP calls run in daemon threads with a 10-second timeout.
  3. No personally identifiable data is ever sent (no filenames, paths, image data).
  4. Analytics are only sent when the user has explicitly opted in.
"""

import hashlib
import json
import os
import platform
import socket
import sys
import threading
import time
import traceback
import uuid
from typing import Any, Dict, List, Optional

# Attempt to import urllib — should always succeed (stdlib)
try:
    import urllib.request
    import urllib.error
except ImportError:
    urllib = None  # type: ignore[assignment]

import ssl
import certifi # ensure we have a CA bundle for HTTPS requests, even in frozen/packaged environments

try:
    from build_attestation import auth_headers as _build_auth_headers
except Exception:
    # Failsafe: if the module can't load for any reason, fall back to legacy headers only.
    def _build_auth_headers():
        return {}

try:
    from log_redactor import redact_user_paths, redact_user_paths_in_obj
except Exception:
    # Failsafe stubs — never let an import failure block telemetry.
    def redact_user_paths(text):  # type: ignore[no-redef]
        return text

    def redact_user_paths_in_obj(obj):  # type: ignore[no-redef]
        return obj

# Distribution channel ('direct' website build vs 'appstore' sandboxed build),
# baked at build time. Every telemetry payload is tagged with it (see _post_json)
# so the worker can cohort events by how the build was distributed.
try:
    import dist_channel as _dist_channel_mod
except Exception:
    try:
        from analyzer import dist_channel as _dist_channel_mod  # type: ignore
    except Exception:
        _dist_channel_mod = None  # type: ignore[assignment]


def _get_dist_channel() -> str:
    """Return the build's distribution channel, defaulting to 'direct'. Failsafe."""
    try:
        if _dist_channel_mod is not None:
            return _dist_channel_mod.get_channel()
    except Exception:
        pass
    return 'direct'


# ---------------------------------------------------------------------------
# Configuration — the shared secret and endpoint URL
# ---------------------------------------------------------------------------
KESTREL_API_URL = "https://api.projectkestrel.org"  # production endpoint
#KESTREL_API_URL = "http://127.0.0.1:8787"  # local testing endpoint
# Legacy shared secret. Official builds override authentication via HMAC headers
# from build_attestation.auth_headers(); this constant remains as the fallback
# tier for source/dev builds and for pre-attestation installed binaries.
KESTREL_SHARED_SECRET = "kestrel_secret_dev_shared"  # basic abuse-prevention

_TIMEOUT_SECONDS = 10
# One retry when the worker says the event wasn't stored (503) or the
# connection failed before a request went out. A timeout is not retried: the
# worker may already have stored the event, and a second copy would be counted.
_RETRY_DELAY_SECONDS = 5
# Set to a non-empty value other than '0' to send nothing (the test suite sets
# it in conftest.py so test runs never reach the production analytics).
TELEMETRY_DISABLED_ENV = 'KESTREL_TELEMETRY_DISABLED'


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller-frozen build."""
    return getattr(sys, 'frozen', False)


_MAX_LOG_ENTRIES = 50
_MAX_SCREENSHOT_BYTES = 2 * 1024 * 1024  # 2 MB cap for screenshot payloads
_MAX_RUNTIME_LOG_LINES = 200
_MAX_RUNTIME_LOG_CHARS = 40_000
_MAX_RUNTIME_LOG_TOTAL_CHARS = 60_000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_version() -> str:
    """Read the version string from VERSION.txt (failsafe).

    Supports two formats:
      - Labelled:   'version: Kentucky Warbler'  (preferred)
      - Plain-text: 'Kentucky Warbler'            (single non-empty line)
    """
    try:
        # Check relative to this file, then one level up (repo root)
        for candidate in [
            os.path.join(os.path.dirname(__file__), 'VERSION.txt'),
            os.path.join(os.path.dirname(__file__), '..', 'VERSION.txt'),
        ]:
            if os.path.isfile(candidate):
                with open(candidate, 'r', encoding='utf-8') as f:
                    lines = [l.strip() for l in f if l.strip()]
                # Preferred: explicit 'version:' label on any line
                for line in lines:
                    if line.lower().startswith('version:'):
                        return line.split(':', 1)[1].strip()
                # Fallback: plain single-line file (e.g. 'Kentucky Warbler')
                if len(lines) == 1:
                    return lines[0]
        return 'unknown'
    except Exception:
        return 'unknown'


def _get_os_info() -> str:
    """Return a short OS description (e.g. 'Windows-10-x86_64')."""
    try:
        return f"{platform.system()}-{platform.release()}-{platform.machine()}"
    except Exception:
        return 'unknown'


def get_machine_id(settings: dict) -> str:
    """Return a stable, random machine identifier.

    If ``machine_id`` already exists in *settings*, return it.
    Otherwise generate a new UUID4, store it in *settings*, and return it.

    The caller is responsible for persisting the settings dict to disk.
    """
    try:
        mid = settings.get('machine_id')
        if mid and isinstance(mid, str) and len(mid) > 8:
            return mid
        mid = str(uuid.uuid4())
        settings['machine_id'] = mid
        return mid
    except Exception:
        return 'unknown'

def _get_ssl_context():
    """Return an SSL context using certifi's CA bundle (required for frozen macOS apps)."""
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx

def _warn(msg: str) -> None:
    """Lazy-import warn from settings_utils to avoid a circular import.

    settings_utils imports kestrel_telemetry at module load; we can't import
    back at the top level. Resolving the symbol at call time is fine because
    telemetry posts only happen long after module init.
    """
    try:
        from settings_utils import warn as _w
        _w(msg)
    except Exception:
        # Failsafe: telemetry must never raise.
        print(msg, file=sys.stderr, flush=True)


def telemetry_disabled() -> bool:
    """True when the environment turns all outbound telemetry off."""
    return os.environ.get(TELEMETRY_DISABLED_ENV, '').strip() not in ('', '0')


def _should_retry(exc: Exception) -> bool:
    """Retry only when the event is known not to have been stored."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 503
    if isinstance(exc, urllib.error.URLError):
        return not isinstance(exc.reason, (TimeoutError, socket.timeout))
    return False


def _post_json(endpoint: str, payload: dict) -> None:
    """POST JSON to the Cloudflare Worker (fire-and-forget, failsafe)."""
    if urllib is None or telemetry_disabled():
        return
    url = f"{KESTREL_API_URL}{endpoint}"
    try:
        # Tag every payload with the distribution channel (direct vs appstore) so
        # the worker can record DMG/installer/Store vs App Store cohorts. Shallow-
        # copied so the caller's dict is never mutated; an explicit 'channel'
        # already on the payload is left untouched.
        try:
            if isinstance(payload, dict) and 'channel' not in payload:
                payload = {**payload, 'channel': _get_dist_channel()}
        except Exception:
            pass
        data = json.dumps(payload).encode('utf-8')
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'Mozilla/5.0 (KestrelTelemetry/1.0)',
        }
        # Official builds carry HMAC attestation headers; everyone else falls back
        # to the legacy shared-secret header. The worker accepts both.
        attestation = _build_auth_headers()
        if attestation:
            headers.update(attestation)
        else:
            headers['X-Kestrel-Key'] = KESTREL_SHARED_SECRET
    except Exception as e:
        _warn(f'[telemetry] Error preparing post to {url}: {e}')
        return
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method='POST')
            with urllib.request.urlopen(req, timeout=_TIMEOUT_SECONDS, context=_get_ssl_context()):
                pass
            return
        except Exception as e:
            _warn_post_failure(url, e)
            if attempt == 2 or not _should_retry(e):
                return
            time.sleep(_RETRY_DELAY_SECONDS)


def _warn_post_failure(url: str, e: Exception) -> None:
    if isinstance(e, urllib.error.HTTPError):
        body = e.read().decode('utf-8', errors='replace') if hasattr(e, 'read') else ''
        _warn(f'[telemetry] HTTP {e.code} from {url}: {body[:300]}')
    elif isinstance(e, urllib.error.URLError):
        _warn(f'[telemetry] URLError posting to {url}: {e.reason}')
    else:
        _warn(f'[telemetry] Error posting to {url}: {e}')


def _post_json_async(endpoint: str, payload: dict) -> None:
    """Fire-and-forget POST in a daemon thread (never blocks the caller)."""
    try:
        t = threading.Thread(target=_post_json, args=(endpoint, payload), daemon=True)
        t.start()
    except Exception:
        pass


def _hash_folder_name(folder_path: str) -> str:
    """Return a one-way hash of the folder *name* (not full path) for analytics."""
    try:
        name = os.path.basename(folder_path.rstrip('/\\'))
        return hashlib.sha256(name.encode('utf-8')).hexdigest()[:12]
    except Exception:
        return ''


# ---------------------------------------------------------------------------
# Public API: Feedback
# ---------------------------------------------------------------------------

def send_feedback(
    report_type: str,
    description: str,
    contact: str = '',
    screenshot_b64: str = '',
    log_tail: str = '',
    machine_id: str = '',
    version: str = '',
) -> None:
    """Send a feedback / bug report to the Cloudflare Worker (async, failsafe).

    Parameters
    ----------
    report_type : str
        One of 'bug', 'suggestion', 'liked', 'general'.
    description : str
        User-supplied description text.
    contact : str
        Optional email / contact info.
    screenshot_b64 : str
        Optional base64-encoded screenshot PNG.
    log_tail : str
        Optional stringified recent log entries.
    machine_id, version : str
        Machine identifier and app version.
    """
    try:
        # Enforce a size cap on large payloads
        if len(screenshot_b64) > _MAX_SCREENSHOT_BYTES:
            screenshot_b64 = ''  # silently drop oversized screenshots

        # Strip username-in-paths from log content before it leaves the device.
        log_tail = redact_user_paths(log_tail)

        payload = {
            'type': report_type or 'general',
            'description': description or '',
            'contact': contact or '',
            'screenshot_b64': screenshot_b64,
            'log_tail': log_tail,
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
        }
        _post_json_async('/api/feedback', payload)
    except Exception:
        pass  # failsafe


# ---------------------------------------------------------------------------
# Public API: Crash Reports
# ---------------------------------------------------------------------------

def send_crash_report(
    exc: Optional[Exception] = None,
    tb_str: str = '',
    log_tail: str = '',
    session_analytics: Optional[dict] = None,
    machine_id: str = '',
    version: str = '',
    exit_reason: str = 'crash',
    crash_reports_enabled: bool = True,
) -> None:
    """Send a crash report to the Cloudflare Worker (async, failsafe).

    Parameters
    ----------
    exc : Exception, optional
        The exception object.
    tb_str : str
        Pre-formatted traceback string.
    log_tail : str
        Optional recent log entries.
    session_analytics : dict, optional
        Any analytics data collected so far in this session.
    machine_id, version : str
        Machine identifier and app version.
    exit_reason : str
        How the previous session ended. ``'crash'`` (default) for true
        unhandled exceptions; ``'unknown'`` when the user opted in for an
        ambiguous exit (SIGKILL, power loss); ``'os_shutdown'`` defensive
        only — the recovery dialog filters these client-side, but the
        server should record any that slip through so they can be excluded
        from crash-rate dashboards.
    crash_reports_enabled : bool
        User preference (settings key ``crash_reports_enabled``). Defaults to
        ``True`` so a failed settings read errs toward sending. Callers that
        send automatically (no per-report user consent) must pass the current
        value; the user-confirmed recovery report passes ``True`` because the
        dialog is its own consent.
    """
    if not is_frozen():
        return
    if not crash_reports_enabled:
        return
    try:
        exc_type = type(exc).__name__ if exc else 'Unknown'
        exc_msg = str(exc) if exc else ''
        if not tb_str:
            try:
                tb_str = traceback.format_exc()
            except Exception:
                tb_str = ''
        # Strip username-in-paths from anything that could carry a filesystem
        # path. The exception type name is a class name and safe; everything
        # else is free-form and gets sanitised.
        exc_msg = redact_user_paths(exc_msg)
        tb_str = redact_user_paths(tb_str)
        log_tail = redact_user_paths(log_tail)
        # session_analytics carries settings values such as the active
        # analysis folder, which usually sits under the user's home directory.
        session_analytics = redact_user_paths_in_obj(session_analytics)
        payload = {
            'exception_type': exc_type,
            'exception_message': exc_msg,
            'traceback': tb_str,
            'log_tail': log_tail,
            'session_analytics': session_analytics,
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'exit_reason': exit_reason,
        }
        _post_json_async('/api/crash', payload)
    except Exception:
        pass  # failsafe


# ---------------------------------------------------------------------------
# Public API: Non-Optional Telemetry (Installation/Completion)
# ---------------------------------------------------------------------------

def send_installation_telemetry(machine_id: str, version: str = '') -> None:
    """Send a notification when the software is installed (failsafe)."""
    try:
        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'platform': platform.platform(),
        }
        _post_json_async('/api/install', payload)
    except Exception:
        pass


def send_app_open_telemetry(machine_id: str, version: str = '') -> None:
    """Send a lightweight ping when the app launches (failsafe).

    Used for daily active user counts. The caller is responsible for rate
    limiting (typically once per UTC day) by inspecting ``last_open_ping_utc``
    in the persisted settings.
    """
    try:
        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
        }
        _post_json_async('/api/open', payload)
    except Exception:
        pass


def send_analysis_completion_telemetry(
    files_analyzed: int,
    machine_id: str = '',
    version: str = '',
    avg_time_per_file_s: float = 0.0,
) -> None:
    """Send total photos analyzed upon completion (non-optional, failsafe)."""
    try:
        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'files_analyzed': files_analyzed,
            'avg_time_per_file_s': round(avg_time_per_file_s, 3),
        }
        _post_json_async('/api/completion', payload)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Public API: Analytics
# ---------------------------------------------------------------------------

def send_folder_analytics(
    folder_path: str,
    files_analyzed: int,
    total_files: int,
    active_compute_time_s: float,
    file_sizes_kb: List[float],
    file_formats: Dict[str, int],
    was_cancelled: bool = False,
    machine_id: str = '',
    version: str = '',
    completed_at: str = '',
) -> None:
    """Send per-folder analytics after analysis completes (async, failsafe).

    Only called when the user has opted in.

    Parameters
    ----------
    folder_path : str
        Used only to create a one-way hash of the folder name.
    files_analyzed : int
        Number of NEW files analyzed in this session (not previously analyzed).
    total_files : int
        Total files in the folder.
    active_compute_time_s : float
        Wall-clock seconds of active analysis (excludes paused time).
    file_sizes_kb : list[float]
        Sizes of the analyzed files in KB.
    file_formats : dict[str, int]
        Extension -> count mapping (e.g. {'.CR3': 5, '.jpg': 3}).
    was_cancelled : bool
        Whether the analysis was cancelled before completion.
    machine_id, version : str
        Machine identifier and app version.
    completed_at : str
        UTC ISO time the folder finished, when its completion event was sent.
        A session held until the user answers the consent prompt is sent much
        later; the worker uses this time so it pairs with that completion
        instead of being counted as a second folder.
    """
    try:
        avg_size = sum(file_sizes_kb) / len(file_sizes_kb) if file_sizes_kb else 0
        avg_speed = (active_compute_time_s * 1000 / files_analyzed) if files_analyzed > 0 else 0

        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'folder_name_hash': _hash_folder_name(folder_path),
            'files_analyzed': files_analyzed,
            'avg_file_size_kb': round(avg_size, 1),
            'file_sizes_kb': file_sizes_kb,
            'avg_analysis_speed_ms': round(avg_speed, 1),
            'file_formats': file_formats,
            'active_compute_time_s': round(active_compute_time_s, 1),
            'was_cancelled': was_cancelled,
        }
        if completed_at:
            payload['completed_at'] = completed_at
        _post_json_async('/api/analytics', payload)
    except Exception:
        pass  # failsafe


# Donate-prompt and Support-button interactions, counted so the prompt's
# conversion can be measured. The worker keeps the same allowlist and drops
# anything else.
DONATE_EVENTS = frozenset({
    'donate_prompt_shown',
    'donate_prompt_support',
    'donate_prompt_feedback',
    'donate_prompt_close',
    'support_button_click',
})
DONATE_TRIGGERS = frozenset({'analysis', 'startup'})


def get_build_label() -> str:
    """Finer-grained build label than the dist channel (failsafe).

    One of 'mac_appstore', 'mac_dmg', 'windows_store', 'windows_installer',
    'source' (not frozen) or 'other'.
    """
    try:
        if not is_frozen():
            return 'source'
        if _get_dist_channel() == 'appstore':
            return 'mac_appstore'
        if sys.platform == 'darwin':
            return 'mac_dmg'
        if sys.platform == 'win32':
            exe_dir = os.path.dirname(sys.executable)
            if 'WindowsApps' in exe_dir or os.environ.get('APPX_PACKAGE_ROOT') is not None:
                return 'windows_store'
            return 'windows_installer'
        return 'other'
    except Exception:
        return 'other'


def send_donate_event(
    event: str,
    milestone: int = 0,
    trigger: str = '',
    donate_link: Optional[bool] = None,
    machine_id: str = '',
    version: str = '',
) -> bool:
    """Record one donate-prompt / Support-button interaction (async, failsafe).

    Only called when the user has opted in to analytics. Returns True when an
    event was queued, False when it was rejected (unknown event name) or
    failed to build.

    Parameters
    ----------
    event : str
        One of ``DONATE_EVENTS``.
    milestone : int
        Lifetime-photos milestone the prompt was shown for (0 for the
        top-strip button).
    trigger : str
        'analysis' (after a folder finished) or 'startup'; '' for the button.
    donate_link : bool, optional
        Whether this build's Support link includes a payment path
        (``get_support_url()['donate']``).
    """
    try:
        if event not in DONATE_EVENTS:
            return False
        try:
            milestone = max(0, min(int(milestone or 0), 1_000_000_000))
        except (TypeError, ValueError):
            milestone = 0
        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'build': get_build_label(),
            'event': event,
            'milestone': milestone,
            'trigger': trigger if trigger in DONATE_TRIGGERS else '',
            'donate_link': donate_link if isinstance(donate_link, bool) else None,
        }
        _post_json_async('/api/ui_event', payload)
        return True
    except Exception:
        return False


# "Did Kestrel sort by sharpness well?" thumbs-up in the scene viewer. Sent as
# one /api/ui_event with only aggregate counts and the active scorer name:
# no filenames, paths, species, image data or scene ids. The worker keeps the
# same allowlist and rejects anything else.
QUALITY_THUMBS_UP_EVENT = 'quality_thumbs_up'
QUALITY_THUMBS_SCORERS = frozenset({'v5'})


def send_quality_thumbs_up(
    scene_images: int,
    scene_crops: int = 0,
    scorer: str = '',
    machine_id: str = '',
    version: str = '',
) -> bool:
    """Record one scene-viewer thumbs-up (async, failsafe).

    Only called when the user has opted in to analytics. Returns True when an
    event was queued, False when building it failed.

    Parameters
    ----------
    scene_images : int
        Number of images in the scene.
    scene_crops : int
        How many of them have a bird crop.
    scorer : str
        Sharpness scorer, ``'v5'`` ('' if unknown).
    """
    try:
        def _count(v) -> int:
            try:
                return max(0, min(int(v or 0), 100_000))
            except (TypeError, ValueError):
                return 0
        payload = {
            'machine_id': machine_id,
            'version': version or _read_version(),
            'os': _get_os_info(),
            'build': get_build_label(),
            'event': QUALITY_THUMBS_UP_EVENT,
            'scene_images': _count(scene_images),
            'scene_crops': _count(scene_crops),
            'scorer': scorer if scorer in QUALITY_THUMBS_SCORERS else '',
        }
        _post_json_async('/api/ui_event', payload)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Public API: Log Tail
# ---------------------------------------------------------------------------

def get_recent_log_tail(
    folder: Optional[str] = None,
    max_entries: int = _MAX_LOG_ENTRIES,
    runtime_log_files: int = 1,
) -> str:
    """Return recent structured analysis logs and runtime stdout/stderr tail.

    Completely failsafe — returns an empty string if anything goes wrong
    (missing file, parse error, permission denied, etc.).

    Parameters
    ----------
    folder : str or None
        Folder that was being analyzed (log files live in ``<folder>/.kestrel/``).
        If None, tries the user home ``~/.kestrel/`` directory.
    max_entries : int
        Maximum number of log entries to include (most recent first).
    runtime_log_files : int
        Number of most-recent runtime stdout/stderr log files to include.

    Returns
    -------
    str
        JSON-formatted payload containing recent analysis/runtime tails, or ''.
    """
    try:
        from kestrel_analyzer.config import KESTREL_DIR_NAME, LOG_FILENAME_PREFIX, LOG_FILE_EXTENSION, LEGACY_LOG_FILE_EXTENSION
    except ImportError:
        try:
            # Fallback: import from relative path
            from analyzer.kestrel_analyzer.config import KESTREL_DIR_NAME, LOG_FILENAME_PREFIX, LOG_FILE_EXTENSION, LEGACY_LOG_FILE_EXTENSION
        except ImportError:
            # Cannot import config — use defaults
            KESTREL_DIR_NAME = '.kestrel'
            LOG_FILENAME_PREFIX = 'kestrel_error'
            LOG_FILE_EXTENSION = 'jsonl'
            LEGACY_LOG_FILE_EXTENSION = 'json'

    try:
        from kestrel_analyzer.logging_utils import parse_log_text
    except ImportError:
        try:
            from analyzer.kestrel_analyzer.logging_utils import parse_log_text  # type: ignore
        except ImportError:
            def parse_log_text(text):  # type: ignore[misc]
                """Minimal stand-in mirroring logging_utils.parse_log_text.

                Crash reporting must keep working even when the analyzer
                package cannot be imported — that is precisely the situation
                a crash report is describing.
                """
                stripped = text.lstrip()
                if not stripped:
                    return []
                if stripped[0] == '[':
                    try:
                        data = json.loads(stripped)
                    except Exception:
                        return []
                    return [i for i in data if isinstance(i, dict)] if isinstance(data, list) else []
                out = []
                for line in text.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        out.append(obj)
                return out

    try:
        # Build list of candidate log directories
        candidates = []
        if folder:
            candidates.append(os.path.join(folder, KESTREL_DIR_NAME))
        candidates.append(os.path.join(os.path.expanduser('~'), KESTREL_DIR_NAME))

        # Find the most recent structured analysis log file across candidates.
        analysis_path = None
        analysis_mtime = 0

        for log_dir in candidates:
            if not os.path.isdir(log_dir):
                continue
            try:
                for fname in os.listdir(log_dir):
                    # Both extensions: current sessions write .jsonl, but a
                    # machine that has just updated still holds .json logs from
                    # earlier runs, and those are often the ones describing the
                    # crash being reported.
                    if fname.startswith(LOG_FILENAME_PREFIX) and fname.endswith(
                        (f'.{LOG_FILE_EXTENSION}', f'.{LEGACY_LOG_FILE_EXTENSION}')
                    ):
                        fp = os.path.join(log_dir, fname)
                        try:
                            mt = os.path.getmtime(fp)
                            if mt > analysis_mtime:
                                analysis_mtime = mt
                                analysis_path = fp
                        except OSError:
                            continue
            except OSError:
                continue

        payload: Dict[str, Any] = {}

        if analysis_path:
            with open(analysis_path, 'r', encoding='utf-8') as f:
                entries = parse_log_text(f.read())
            if entries:
                payload['analysis_entries'] = entries[-max_entries:]

        # Runtime logs are plain text files in <...>/.kestrel/logs/
        runtime_file_limit = max(1, min(int(runtime_log_files or 1), 5))
        runtime_dirs = []
        for base_dir in candidates:
            runtime_dirs.append(os.path.join(base_dir, 'logs'))

        runtime_files = []

        for runtime_dir in runtime_dirs:
            if not os.path.isdir(runtime_dir):
                continue
            try:
                for fname in os.listdir(runtime_dir):
                    if not fname.startswith('kestrel_runtime_'):
                        continue
                    if not fname.endswith('.log'):
                        continue
                    fp = os.path.join(runtime_dir, fname)
                    try:
                        mt = os.path.getmtime(fp)
                        runtime_files.append((mt, fp))
                    except OSError:
                        continue
            except OSError:
                continue

        runtime_files.sort(key=lambda x: x[0], reverse=True)
        selected_runtime_files = runtime_files[:runtime_file_limit]
        runtime_tails = []
        per_file_char_budget = max(2_000, int(_MAX_RUNTIME_LOG_TOTAL_CHARS / max(1, runtime_file_limit)))
        per_file_char_budget = min(per_file_char_budget, _MAX_RUNTIME_LOG_CHARS)

        for _, runtime_path in selected_runtime_files:
            try:
                with open(runtime_path, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()
                runtime_tail = ''.join(lines[-_MAX_RUNTIME_LOG_LINES:])
                if len(runtime_tail) > per_file_char_budget:
                    runtime_tail = runtime_tail[-per_file_char_budget:]
                if not runtime_tail:
                    continue
                runtime_tails.append(
                    {
                        'file': os.path.basename(runtime_path),
                        'tail': runtime_tail,
                    }
                )
            except Exception:
                continue

        if runtime_tails:
            payload['runtime_output_tails'] = runtime_tails
            # Backward-compatible single-tail key for older consumers.
            payload['runtime_output_tail'] = runtime_tails[0].get('tail', '')

        if not payload:
            return ''
        # Best-effort redaction of the local OS username from any path
        # strings inside the payload (covers structured analysis entries
        # *and* the runtime log tail strings) before serialisation.
        payload = redact_user_paths_in_obj(payload)
        return json.dumps(payload, indent=2, default=str)

    except Exception:
        return ''  # failsafe — never raise


# ---------------------------------------------------------------------------
# Public API: Collect Per-Folder Stats from _QueueItem
# ---------------------------------------------------------------------------

def collect_folder_stats(item_path: str, files_this_session: int, total_files: int) -> Dict[str, Any]:
    """Collect file sizes and extension counts for a completed folder.

    This scans the raw image files in the folder to gather statistics.
    Completely failsafe — returns empty/default values on any error.

    Parameters
    ----------
    item_path : str
        Absolute path to the analyzed folder.
    files_this_session : int
        Number of NEW files analyzed in this session.
    total_files : int
        Total number of image files in the folder.

    Returns
    -------
    dict with keys: file_sizes_kb, file_formats
    """
    try:
        from kestrel_analyzer.config import RAW_EXTENSIONS, JPEG_EXTENSIONS, is_supported_image_file

        file_sizes_kb: List[float] = []
        file_formats: Dict[str, int] = {}
        # Ensure we can combine lists or sets without raising a TypeError
        all_exts = {str(e).lower() for e in set(RAW_EXTENSIONS) | set(JPEG_EXTENSIONS)}

        # Non-recursive: only inspect files at the top level of the
        # provided folder to avoid scanning internal folders (e.g. .kestrel).
        MAX_ENTRIES = 1000
        try:
            entries = os.listdir(item_path)
        except Exception:
            entries = []

        for fname in entries:
            if len(file_sizes_kb) >= MAX_ENTRIES:
                break
            if not is_supported_image_file(fname, all_exts):
                continue
            fpath = os.path.join(item_path, fname)
            if not os.path.isfile(fpath):
                continue
            ext = os.path.splitext(fname)[1].lower()
            try:
                size_kb = os.path.getsize(fpath) / 1024.0
                file_sizes_kb.append(round(size_kb, 1))
            except OSError:
                continue
            file_formats[ext] = file_formats.get(ext, 0) + 1

        return {
            'file_sizes_kb': file_sizes_kb,
            'file_formats': file_formats,
        }
    except Exception:
        return {'file_sizes_kb': [], 'file_formats': {}}
