"""Turn the saved settings into the options a local analysis runs with.

Shared by ``Api.start_analysis_queue`` and the advanced diagnostics
(``advanced_diagnostics.py``), so a diagnostics run analyses its reference
photo with exactly the options the user's own analyses get.
"""
from __future__ import annotations

from settings_utils import _migrate_legacy_detector_name

DETECTORS = ('mdv5a', 'mdv1000-cedar')


def detector_from_settings(sett: dict) -> str:
    """The detector the Analyze dialog's wildlife model mode selects."""
    mode_raw = str(sett.get('wildlife_model_mode', '') or '').strip().lower()
    if mode_raw == 'accurate':
        return 'mdv5a'
    if mode_raw == 'fast':
        return 'mdv1000-cedar'
    # settings_utils already remaps 'mdv6-e' on load; a raw stored value that
    # still gets here is accepted and migrated again.
    legacy = _migrate_legacy_detector_name(str(sett.get('detector_name', '') or '').strip().lower())
    return legacy if legacy in DETECTORS else 'mdv5a'


def _float(sett: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(sett.get(key, default))
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def _int(sett: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(float(sett.get(key, default)))
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def options_from_settings(sett: dict) -> dict:
    """Keyword arguments for ``QueueManager.enqueue`` / ``process_folder``."""
    return {
        'detection_threshold': _float(sett, 'detection_threshold', 0.15, 0.1, 0.99),
        'scene_time_threshold': _float(sett, 'scene_time_threshold', 1.0, 0.0, float('inf')),
        'scene_break_gap_seconds': _float(sett, 'scene_break_gap_seconds', 0.0, 0.0, 86400.0),
        'mask_threshold': _float(sett, 'mask_threshold', 0.5, 0.5, 0.95),
        'max_bird_crops': _int(sett, 'max_bird_crops', 10, 1, 20),
        'parallel_prefetch': _int(sett, 'parallel_prefetch', 3, 1, 5),
        'detector_name': detector_from_settings(sett),
    }
