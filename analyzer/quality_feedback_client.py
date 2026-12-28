"""View and delete bird crops shared by earlier releases.

Earlier releases let people share bird crops ranked by sharpness, under a
random per-install id (``qfi_…``) and with no account identity.
``DELETE {base}/v1/feedback/quality/installs/{install_id}`` removes everything
sent under that id. ``quality_feedback_log.jsonl`` in the app's user-data
folder lists what was shared (never file paths).

API base: the Perch API (``https://perchapi.projectkestrel.org``). For local
testing against ``wrangler dev`` set the environment variable
``KESTREL_QF_API_BASE`` (e.g. ``http://127.0.0.1:8787``); there is deliberately
no settings or UI override.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Optional

import requests

DEFAULT_API_BASE = "https://perchapi.projectkestrel.org"
API_BASE_ENV = "KESTREL_QF_API_BASE"
LOG_FILENAME = "quality_feedback_log.jsonl"
INSTALL_ID_RE = re.compile(r"^qfi_[0-9a-f]{32}$")
TIMEOUT = 20
MAX_LOG_ENTRIES_RETURNED = 500

_log_lock = threading.Lock()


class QualityFeedbackError(Exception):
    """A request failed. ``code`` is a short machine-readable reason."""

    def __init__(self, code: str, message: str = "", status: Optional[int] = None):
        super().__init__(message or code)
        self.code = code
        self.status = status


def api_base() -> str:
    return (os.environ.get(API_BASE_ENV) or DEFAULT_API_BASE).strip().rstrip("/")


def _json(r: requests.Response) -> dict:
    try:
        data = r.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _error_from(r: requests.Response, fallback: str) -> QualityFeedbackError:
    body = _json(r)
    code = str(body.get("error") or fallback)
    if r.status_code == 429:
        code = "rate_limited"
    return QualityFeedbackError(code, f"{fallback}: HTTP {r.status_code} {code}", status=r.status_code)


def forget(install_id: str, *, base: Optional[str] = None, session: Optional[requests.Session] = None) -> int:
    """Delete everything the server holds for ``install_id``. Returns the count."""
    base = (base or api_base()).rstrip("/")
    s = session or requests.Session()
    try:
        try:
            r = s.delete(f"{base}/v1/feedback/quality/installs/{install_id}", timeout=TIMEOUT)
        except requests.RequestException as e:
            raise QualityFeedbackError("network", str(e)) from e
        if r.status_code != 200:
            raise _error_from(r, "forget_failed")
        try:
            return int(_json(r).get("deleted") or 0)
        except (TypeError, ValueError):
            return 0
    finally:
        if session is None:
            s.close()


# ── Local log ──────────────────────────────────────────────────────────────


def default_log_path() -> str:
    try:
        from settings_utils import _get_user_data_dir
    except ImportError:  # pragma: no cover - package-style import
        from analyzer.settings_utils import _get_user_data_dir  # type: ignore
    return os.path.join(_get_user_data_dir(), LOG_FILENAME)


def read_log(path: Optional[str] = None, limit: int = MAX_LOG_ENTRIES_RETURNED) -> list[dict]:
    """Entries newest first (malformed lines skipped)."""
    path = path or default_log_path()
    out: list[dict] = []
    try:
        with _log_lock, open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except FileNotFoundError:
        return []
    out.reverse()
    return out[: max(0, int(limit))]


def clear_log(path: Optional[str] = None) -> None:
    path = path or default_log_path()
    with _log_lock:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
