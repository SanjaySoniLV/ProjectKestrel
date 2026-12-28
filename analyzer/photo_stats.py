"""Lifetime photography stats: what Settings > Stats, milestones and share cards show.

Each analyzed folder gets one entry in ``<app data>/stats/photo_stats.json``,
keyed by the folder's random ``folder_id`` (kept in ``.kestrel/kestrel_metadata.json``).
The ID travels with the folder, so the same folder opened from two computers or
copied to a backup counts once. When the ID is missing (an older build or a
Cloud Compute merge rewrote the metadata file) the entry for the same path
gives it back, so the folder never counts twice on this computer.

An entry records ``STATS_VERSION`` and the CSV's size and mtime. A folder whose
entry is missing, older than this version, or out of date with its CSV is
summarised again the next time it is opened (the per-folder backfill flag).
Entries stay after a folder is deleted or its drive is unplugged, because the
stats describe every photo the user has taken, not what is on disk today. The
user can remove a folder from the stats; it then stays out until added back.

The best crop of each species (a favorite, else an accepted photo, else the
highest quality) is kept as a small JPEG under
``<app data>/stats/crops/``. Crops and paths stay on this computer; only the
numbers and species names are meant to ever leave it.

Nothing here imports UI or bridge code.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
from collections import Counter

from kestrel_analyzer.atomic_io import retry_on_file_lock, write_bytes_atomic, write_json_atomic
from kestrel_analyzer.family_names import current_family
from settings_utils import _get_user_data_dir, info, warn

#: Bump when an entry's meaning or shape changes. Older entries keep counting
#: until their folder is opened again and summarised in the new shape.
STATS_VERSION = 4
#: The scene grid's default species-confidence threshold, so stats match what
#: the user sees with default settings.
SPECIES_CONFIDENCE = 0.75
#: An unconfirmed scene counts at most this many species; past the first, each
#: must be seen in at least half the scene's photos and this many photos.
SCENE_MAX_SPECIES = 3
SCENE_EXTRA_MIN_PHOTOS = 2
#: A crop is kept as a species thumbnail only when the ID and the photo are good.
CROP_MIN_CONFIDENCE = 0.85
CROP_MIN_QUALITY = 0.45
CROP_EDGE_PX = 640
TOP_SPECIES = 5
MAX_SPECIES_PER_FOLDER = 2000
MONTH_TOP_SPECIES = 10
HISTORY_LEN = 20
_PLACEHOLDER_SPECIES = {'', 'unknown', 'n/a', 'none', 'nan', 'no bird'}
_FOLDER_ID_RE = re.compile(r'^[0-9a-f]{32}$')
_STORE_LOCK = threading.Lock()


def stats_dir() -> str:
    return os.path.join(_get_user_data_dir(), 'stats')


def _store_path() -> str:
    return os.path.join(stats_dir(), 'photo_stats.json')


def _crops_dir() -> str:
    return os.path.join(stats_dir(), 'crops')


def _norm_path(root: str) -> str:
    return os.path.normcase(os.path.realpath(root))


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


def _has_subject(row: dict) -> bool:
    crop = (row.get('crop_path') or '').strip()
    return bool(crop) and crop.upper() != 'N/A'


def _is_bird_row(row: dict) -> bool:
    """A photo where Kestrel found a bird. Wildlife rows carry family "N/A"."""
    return _has_subject(row) and (row.get('family') or '').strip().upper() != 'N/A'


def _subject_counts(row: dict) -> tuple[int, int]:
    """(birds, other animals) detected in one photo, from its crop records."""
    try:
        crops = json.loads(row.get('crops_json') or '[]')
    except ValueError:
        crops = []
    if not isinstance(crops, list) or not crops:
        if not _has_subject(row):
            return 0, 0
        return (1, 0) if _is_bird_row(row) else (0, 1)
    birds = animals = 0
    row_is_bird = _is_bird_row(row)
    for c in crops:
        subject = str(c.get('subject') or '') if isinstance(c, dict) else ''
        if subject == 'bird' or (not subject and row_is_bird):
            birds += 1
        else:
            animals += 1
    return birds, animals


# ── Summarising one folder ───────────────────────────────────────────────────

def _read_rows(db_path: str) -> list[dict]:
    with open(db_path, 'r', encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def _read_json_strict(path: str) -> dict:
    """The JSON object in ``path``, {} if there is no such file.

    Raises OSError when the file can't be opened (another program holds it) and
    ValueError when it isn't a JSON object, so that a caller about to write the
    file back doesn't mistake either for an empty one.
    """
    def _load():
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    try:
        data = retry_on_file_lock(_load)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError('not a JSON object')
    return data


def _read_json(path: str) -> dict:
    """``_read_json_strict`` for read-only use: {} when the file is unreadable."""
    try:
        return _read_json_strict(path)
    except (OSError, ValueError) as e:
        warn(f'[stats] {os.path.basename(path)} unreadable: {e}')
        return {}


def _confident(row: dict) -> str:
    name = (row.get('species') or '').strip()
    return name if _is_species(name) and _num(row.get('species_confidence')) >= SPECIES_CONFIDENCE else ''


def _crops(row: dict) -> list[dict]:
    try:
        crops = json.loads(row.get('crops_json') or '[]')
    except ValueError:
        return []
    return [c for c in crops if isinstance(c, dict)] if isinstance(crops, list) else []


def _confident_species(row: dict) -> set[str]:
    """Every species confidently identified in one photo: each bird crop counts,
    so a heron behind a sparrow adds the heron. Rows without crop records fall
    back to the photo's main ID."""
    names = set()
    row_is_bird = _is_bird_row(row)
    for c in _crops(row):
        subject = str(c.get('subject') or '')
        if subject not in ('bird', '') or (not subject and not row_is_bird):
            continue
        name = str(c.get('species') or '').strip()
        if _is_species(name) and _num(c.get('species_confidence')) >= SPECIES_CONFIDENCE:
            names.add(name)
    own = _confident(row)
    if own:
        names.add(own)
    return names


def _tagged_species(scene: dict | None) -> set[str]:
    """The species the user finalized for a scene, or an empty set."""
    tags = (scene or {}).get('user_tags') or {}
    if not tags.get('finalized') or not isinstance(tags.get('species'), list):
        return set()
    return {s for s in tags['species'] if isinstance(s, str) and _is_species(s)}


def _scene_species(rows: list[dict], scene: dict | None) -> set[str]:
    """Species of one scene: the user's finalized tags, else the species seen in
    the most photos, plus up to two more that appear in at least half of them.

    A long burst nearly always has a stray confident misidentification in a
    frame or two; counting it would invent species. A second bird that stays in
    the frame through the burst is real and counts. Mixed flocks undercount a
    little, which is the safer error for a species total."""
    named = _tagged_species(scene)
    if named:
        return named
    votes: Counter = Counter()
    main: Counter = Counter()   # each photo's own ID breaks ties, as the scene list shows it
    for r in rows:
        votes.update(_confident_species(r))
        main[_confident(r)] += 1
    if not votes:
        return set()
    ranked = sorted(votes.items(), key=lambda kv: (-kv[1], -main[kv[0]], kv[0]))
    need = max(SCENE_EXTRA_MIN_PHOTOS, -(-len(rows) // 2))
    return {ranked[0][0]} | {n for n, c in ranked[1:SCENE_MAX_SPECIES] if c >= need}


def _photo_species(row: dict, scene_names: set[str]) -> set[str]:
    """Species one photo counts toward: the scene's only species, else its own IDs."""
    if len(scene_names) == 1:
        return set(scene_names)
    own = _confident_species(row)
    return own & scene_names if scene_names else own


def _species_labels(row: dict) -> set[str]:
    """Species names on a row or its crops, with no confidence bar."""
    names = set()
    own = str(row.get('species') or '').strip()
    if _is_species(own):
        names.add(own)
    for crop in _crops(row):
        label = str(crop.get('species') or '').strip()
        if _is_species(label):
            names.add(label)
    return names


def _row_rank(row: dict) -> tuple:
    return (_pick(row), _num(row.get('quality'), -1.0))


def _crop_from(row: dict, fallback: bool) -> dict:
    out = {'crop': (row.get('crop_path') or '').strip(), 'quality': round(_num(row.get('quality')), 3),
           'pick': _pick(row)}
    if fallback:
        out['fallback'] = True
    return out


def _crop_candidate(rows: list[dict], name: str, tagged: set[str] | None = None) -> dict | None:
    """Best thumbnail for one species in one scene.

    A model species still needs a confident ID that clears the quality bar.
    A species the user finalized does not: the model may have named a different
    bird. One finalized species can use any non-rejected photo in the scene.
    Several finalized species only use a photo whose own ID or a crop ID is
    this species, so two birds don't share one thumbnail. A photo under the
    quality bar is a fallback, and ranks below any crop that cleared the bar.
    """
    tagged = tagged or set()
    pool = [r for r in rows if (r.get('culled') or '').strip() != 'reject']
    if name in tagged and len(tagged) > 1:
        pool = [r for r in pool if name in _species_labels(r)]
        if not pool:
            return None
    elif name not in tagged:
        pool = [r for r in pool if (r.get('species') or '') == name
                and _num(r.get('species_confidence')) >= CROP_MIN_CONFIDENCE
                and _num(r.get('quality'), -1.0) >= CROP_MIN_QUALITY]
        return _crop_from(max(pool, key=_row_rank), False) if pool else None
    good = [r for r in pool if _num(r.get('quality'), -1.0) >= CROP_MIN_QUALITY]
    if good:
        return _crop_from(max(good, key=_row_rank), False)
    return _crop_from(max(pool, key=_row_rank), True) if pool else None


def _pick(row: dict) -> int:
    """2 for a favorite, 1 for an accepted photo, else 0: the user's own choice
    of photo beats the quality score when choosing a species thumbnail."""
    if (row.get('favorite') or '').strip() not in ('', '0', 'false'):
        return 2
    return 1 if (row.get('culled') or '').strip() == 'accept' else 0


def _crop_rank(c: dict) -> tuple:
    # A below-bar fallback ranks under every crop that cleared the bar, so a
    # soft stand-in never blocks a later sharp photo of the same species.
    return (0 if c.get('fallback') else 1, int(c.get('pick') or 0), _num(c.get('quality'), -1.0))


def _month_add(months: dict, row: dict, species: set[str]) -> None:
    month = (row.get('capture_time') or '')[:7]
    if not re.fullmatch(r'\d{4}-\d{2}', month):
        return
    m = months.setdefault(month, {'bird_photos': 0, 'species': Counter()})
    m['bird_photos'] += 1
    m['species'].update(species)


def _tally_scenes(birds: list[dict], scenes_meta: dict) -> dict:
    by_scene: dict[str, list[dict]] = {}
    for r in birds:
        by_scene.setdefault(str(r.get('scene_count') or '0'), []).append(r)
    out = {'scenes': len(by_scene), 'species_scenes': Counter(), 'species_photos': Counter(),
           'months': {}, 'crops': {}, 'row_species': {}, 'year_scenes': {}}
    for sid, rows in by_scene.items():
        scene = scenes_meta.get(sid)
        names = _scene_species(rows, scene)
        tagged = _tagged_species(scene)
        taken = max((r.get('capture_time') or '' for r in rows), default='')
        for name in names:
            out['species_scenes'][name] += 1
            cand = _crop_candidate(rows, name, tagged)
            if cand and (name not in out['crops'] or _crop_rank(cand) > _crop_rank(out['crops'][name])):
                out['crops'][name] = {'taken': taken, **cand}
        scene_year = _year(min((r.get('capture_time') or '' for r in rows), default=''))
        if scene_year:
            out['year_scenes'].setdefault(scene_year, Counter()).update(names)
        for r in rows:
            sp = _photo_species(r, names)
            out['species_photos'].update(sp)
            out['row_species'][id(r)] = sp
            _month_add(out['months'], r, sp)
    return out


def _year(taken: str) -> str:
    return taken[:4] if re.match(r'\d{4}-\d{2}-\d{2}', taken or '') else ''


def _years(rows: list[dict], t: dict) -> dict:
    """Per calendar year, for Kestrel Rewind: what was taken, every species and
    photos per day. Photos without a capture time are left out."""
    years: dict = {}
    for r in rows:
        taken = r.get('capture_time') or ''
        y = _year(taken)
        if not y:
            continue
        e = years.setdefault(y, {'photos': 0, 'bird_photos': 0, 'birds_detected': 0, 'favorites': 0,
                                 'accepted': 0, 'rejected': 0, 'species_photos': Counter(), 'days': Counter()})
        e['photos'] += 1
        culled = (r.get('culled') or '').strip()
        if culled in ('accept', 'reject'):
            e['accepted' if culled == 'accept' else 'rejected'] += 1
        if (r.get('favorite') or '').strip() not in ('', '0', 'false'):
            e['favorites'] += 1
        if _is_bird_row(r):
            e['bird_photos'] += 1
            e['birds_detected'] += _subject_counts(r)[0]
            e['days'][taken[:10]] += 1
            e['species_photos'].update(t['row_species'].get(id(r)) or ())
    for y, e in years.items():
        e['species_photos'] = dict(e['species_photos'].most_common(MAX_SPECIES_PER_FOLDER))
        e['species_scenes'] = dict(t['year_scenes'].get(y, Counter()).most_common(MAX_SPECIES_PER_FOLDER))
        e['days'] = dict(sorted(e['days'].items()))
    return dict(sorted(years.items()))


def _families(rows: list[dict], species: set[str]) -> dict[str, str]:
    """{species: family} for the species this folder counts, from the
    detector's family labels. Family totals are worked out from species totals
    (``family_totals``), so they follow the same counting rules."""
    out: dict[str, str] = {}
    for r in rows:
        for c in [r] + _crops(r):
            name = str(c.get('species') or '').strip()
            fam = current_family(str(c.get('family') or '').strip())
            if name in species and name not in out and fam and fam.lower() not in ('unknown', 'none'):
                out[name] = fam
    return out


def family_totals(species_counts: Counter, families: dict[str, str]) -> Counter:
    """Add species counts up by family. Species with no known family are left out."""
    out: Counter = Counter()
    for name, n in species_counts.items():
        if families.get(name):
            out[families[name]] += n
    return out


def summarize_rows(rows: list[dict], scenedata: dict) -> dict:
    """One folder's numbers from its CSV rows and scene data. Pure."""
    birds = [r for r in rows if _is_bird_row(r)]
    scenes_meta = scenedata.get('scenes') if isinstance(scenedata.get('scenes'), dict) else {}
    t = _tally_scenes(birds, scenes_meta)
    detected = [_subject_counts(r) for r in rows]
    timed = [r.get('capture_time') or '' for r in rows if re.match(r'\d{4}-\d{2}-\d{2}', r.get('capture_time') or '')]
    bird_times = sorted(r.get('capture_time') or '' for r in birds if r.get('capture_time'))
    culled = Counter((r.get('culled') or '').strip() for r in rows)
    ratings = scenedata.get('image_ratings') if isinstance(scenedata.get('image_ratings'), dict) else {}
    keep = set(dict(t['species_scenes'].most_common(MAX_SPECIES_PER_FOLDER))) | set(
        dict(t['species_photos'].most_common(MAX_SPECIES_PER_FOLDER)))
    return {
        'photos': len(rows),
        'bird_photos': len(birds),
        'birds_detected': sum(b for b, _ in detected),
        'animal_photos': sum(1 for r in rows if _has_subject(r) and not _is_bird_row(r)),
        'animals_detected': sum(a for _, a in detected),
        'scenes': t['scenes'],
        'shoots': len({ts[:10] for ts in timed}),
        'timed_photos': len(timed),
        'species_scenes': {k: v for k, v in t['species_scenes'].items() if k in keep},
        'species_photos': {k: v for k, v in t['species_photos'].items() if k in keep},
        'families': _families(rows, keep),
        'first_taken': bird_times[0] if bird_times else '',
        'last_taken': bird_times[-1] if bird_times else '',
        'favorites': sum(1 for r in rows if (r.get('favorite') or '').strip() not in ('', '0', 'false')),
        'accepted': culled.get('accept', 0),
        'rejected': culled.get('reject', 0),
        'rated': sum(1 for v in ratings.values() if _num(v) > 0),
        'months': {m: {'bird_photos': v['bird_photos'], 'species': dict(v['species'].most_common(MONTH_TOP_SPECIES))}
                   for m, v in sorted(t['months'].items())},
        'years': _years(rows, t),
        '_crops': t['crops'],
    }


# ── Store ────────────────────────────────────────────────────────────────────

def load_store() -> dict:
    """The stats store, or its backup when the file is damaged.

    Raises OSError when the file exists but can't be opened: an empty store
    here would be saved over the user's lifetime stats.
    """
    path = _store_path()
    try:
        data = _read_json_strict(path)
    except ValueError as e:
        warn(f'[stats] photo_stats.json is damaged, using its backup: {e}')
        data = _read_json(path + '.bak')
    for key in ('folders', 'crops', 'counters'):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def _keep_previous(_tmp: str) -> None:
    """Before a save: back up the current file, or set it aside if it is damaged."""
    path = _store_path()
    if not os.path.exists(path):
        return
    try:
        _read_json_strict(path)
        keep = path + '.bak'
    except ValueError:
        keep = path + '.damaged'
    try:
        shutil.copyfile(path, keep)
    except OSError as e:
        warn(f'[stats] could not back up photo_stats.json: {e}')


def _save_store(store: dict) -> None:
    write_json_atomic(_store_path(), store, indent=None, before_replace=_keep_previous)


def _entry_for_path(store: dict, root: str) -> tuple[str, dict] | tuple[None, None]:
    norm = _norm_path(root)
    for fid, entry in store['folders'].items():
        if isinstance(entry, dict) and entry.get('path_key') == norm:
            return fid, entry
    return None, None


def folder_id(root: str, kestrel_dir: str, store: dict) -> str:
    """The folder's ID from its metadata, restoring or creating it when missing."""
    meta_path = os.path.join(kestrel_dir, 'kestrel_metadata.json')
    known, _ = _entry_for_path(store, root)
    try:
        meta = _read_json_strict(meta_path)
        fid = str(meta.get('folder_id') or '')
        if _FOLDER_ID_RE.match(fid):
            return fid
        fid = known or uuid.uuid4().hex
        write_json_atomic(meta_path, {**meta, 'folder_id': fid})
    except (OSError, ValueError) as e:
        # A read-only folder (a NAS share, a card), or one whose metadata can't
        # be read and so must not be rewritten, still gets stats on this
        # computer; another computer will count it separately.
        warn(f'[stats] could not save the folder ID, using one for this computer only: {e}')
        fid = known or hashlib.sha256(_norm_path(root).encode('utf-8', 'surrogatepass')).hexdigest()[:32]
    return fid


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
    _, entry = _entry_for_path(store or load_store(), root)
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
    try:
        inside = os.path.commonpath([base, path]) == base
    except ValueError:  # Windows: the two are on different drives
        inside = False
    return path if inside and os.path.isfile(path) else None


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
    """Keep the best crop of each species as a small JPEG in app data: a
    favorite, else an accepted photo, else the highest quality score."""
    for name, cand in candidates.items():
        have = store['crops'].get(name)
        if isinstance(have, dict) and _crop_rank(have) >= _crop_rank(cand):
            continue
        src = _resolve_crop(kestrel_dir, cand['crop'])
        data = _make_thumbnail(src) if src else None
        if not data:
            continue
        fname = species_slug(name) + '.jpg'
        write_bytes_atomic(os.path.join(_crops_dir(), fname), data)
        saved = {'taken': cand['taken'], 'file': fname, 'quality': cand['quality'],
                 'pick': cand.get('pick', 0)}
        if cand.get('fallback'):
            saved['fallback'] = True
        store['crops'][name] = saved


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
    summary = summarize_rows(rows, _read_json(os.path.join(kestrel_dir, 'kestrel_scenedata.json')))
    candidates = summary.pop('_crops')
    now = int(time.time())
    with _STORE_LOCK:
        store = load_store()
        fid = folder_id(root, kestrel_dir, store)
        old_id, old = _entry_for_path(store, root)
        if old_id and old_id != fid:
            store['folders'].pop(old_id, None)   # the folder got a new ID: keep one entry
        prev = store['folders'].get(fid) or old or {}
        history = list(prev.get('history') or [])[-(HISTORY_LEN - 1):]
        history.append({'at': now, 'photos': summary['photos'], 'bird_photos': summary['bird_photos']})
        entry = {
            **summary,
            'version': STATS_VERSION,
            'path': os.path.realpath(root),
            'path_key': _norm_path(root),
            'name': os.path.basename(os.path.realpath(root)),
            'csv_size': sig[0], 'csv_mtime': sig[1],
            'first_seen': prev.get('first_seen') or now,
            'updated': now,
            'excluded': bool(prev.get('excluded')),
            'history': history,
        }
        store['folders'][fid] = entry
        if not entry['excluded']:
            _update_crops(store, kestrel_dir, candidates)
        _save_store(store)
    info(f'[stats] folder summarised: {summary["bird_photos"]} bird photos, {summary["scenes"]} scenes')
    return entry


_inflight: set[str] = set()
_inflight_lock = threading.Lock()


def collect_folder_async(root: str, kestrel_dir: str, only_if_stale: bool = True) -> bool:
    """Summarise in a background thread; at most one run per folder at a time."""
    key = _norm_path(root)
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


_refresh_lock = threading.Lock()
_refresh_running = False


def stale_folders(store: dict) -> list[tuple[str, str]]:
    """(root, .kestrel dir) of every counted folder whose database changed since
    its last summary: an analysis that was still running, or a Cloud Compute
    merge, when the folder was summarised. Folders that are offline are skipped."""
    out = []
    for entry in store.get('folders', {}).values():
        if not isinstance(entry, dict) or entry.get('excluded') or not entry.get('path'):
            continue
        root = str(entry['path'])
        kdir = os.path.join(root, '.kestrel')
        if needs_refresh(root, kdir, store):
            out.append((root, kdir))
    return out


def refresh_stale_async(skip=None, done=None) -> bool:
    """Re-summarise stale folders in one background thread. ``skip(root)`` leaves
    a folder that is being written right now; ``done(n)`` runs afterwards."""
    global _refresh_running
    with _refresh_lock:
        if _refresh_running:
            return False
        _refresh_running = True

    def _work():
        global _refresh_running
        n = 0
        try:
            for root, kdir in stale_folders(load_store()):
                if skip is not None and skip(root):
                    continue
                if collect_folder(root, kdir) is not None:
                    n += 1
            if done is not None:
                done(n)
        except Exception as e:  # worker thread: stats must never break browsing
            warn(f'[stats] refreshing stale folders failed: {e}')
        finally:
            with _refresh_lock:
                _refresh_running = False

    threading.Thread(target=_work, name='kestrel-photo-stats-refresh', daemon=True).start()
    return True


def set_folder_excluded(fid: str, excluded: bool) -> bool:
    """Remove a folder from the totals (or add it back). False if unknown."""
    with _STORE_LOCK:
        store = load_store()
        entry = store['folders'].get(fid)
        if not isinstance(entry, dict):
            return False
        entry['excluded'] = bool(excluded)
        _save_store(store)
    return True


def count_editor_opens(n: int) -> None:
    """Photos sent to the user's editor. Only counted from this version on."""
    if n <= 0:
        return
    with _STORE_LOCK:
        store = load_store()
        store['counters']['editor_opens'] = int(_num(store['counters'].get('editor_opens'))) + int(n)
        _save_store(store)


def update_sync(sent: dict | None = None, removed: list | None = None,
                enabled: bool | None = None, clear: bool = False) -> None:
    """Record account-sync progress (stats_sync.py): the opt-in and what was sent."""
    with _STORE_LOCK:
        store = load_store()
        state = store.get('sync') if isinstance(store.get('sync'), dict) else {}
        done = {} if clear or not isinstance(state.get('sent'), dict) else state['sent']
        done.update(sent or {})
        for fid in removed or []:
            done.pop(fid, None)
        state['sent'] = done
        if enabled is not None:
            state['enabled'] = bool(enabled)
        store['sync'] = state
        _save_store(store)


# ── Totals ───────────────────────────────────────────────────────────────────

_SUMMED = ('photos', 'bird_photos', 'birds_detected', 'animal_photos', 'animals_detected', 'scenes',
           'shoots', 'timed_photos', 'favorites', 'accepted', 'rejected', 'rated')


def aggregate(store: dict) -> dict:
    """Lifetime totals over every folder the user has not removed."""
    entries = [e for e in store.get('folders', {}).values() if isinstance(e, dict) and not e.get('excluded')]
    totals = {k: int(sum(_num(e.get(k)) for e in entries)) for k in _SUMMED}
    by_scene: Counter = Counter()
    by_photo: Counter = Counter()
    families: dict[str, str] = {}
    months: dict = {}
    days: set = set()
    for e in entries:
        for y in (e.get('years') or {}).values():
            if isinstance(y, dict):
                days.update(y.get('days') or {})
        families.update(e.get('families') or {})
        by_scene.update({k: int(_num(v)) for k, v in (e.get('species_scenes') or {}).items()})
        by_photo.update({k: int(_num(v)) for k, v in (e.get('species_photos') or {}).items()})
        for m, v in (e.get('months') or {}).items():
            months[m] = months.get(m, 0) + int(_num((v or {}).get('bird_photos')))
    firsts = [e['first_taken'] for e in entries if e.get('first_taken')]
    lasts = [e['last_taken'] for e in entries if e.get('last_taken')]
    return {
        **totals,
        'folders': len(entries),
        'avg_burst': round(totals['bird_photos'] / totals['scenes'], 1) if totals['scenes'] else 0,
        'avg_shoot': round(totals['timed_photos'] / totals['shoots']) if totals['shoots'] else 0,
        'species_count': len(set(by_scene) | set(by_photo)),
        'days_out': len(days),
        'top_by_scenes': [{'name': n, 'count': c} for n, c in by_scene.most_common(TOP_SPECIES)],
        'top_by_photos': [{'name': n, 'count': c} for n, c in by_photo.most_common(TOP_SPECIES)],
        **family_fields(by_scene, by_photo, families),
        'first_taken': min(firsts) if firsts else '',
        'last_taken': max(lasts) if lasts else '',
        'months': dict(sorted(months.items())),
        'editor_opens': int(_num(store.get('counters', {}).get('editor_opens'))),
    }


def family_fields(by_scene: Counter, by_photo: Counter, families: dict[str, str]) -> dict:
    fam_scenes = family_totals(by_scene, families)
    fam_photos = family_totals(by_photo, families)
    return {
        'family_count': len(set(fam_scenes) | set(fam_photos)),
        'top_families_by_scenes': [{'name': n, 'count': c} for n, c in fam_scenes.most_common(TOP_SPECIES)],
        'top_families_by_photos': [{'name': n, 'count': c} for n, c in fam_photos.most_common(TOP_SPECIES)],
    }


def folder_list(store: dict) -> list[dict]:
    """Every folder in the stats, newest first, for the folder list in Settings."""
    out = []
    for fid, e in store.get('folders', {}).items():
        if not isinstance(e, dict):
            continue
        out.append({'id': fid, 'name': e.get('name') or '', 'path': e.get('path') or '',
                    'photos': int(_num(e.get('photos'))), 'bird_photos': int(_num(e.get('bird_photos'))),
                    'updated': int(_num(e.get('updated'))), 'excluded': bool(e.get('excluded')),
                    'updates': len(e.get('history') or [])})
    return sorted(out, key=lambda f: f['updated'], reverse=True)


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
