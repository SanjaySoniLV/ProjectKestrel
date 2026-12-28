"""Go back to one photo at a time when the GPU fails while photos are overlapping.

A GPU driver may not cope with detection running a photo ahead of scoring (``photo_overlap.py``).
After a failure the run continues without overlap, and the choice is kept on disk because a lost
GPU usually needs a new process, which would otherwise fail the same way. A native crash cannot be
caught, so a marker file per process, removed on a clean end, tells the next run about it.

Only failures that show themselves are seen here. A driver that returned a wrong result without an
error would go unnoticed; ``ml/resilient_session.py`` prevents the known cause of that.
"""

from __future__ import annotations

import atexit
import os
import time
from pathlib import Path
from typing import Callable, Optional

from .logging_utils import warn
from .ml import enhanced_gpu
from .pipeline_version import read_app_version

# How long overlap stays off after the first and second failure. After a third it stays off until
# the app is updated. A GPU can also be lost for unrelated reasons, such as a driver update.
_PAUSE_SECONDS = (24 * 3600, 7 * 24 * 3600)
_MARKER_PREFIX = "photo_overlap_running_"


def _state_path() -> Path:
    return enhanced_gpu._user_dir() / "photo_overlap.json"


def _load() -> dict:
    """The recorded failures of this app version."""
    state = enhanced_gpu._read_json(_state_path()) or {}
    return state if state.get("app") == read_app_version() else {}


def _record_failure(reason: str) -> None:
    failures = int(_load().get("failures", 0)) + 1
    until = time.time() + _PAUSE_SECONDS[failures - 1] if failures <= len(_PAUSE_SECONDS) else None
    enhanced_gpu._write_json(_state_path(), {
        "app": read_app_version(), "failures": failures, "off_until": until, "reason": reason[:300]})


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        return enhanced_gpu._pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # it exists but belongs to someone else
    return True


def _record_crashes() -> None:
    """Turn markers left by processes that are gone into one recorded failure."""
    crashed = False
    for marker in _state_path().parent.glob(_MARKER_PREFIX + "*"):
        pid = marker.name[len(_MARKER_PREFIX):]
        if not pid.isdigit() or _pid_alive(int(pid)):
            continue
        try:
            marker.unlink()
        except OSError as e:
            warn(f"[overlap] could not remove {marker.name}: {e}")
            continue  # still there next time: counting it now would count it twice
        crashed = True
    if crashed:
        _record_failure("the previous analysis ended without closing")


class OverlapGuard:
    """Whether one run may overlap photos. ``log(reason)`` is called when it may not.

    ``coord`` is the run's ``ProviderCoordinator``, which reports GPU failures until ``finish``."""

    def __init__(self, uses_gpu: bool, coord, log: Callable[[str], None]):
        self._log = log
        self._coord = coord
        self._marker: Optional[Path] = None
        self.on = True
        if not uses_gpu:
            return
        _record_crashes()
        state = _load()
        if state.get("failures") and (state.get("off_until") is None or time.time() < state["off_until"]):
            self.on = False
            log(f"off after an earlier GPU failure: {state.get('reason', '')}")
            return
        self._marker = _state_path().parent / f"{_MARKER_PREFIX}{os.getpid()}"
        enhanced_gpu._write_json(self._marker, {"at": int(time.time())})
        atexit.register(self.finish)  # the app can be closed during a run
        if coord is not None:
            coord.gpu_failure_cb = self.gpu_failed

    def allowed(self) -> bool:
        return self.on

    def gpu_failed(self, reason: str, lasting: bool) -> None:
        """``lasting``: also keep overlap off for later runs. False when only one vendor model failed,
        because that model then continues on DirectML in this process."""
        if not self.on:
            return
        self.on = False
        if lasting:
            _record_failure(reason)
        self._log(f"off after a GPU failure: {reason[:300]}")

    def finish(self) -> None:
        if self._coord is not None:
            self._coord.gpu_failure_cb = None
        if self._marker is not None:
            try:
                self._marker.unlink(missing_ok=True)
            except OSError as e:  # the next run then starts without overlap, which is safe
                warn(f"[overlap] could not remove {self._marker.name}: {e}")
            self._marker = None
            atexit.unregister(self.finish)
