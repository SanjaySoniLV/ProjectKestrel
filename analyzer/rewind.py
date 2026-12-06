"""Kestrel Rewind: one calendar year of the user's photography.

Built from the per-year breakdown that ``photo_stats`` keeps for each folder
(``entry['years']``), so it costs nothing beyond what Settings > Stats already
collects. ``build_from_folder`` lets the user count a whole photo library at
once: it finds every analysed folder under a root they pick and summarises the
ones that are missing or stale, without re-analysing anything.
"""
from __future__ import annotations

import datetime as _dt
import os
import threading
from collections import Counter

import photo_stats
from settings_utils import info, warn

TOP_SPECIES = 5
#: How deep "Build your Rewind" looks under the folder the user picks, and how
#: many folders it visits at most, so a whole drive can't stall it.
SCAN_DEPTH = 6
SCAN_MAX_DIRS = 20000
_SKIP_DIRS = {'.kestrel', '.git', 'node_modules', '$recycle.bin', 'system volume information'}


def years_available(store: dict) -> list[str]:
    """Years with at least one bird photo, newest first."""
    out = set()
    for e in store.get('folders', {}).values():
        if isinstance(e, dict) and not e.get('excluded'):
            for y, v in (e.get('years') or {}).items():
                if isinstance(v, dict) and int(v.get('bird_photos') or 0) > 0:
                    out.add(y)
    return sorted(out, reverse=True)


def _streak(days: list[str]) -> int:
    best = run = 0
    prev = None
    for d in days:
        try:
            cur = _dt.date.fromisoformat(d)
        except ValueError:
            continue
        run = run + 1 if prev is not None and (cur - prev).days == 1 else 1
        best = max(best, run)
        prev = cur
    return best


def summary(store: dict, year: str) -> dict:
    """Everything the Rewind panels show for ``year``. Pure."""
    totals = Counter()
    by_photos: Counter = Counter()
    by_scenes: Counter = Counter()
    days: Counter = Counter()
    families: dict[str, str] = {}
    folders = 0
    for e in store.get('folders', {}).values():
        if not isinstance(e, dict) or e.get('excluded'):
            continue
        y = (e.get('years') or {}).get(year)
        if not isinstance(y, dict):
            continue
        folders += 1
        families.update(e.get('families') or {})
        for k in ('photos', 'bird_photos', 'birds_detected', 'favorites', 'accepted', 'rejected'):
            totals[k] += int(y.get(k) or 0)
        by_photos.update({k: int(v) for k, v in (y.get('species_photos') or {}).items()})
        by_scenes.update({k: int(v) for k, v in (y.get('species_scenes') or {}).items()})
        days.update({k: int(v) for k, v in (y.get('days') or {}).items()})
    months = [0] * 12
    for d, n in days.items():
        if d[:4] == year and d[5:7].isdigit() and 1 <= int(d[5:7]) <= 12:
            months[int(d[5:7]) - 1] += n
    ordered = sorted(days)
    biggest = max(days.items(), key=lambda kv: (kv[1], kv[0])) if days else None
    return {
        'year': year,
        'folders': folders,
        **{k: totals[k] for k in ('photos', 'bird_photos', 'birds_detected', 'favorites', 'accepted', 'rejected')},
        'species_count': len(set(by_photos) | set(by_scenes)),
        'top_by_photos': [{'name': n, 'count': c} for n, c in by_photos.most_common(TOP_SPECIES)],
        'top_by_scenes': [{'name': n, 'count': c} for n, c in by_scenes.most_common(TOP_SPECIES)],
        **photo_stats.family_fields(by_scenes, by_photos, families),
        'months': months,
        'top_month': (months.index(max(months)) + 1) if any(months) else 0,
        'days_out': len(days),
        'longest_streak': _streak(ordered),
        'biggest_day': {'date': biggest[0], 'bird_photos': biggest[1]} if biggest else None,
        'days': {d: days[d] for d in ordered},
        'first_day': ordered[0] if ordered else '',
        'last_day': ordered[-1] if ordered else '',
    }


# ── Build your Rewind: count a whole library ─────────────────────────────────

def find_analyzed_folders(root: str, depth: int = SCAN_DEPTH, max_dirs: int = SCAN_MAX_DIRS) -> list[str]:
    """Every folder under ``root`` (itself included) that holds a Kestrel database."""
    found: list[str] = []
    seen = 0
    stack = [(os.path.realpath(root), 0)]
    while stack and seen < max_dirs:
        path, level = stack.pop()
        seen += 1
        if os.path.isfile(os.path.join(path, '.kestrel', 'kestrel_database.csv')):
            found.append(path)
        if level >= depth:
            continue
        try:
            with os.scandir(path) as it:
                for d in it:
                    if d.name.lower() in _SKIP_DIRS or d.name.startswith('.'):
                        continue
                    if d.is_dir(follow_symlinks=False):
                        stack.append((d.path, level + 1))
        except OSError as e:
            warn(f'[rewind] skipped an unreadable folder: {e}')
    return sorted(found)


_build_lock = threading.Lock()
_build: dict = {'running': False, 'found': 0, 'done': 0, 'counted': 0, 'finished': False}


def build_status() -> dict:
    with _build_lock:
        return dict(_build)


def build_from_folder(root: str, skip=None, done=None) -> bool:
    """Summarise every analysed folder under ``root`` in the background.
    ``skip(path)`` leaves a folder being written; ``done()`` runs at the end."""
    with _build_lock:
        if _build['running']:
            return False
        _build.update(running=True, found=0, done=0, counted=0, finished=False)

    def _work():
        try:
            folders = find_analyzed_folders(root)
            with _build_lock:
                _build['found'] = len(folders)
            for path in folders:
                kdir = os.path.join(path, '.kestrel')
                if not (skip and skip(path)) and photo_stats.needs_refresh(path, kdir):
                    if photo_stats.collect_folder(path, kdir) is not None:
                        with _build_lock:
                            _build['counted'] += 1
                with _build_lock:
                    _build['done'] += 1
            info(f'[rewind] library counted: {len(folders)} analysed folders')
            if done is not None:
                done()
        except Exception as e:  # worker thread: never break the app
            warn(f'[rewind] build failed: {e}')
        finally:
            with _build_lock:
                _build.update(running=False, finished=True)

    threading.Thread(target=_work, name='kestrel-rewind-build', daemon=True).start()
    return True
