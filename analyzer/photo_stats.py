"""Lifetime photography stats: what the Stats panel, milestones and share card show.

Each analyzed folder gets one summary entry in ``<app data>/stats/photo_stats.json``.
The entry records ``STATS_VERSION`` and the CSV's size and mtime, so a folder
whose entry is missing, older than this version, or out of date with its CSV
is summarised again the next time it is opened (the per-folder backfill flag).
Entries stay after a folder is deleted or its drive is unplugged: the stats
describe every photo the user has taken, not what is on disk today.

The newest crop of each species is kept as a small JPEG under
``<app data>/stats/crops/`` for the same reason. Nothing is written to
``.kestrel/``, so the shared folder schema is untouched.

Entries hold numbers and English species names only. Folder paths are hashed
into the entry key and never stored, so the file can later be synced without
leaking where photos live. ``fingerprint`` identifies the same set of photos
copied to another place or machine, so it is counted once.

Nothing here imports UI or bridge code.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import threading
import time
from collections import Counter

from kestrel_analyzer.atomic_io import write_bytes_atomic, write_json_atomic
from settings_utils import _get_user_data_dir, info, warn

#: Bump when a summary's meaning or shape changes; older entries are backfilled.
STATS_VERSION = 1
#: The scene grid's default species-confidence threshold, so stats match what
#: the user sees with default settings.
SPECIES_CONFIDENCE = 0.75
TOP_SPECIES = 5
CROP_EDGE_PX = 640
MAX_SPECIES_PER_FOLDER = 2000
_PLACEHOLDER_SPECIES = {'', 'unknown', 'n/a', 'none', 'nan', 'no bird'}
_STORE_LOCK = threading.Lock()


def stats_dir() -> str:
    return os.path.join(_get_user_data_dir(), 'stats')


def _store_path() -> str:
    return os.path.join(stats_dir(), 'photo_stats.json')


def _crops_dir() -> str:
    return os.path.join(stats_dir(), 'crops')


def folder_key(root: str) -> str:
    norm = os.path.normcase(os.path.realpath(root))
    return hashlib.sha256(norm.encode('utf-8', 'surrogatepass')).hexdigest()[:24]


def species_slug(name: str) -> str:
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60] or 'species'
    return f'{slug}-{hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]}'


def _num(value, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if v == v else default  # NaN -> default


def _is_species(name: str) -> bool:
    return name.strip().lower() not in _PLACEHOLDER_SPECIES


def _is_bird_row(row: dict) -> bool:
    """A photo where Kestrel found a bird: it has a crop and took the bird route.

    Rows with no detection have crop_path "N/A"; wildlife (non-bird) rows carry
    family "N/A".
    """
    crop = (row.get('crop_path') or '').strip()
    if not crop or crop.upper() == 'N/A':
        return False
    return (row.get('family') or '').strip().upper() != 'N/A'


# ── Summarising one folder ───────────────────────────────────────────────────

def _read_rows(db_path: str) -> list[dict]:
    with open(db_path, 'r', encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def _read_scenedata(kestrel_dir: str) -> dict:
    path = os.path.join(kestrel_dir, 'kestrel_scenedata.json')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        warn(f'[stats] scene data unreadable, using the CSV alone: {e}')
        return {}
    return data if isinstance(data, dict) else {}


def _scene_species(rows: list[dict], scene: dict | None) -> set[str]:
    """Species of one scene: the user's finalized tags, else confident IDs."""
    tags = (scene or {}).get('user_tags') or {}
    if tags.get('finalized') and isinstance(tags.get('species'), list):
        named = {str(s) for s in tags['species'] if isinstance(s, str) and _is_species(s)}
        if named:
            return named
    out = set()
    for r in rows:
        name = (r.get('species') or '').strip()
        if _is_species(name) and _num(r.get('species_confidence')) >= SPECIES_CONFIDENCE:
            out.add(name)
    return out


def _fingerprint(rows: list[dict]) -> str:
    h = hashlib.sha256()
    for name, taken in sorted((r.get('filename') or '', r.get('capture_time') or '') for r in rows):
        h.update(f'{name}\0{taken}\n'.encode('utf-8', 'surrogatepass'))
    return h.hexdigest()[:24]


def _ratings_counts(scenedata: dict, bird_names: set[str]) -> int:
    ratings = scenedata.get('image_ratings')
    if not isinstance(ratings, dict):
        return 0
    return sum(1 for fn, v in ratings.items() if fn in bird_names and _num(v) > 0)


def summarize_rows(rows: list[dict], scenedata: dict) -> dict:
    """One folder's summary from its CSV rows and scene data. Pure."""
    birds = [r for r in rows if _is_bird_row(r)]
    by_scene: dict[str, list[dict]] = {}
    for r in birds:
        by_scene.setdefault(str(r.get('scene_count') or '0'), []).append(r)
    scenes_meta = scenedata.get('scenes') if isinstance(scenedata.get('scenes'), dict) else {}

    species_scenes: Counter = Counter()
    crops: dict[str, dict] = {}
    for sid, scene_rows in by_scene.items():
        names = _scene_species(scene_rows, scenes_meta.get(sid))
        taken = max((r.get('capture_time') or '' for r in scene_rows), default='')
        for name in names:
            species_scenes[name] += 1
            matching = [r for r in scene_rows if (r.get('species') or '') == name] or scene_rows
            best = max(matching, key=lambda r: _num(r.get('quality'), -1.0))
            if name not in crops or taken >= crops[name]['taken']:
                crops[name] = {'taken': taken, 'crop': (best.get('crop_path') or '').strip()}

    times = sorted(t for t in (r.get('capture_time') or '' for r in birds) if t)
    culled = Counter((r.get('culled') or '').strip() for r in birds)
    bird_names = {r.get('filename') or '' for r in birds}
    top = dict(species_scenes.most_common(MAX_SPECIES_PER_FOLDER))
    return {
        'version': STATS_VERSION,
        'fingerprint': _fingerprint(rows),
        'photos': len(rows),
        'bird_photos': len(birds),
        'scenes': len(by_scene),
        'species_scenes': top,
        'first_taken': times[0] if times else '',
        'last_taken': times[-1] if times else '',
        'favorites': sum(1 for r in birds if (r.get('favorite') or '').strip() not in ('', '0', 'false')),
        'accepted': culled.get('accept', 0),
        'rejected': culled.get('reject', 0),
        'rated': _ratings_counts(scenedata, bird_names),
        '_crops': {k: v for k, v in crops.items() if k in top},
    }


# ── Store ────────────────────────────────────────────────────────────────────

def load_store() -> dict:
    try:
        with open(_store_path(), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        warn(f'[stats] stats file unreadable, starting again: {e}')
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get('folders'), dict):
        data['folders'] = {}
    if not isinstance(data.get('crops'), dict):
        data['crops'] = {}
    return data


def _csv_signature(db_path: str) -> tuple[int, float] | None:
    try:
        st = os.stat(db_path)
    except OSError:
        return None
    return int(st.st_size), round(st.st_mtime, 3)


def needs_refresh(root: str, kestrel_dir: str, store: dict | None = None) -> bool:
    """True when this folder's entry is missing, from an older version or stale."""
    sig = _csv_signature(os.path.join(kestrel_dir, 'kestrel_database.csv'))
    if sig is None:
        return False
    entry = (store or load_store())['folders'].get(folder_key(root))
    if not isinstance(entry, dict) or entry.get('version') != STATS_VERSION:
        return True
    return [entry.get('csv_size'), entry.get('csv_mtime')] != list(sig)


def _resolve_crop(kestrel_dir: str, rel: str) -> str | None:
    """Absolute path of a CSV crop_path, only if it stays inside .kestrel/."""
    if not rel or rel.upper() == 'N/A':
        return None
    parts = [p for p in re.split(r'[\\/]+', rel) if p and p != '.']
    if parts and parts[0].lower() == '.kestrel':
        parts = parts[1:]
    if not parts or '..' in parts:
        return None
    base = os.path.realpath(kestrel_dir)
    path = os.path.realpath(os.path.join(base, *parts))
    if os.path.commonpath([base, path]) != base or not os.path.isfile(path):
        return None
    return path


def _make_thumbnail(src: str) -> bytes | None:
    from PIL import Image, ImageOps  # Pillow is already bundled for previews
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert('RGB')
            im.thumbnail((CROP_EDGE_PX, CROP_EDGE_PX))
            buf = io.BytesIO()
            im.save(buf, 'JPEG', quality=86)
            return buf.getvalue()
    except (OSError, ValueError) as e:
        warn(f'[stats] crop thumbnail failed: {e}')
        return None


def _update_crops(store: dict, kestrel_dir: str, candidates: dict) -> None:
    """Keep the newest crop of each species as a small JPEG in app data."""
    for name, cand in candidates.items():
        have = store['crops'].get(name)
        if isinstance(have, dict) and have.get('taken', '') > cand['taken']:
            continue
        src = _resolve_crop(kestrel_dir, cand['crop'])
        data = _make_thumbnail(src) if src else None
        if not data:
            continue
        fname = species_slug(name) + '.jpg'
        write_bytes_atomic(os.path.join(_crops_dir(), fname), data)
        store['crops'][name] = {'taken': cand['taken'], 'file': fname}


def collect_folder(root: str, kestrel_dir: str) -> dict | None:
    """Summarise one folder into the store. Returns the new entry, or None."""
    db_path = os.path.join(kestrel_dir, 'kestrel_database.csv')
    sig = _csv_signature(db_path)
    if sig is None:
        return None
    try:
        rows = _read_rows(db_path)
    except (OSError, csv.Error, UnicodeDecodeError) as e:
        warn(f'[stats] could not read the folder database: {e}')
        return None
    summary = summarize_rows(rows, _read_scenedata(kestrel_dir))
    candidates = summary.pop('_crops')
    summary.update(csv_size=sig[0], csv_mtime=sig[1], updated=int(time.time()))
    with _STORE_LOCK:
        store = load_store()
        store['folders'][folder_key(root)] = summary
        _update_crops(store, kestrel_dir, candidates)
        write_json_atomic(_store_path(), store, indent=None)
    info(f'[stats] folder summarised: {summary["bird_photos"]} bird photos, {summary["scenes"]} scenes')
    return summary


_inflight: set[str] = set()
_inflight_lock = threading.Lock()


def collect_folder_async(root: str, kestrel_dir: str, only_if_stale: bool = True) -> bool:
    """Summarise in a background thread; at most one run per folder at a time."""
    key = folder_key(root)
    with _inflight_lock:
        if key in _inflight:
            return False
        if only_if_stale and not needs_refresh(root, kestrel_dir):
            return False
        _inflight.add(key)

    def _work():
        try:
            collect_folder(root, kestrel_dir)
        except Exception as e:  # worker thread: stats must never break browsing
            warn(f'[stats] folder summary failed: {e}')
        finally:
            with _inflight_lock:
                _inflight.discard(key)

    threading.Thread(target=_work, name='kestrel-photo-stats', daemon=True).start()
    return True


# ── Totals ───────────────────────────────────────────────────────────────────

def aggregate(store: dict) -> dict:
    """Lifetime totals over every folder; copies of one folder count once."""
    latest: dict[str, dict] = {}
    for entry in store.get('folders', {}).values():
        if not isinstance(entry, dict):
            continue
        fp = str(entry.get('fingerprint') or id(entry))
        if fp not in latest or entry.get('updated', 0) > latest[fp].get('updated', 0):
            latest[fp] = entry
    entries = list(latest.values())

    def total(field: str) -> int:
        return int(sum(_num(e.get(field)) for e in entries))

    species: Counter = Counter()
    for e in entries:
        for name, n in (e.get('species_scenes') or {}).items():
            species[name] += int(_num(n))
    firsts = [e['first_taken'] for e in entries if e.get('first_taken')]
    lasts = [e['last_taken'] for e in entries if e.get('last_taken')]
    birds, scenes = total('bird_photos'), total('scenes')
    return {
        'folders': len(entries),
        'photos': total('photos'),
        'bird_photos': birds,
        'scenes': scenes,
        'avg_burst': round(birds / scenes, 1) if scenes else 0,
        'species_count': len(species),
        'top_species': [{'name': n, 'scenes': c} for n, c in species.most_common(TOP_SPECIES)],
        'first_taken': min(firsts) if firsts else '',
        'last_taken': max(lasts) if lasts else '',
        'favorites': total('favorites'),
        'accepted': total('accepted'),
        'rejected': total('rejected'),
        'rated': total('rated'),
    }


def crop_bytes(store: dict, species: str) -> bytes | None:
    entry = store.get('crops', {}).get(species)
    if not isinstance(entry, dict):
        return None
    fname = str(entry.get('file') or '')
    if not re.fullmatch(r'[a-z0-9-]+\.jpg', fname):
        return None
    try:
        with open(os.path.join(_crops_dir(), fname), 'rb') as f:
            return f.read()
    except OSError:
        return None
