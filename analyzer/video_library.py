"""Videos beside a folder's photos: find them, date them, remember favorites.

Kestrel shows videos on the timeline but never changes them. Everything here
only reads the video files: no renames, moves or metadata writes. The one
thing that is written is ``.kestrel/kestrel_videos.json``, which holds the
user's favorites keyed by file name, so a favorite never touches the video.

A capture time comes from the MP4/QuickTime ``mvhd`` box when there is one,
else from the file's modified time. See ``pick_capture_time`` for why both
are read.
"""
from __future__ import annotations

import json
import os
import struct
from datetime import datetime, timedelta, timezone
from typing import Optional

from kestrel_analyzer.atomic_io import write_json_atomic

VIDEO_EXTENSIONS = frozenset({
    '.mp4', '.mov', '.m4v', '.avi', '.mts', '.m2ts', '.mkv', '.webm',
    '.3gp', '.mpg', '.mpeg', '.wmv',
})
# Containers WebView2 and WKWebView can usually play. Others are still listed
# on the timeline, and the viewer offers the system video player instead.
PLAYABLE_EXTENSIONS = frozenset({'.mp4', '.mov', '.m4v', '.webm'})
MIME_TYPES = {
    # QuickTime and MP4 share the ISO media layout; WebView2 only plays .mov
    # when it is served as video/mp4.
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.mov': 'video/mp4',
    '.webm': 'video/webm',
}

STORE_NAME = 'kestrel_videos.json'
STORE_VERSION = 1

# Seconds between 1904-01-01 (QuickTime epoch) and 1970-01-01.
_QT_EPOCH_OFFSET = 2082844800
# Box headers read while looking for ``moov``; camera files have a handful.
_MAX_TOP_LEVEL_BOXES = 64
# How close the ``mvhd`` time must be to the file's own clock to be trusted
# as local time rather than UTC.
_CLOCK_MATCH = timedelta(minutes=20)


def is_video_name(name: str) -> bool:
    """True for a plain, visible file name with a video extension."""
    if not name or name.startswith('.') or name != os.path.basename(name):
        return False
    return os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS


def mime_for(path: str) -> str:
    return MIME_TYPES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream')


def _iter_boxes(f, start: int, end: int):
    """Yield (type, payload_start, box_end) for the ISO boxes in [start, end)."""
    pos = start
    for _ in range(_MAX_TOP_LEVEL_BOXES):
        if pos + 8 > end:
            return
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, kind = struct.unpack('>I4s', head)
        payload = pos + 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack('>Q', ext)[0]
            payload = pos + 16
        elif size == 0:
            size = end - pos
        if size < payload - pos:
            return
        yield kind, payload, min(pos + size, end)
        pos += size


def read_mvhd(path: str) -> tuple[Optional[float], Optional[float]]:
    """(creation time as a Unix timestamp, duration in seconds) from ``mvhd``.

    Either is None when the file is not MP4/QuickTime or the field is unset.
    Only box headers and the small ``mvhd`` payload are read, so this is fast
    even when ``moov`` sits at the end of a multi-gigabyte file.
    """
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            for kind, start, end in _iter_boxes(f, 0, size):
                if kind != b'moov':
                    continue
                for sub, s_start, _s_end in _iter_boxes(f, start, end):
                    if sub != b'mvhd':
                        continue
                    f.seek(s_start)
                    data = f.read(32)
                    if len(data) < 20:
                        return None, None
                    if data[0] == 1:
                        created, _mod, scale, dur = struct.unpack('>QQIQ', data[4:32])
                    else:
                        created, _mod, scale, dur = struct.unpack('>IIII', data[4:20])
                    ts = created - _QT_EPOCH_OFFSET if created > _QT_EPOCH_OFFSET else None
                    secs = dur / scale if scale and dur and dur != 0xFFFFFFFF else None
                    return (float(ts) if ts else None), secs
                return None, None
    except (OSError, struct.error):
        pass  # Unreadable or truncated video: it is listed without a time.
    return None, None


def pick_capture_time(mvhd_ts: Optional[float], duration: Optional[float],
                      mtime: Optional[float]) -> Optional[datetime]:
    """The local wall-clock time a video started, as a naive datetime.

    The ``mvhd`` time should be UTC, but many cameras write their local clock
    there instead. The file's modified time is the camera's clock at the end
    of recording (memory cards keep local time), so start = mtime - duration
    tells the two apart: whichever reading of ``mvhd`` lands near it wins.
    When the file has been re-saved and nothing lines up, UTC is assumed.
    Photo capture times are naive local times too, so the two sort together.
    """
    dur = timedelta(seconds=duration or 0)
    ref = datetime.fromtimestamp(mtime) - dur if mtime else None
    if mvhd_ts:
        as_utc = datetime.fromtimestamp(mvhd_ts)  # UTC converted to local
        as_local = datetime.fromtimestamp(mvhd_ts, tz=timezone.utc).replace(tzinfo=None)
        if ref is not None and abs(as_local - ref) <= _CLOCK_MATCH < abs(as_utc - ref):
            return as_local
        return as_utc
    return ref


def _store_path(kestrel_dir: str) -> str:
    return os.path.join(kestrel_dir, STORE_NAME)


def read_store(kestrel_dir: str) -> dict:
    """The folder's video store, or an empty one."""
    try:
        with open(_store_path(kestrel_dir), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {'version': STORE_VERSION, 'videos': {}}
    except (OSError, ValueError) as e:
        raise ValueError(f'Could not read {STORE_NAME}: {e}') from e
    videos = data.get('videos') if isinstance(data, dict) else None
    return {'version': STORE_VERSION, 'videos': videos if isinstance(videos, dict) else {}}


def set_favorite(kestrel_dir: str, filename: str, favorite: bool) -> None:
    """Record or clear a favorite in the store. Never touches the video."""
    store = read_store(kestrel_dir)
    entry = store['videos'].get(filename)
    entry = dict(entry) if isinstance(entry, dict) else {}
    if favorite:
        entry['favorite'] = True
    else:
        entry.pop('favorite', None)
    if entry:
        store['videos'][filename] = entry
    else:
        store['videos'].pop(filename, None)
    write_json_atomic(_store_path(kestrel_dir), store, indent=2)


def list_videos(folder: str, kestrel_dir: str) -> list[dict]:
    """Videos directly in ``folder`` (not subfolders, like analysis), by name."""
    try:
        favorites = read_store(kestrel_dir)['videos']
    except ValueError:
        favorites = {}
    out = []
    with os.scandir(folder) as it:
        for entry in it:
            if not is_video_name(entry.name):
                continue
            try:
                if not entry.is_file():
                    continue
                st = entry.stat()
            except OSError:
                continue
            ts, duration = read_mvhd(entry.path)
            when = pick_capture_time(ts, duration, st.st_mtime)
            ext = os.path.splitext(entry.name)[1].lower()
            fav = favorites.get(entry.name)
            out.append({
                'filename': entry.name,
                'capture_time': when.strftime('%Y-%m-%dT%H:%M:%S') if when else '',
                'duration': round(duration, 2) if duration else None,
                'size': st.st_size,
                'playable': ext in PLAYABLE_EXTENSIONS,
                'favorite': bool(isinstance(fav, dict) and fav.get('favorite')),
            })
    out.sort(key=lambda v: v['filename'].lower())
    return out
