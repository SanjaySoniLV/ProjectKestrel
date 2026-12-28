"""Notice when Kestrel keeps crashing inside a graphics driver, and offer help.

On Windows, a graphics driver can take the whole process down with a native
access violation while the GPU runs analysis. Python never sees it, so the app
cannot fall back to the CPU by itself; the only trace is the Application Error
event that ``native_crash_probe`` reads on the next launch. When that event's
faulting module is a known graphics-driver (or DirectML) file, it is recorded
here. Once the same install has had ``REPEAT_THRESHOLD`` of them within
``WINDOW_DAYS``, the next launch offers to switch analysis to the CPU or to open
the troubleshooting guide, instead of the generic crash-report prompt.

The history lives in its own small file in the user data folder rather than in
``settings.json``: the probe runs on a background thread at startup, while the
startup code and the UI are saving settings, and a read-modify-write of the
settings file from here could undo one of their saves.

Only module basenames, versions and event times are stored. Never raises.
"""

from __future__ import annotations

import json
import ntpath
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

from kestrel_analyzer.atomic_io import write_json_atomic
from settings_utils import _get_user_data_dir, info, warn

REPEAT_THRESHOLD = 2
WINDOW_DAYS = 30
_MAX_KEPT = 10
_HISTORY_FILE = 'gpu_driver_crashes.json'
_TAG = '[gpu-crash]'

# Lower-case basename prefixes of user-mode graphics driver files that run
# inside the app's process. Kernel-mode drivers (nvlddmkm.sys, igdkmd64.sys)
# never appear as an Application Error module, so they are not listed.
_VENDOR_PREFIXES = (
    ('intel', ('igd', 'igxel', 'igc64', 'igvk')),
    ('nvidia', ('nvwgf2um', 'nvd3dum', 'nvldumd', 'nvumdshim', 'nvcuda', 'nvoglv', 'nvgpucomp')),
    ('amd', ('amdxx', 'atidxx', 'amdxc', 'aticfx', 'atiumd', 'amdihk', 'amdvlk')),
    ('qualcomm', ('qcdx',)),
)
_DIRECTML_MODULES = ('directml.dll',)

_lock = threading.Lock()
# Set while no probe is running, so a caller can wait for the one started at
# launch to finish before deciding whether to show the notice.
_probe_idle = threading.Event()
_probe_idle.set()


def _basename(module: str) -> str:
    # Event-log paths are Windows paths; ntpath splits them on every platform.
    return ntpath.basename(str(module or '')).strip()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def classify_module(module: str) -> Optional[str]:
    """The GPU vendor a faulting module belongs to, ``'directml'``, or None."""
    name = _basename(module).lower()
    if not name:
        return None
    if name in _DIRECTML_MODULES:
        return 'directml'
    for vendor, prefixes in _VENDOR_PREFIXES:
        if name.startswith(prefixes):
            return vendor
    return None


def _parse_time(value: str) -> Optional[datetime]:
    """Naive-UTC datetime from an event-log ``SystemTime`` (or our own ISO stamps)."""
    try:
        return datetime.strptime(str(value or '')[:19], '%Y-%m-%dT%H:%M:%S')
    except ValueError:
        return None


def _history_path() -> str:
    return os.path.join(_get_user_data_dir(), _HISTORY_FILE)


def load_history(path: Optional[str] = None) -> Dict:
    try:
        with open(path or _history_path(), 'r', encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {'crashes': [], 'acknowledged': ''}
    except (OSError, ValueError) as exc:
        warn(f'{_TAG} history unreadable, starting fresh: {type(exc).__name__}')
        return {'crashes': [], 'acknowledged': ''}
    if not isinstance(data, dict):
        return {'crashes': [], 'acknowledged': ''}
    crashes = [c for c in data.get('crashes') or [] if isinstance(c, dict) and _parse_time(c.get('time', ''))]
    return {'crashes': crashes, 'acknowledged': str(data.get('acknowledged') or '')}


def _save_history(history: Dict, path: Optional[str] = None) -> None:
    target = path or _history_path()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    write_json_atomic(target, history, indent=2)


def _recent(crashes: Iterable[Dict], now: datetime) -> List[Dict]:
    cutoff = now - timedelta(days=WINDOW_DAYS)
    kept = [c for c in crashes if (_parse_time(c.get('time', '')) or cutoff) > cutoff]
    kept.sort(key=lambda c: c.get('time', ''))
    return kept[-_MAX_KEPT:]


def record_events(events: Iterable[Dict[str, str]], *, path: Optional[str] = None,
                  now: Optional[datetime] = None) -> int:
    """Store the graphics-driver crashes among probe ``events``; returns how many were new."""
    now = now or _utcnow()
    found = []
    for ev in events or []:
        if ev.get('kind') != 'crash':
            continue
        vendor = classify_module(ev.get('ModuleName', ''))
        if vendor is None or _parse_time(ev.get('time', '')) is None:
            continue
        found.append({
            'time': str(ev.get('time', ''))[:19] + 'Z',
            'module': _basename(ev.get('ModuleName', '')),
            'module_version': str(ev.get('ModuleVersion', '') or '')[:40],
            'vendor': vendor,
        })
    if not found:
        return 0
    try:
        with _lock:
            history = load_history(path)
            seen = {(c.get('time'), c.get('module')) for c in history['crashes']}
            new = [c for c in found if (c['time'], c['module']) not in seen]
            history['crashes'] = _recent(history['crashes'] + new, now)
            _save_history(history, path)
        for c in new:
            info(f"{_TAG} recorded graphics driver crash vendor={c['vendor']} module={c['module']} "
                 f"module_version={c['module_version'] or '?'} time={c['time']}")
        return len(new)
    except Exception as exc:
        warn(f'{_TAG} could not record crash: {type(exc).__name__}: {exc}')
        return 0


def pending_notice(history: Dict, now: Optional[datetime] = None) -> Optional[Dict]:
    """What the startup notice should say, or None when there is nothing to show.

    Shown when the last ``WINDOW_DAYS`` hold at least ``REPEAT_THRESHOLD``
    graphics-driver crashes and the newest one has not been answered yet, so
    every further crash after "Keep using the GPU" asks again.
    """
    recent = _recent(history.get('crashes') or [], now or _utcnow())
    if len(recent) < REPEAT_THRESHOLD:
        return None
    latest = recent[-1]
    if latest.get('time', '') <= str(history.get('acknowledged') or ''):
        return None
    vendors = [c.get('vendor') for c in recent]
    return {
        'count': len(recent),
        'vendor': max(set(vendors), key=vendors.count),
        'module': latest.get('module', ''),
        'module_version': latest.get('module_version', ''),
        'latest': latest.get('time', ''),
    }


def probe_started() -> None:
    _probe_idle.clear()


def probe_finished() -> None:
    _probe_idle.set()


def get_notice(*, wait_s: float = 20.0, path: Optional[str] = None) -> Optional[Dict]:
    """Wait for the launch probe (bounded), then return :func:`pending_notice`."""
    _probe_idle.wait(timeout=max(0.0, wait_s))
    with _lock:
        return pending_notice(load_history(path))


def acknowledge(latest: str, choice: str, *, path: Optional[str] = None) -> bool:
    """Record that the notice for crashes up to ``latest`` was answered."""
    try:
        with _lock:
            history = load_history(path)
            if str(latest or '') > history['acknowledged']:
                history['acknowledged'] = str(latest)[:20]
            _save_history(history, path)
        info(f'{_TAG} notice answered choice={str(choice or "")[:20]} latest={latest}')
        return True
    except Exception as exc:
        warn(f'{_TAG} could not save the answer: {type(exc).__name__}: {exc}')
        return False


__all__ = ['REPEAT_THRESHOLD', 'WINDOW_DAYS', 'acknowledge', 'classify_module', 'get_notice',
           'load_history', 'pending_notice', 'probe_finished', 'probe_started', 'record_events']
