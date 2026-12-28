"""Turn the saved settings into the options a local analysis runs with.

Shared by ``Api.start_analysis_queue`` and the advanced diagnostics
(``advanced_diagnostics.py``), so a diagnostics run analyses its reference
photo with exactly the options the user's own analyses get.
"""
from __future__ import annotations

DETECTORS = ('mdv5a',)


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
        'detector_name': DETECTORS[0],
    }
