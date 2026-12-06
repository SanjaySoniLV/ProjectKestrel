"""Read-only streaming of the videos shown on the timeline.

A video can be gigabytes, far too big to pass through the JS bridge as
base64 the way photos are. Instead the bridge (``video_bridge``) checks the
file is a video inside a folder the user opened, then registers it here and
hands the page ``/media/<token>``. The local server's GET handler streams
that token's file with HTTP Range support, so the ``<video>`` element can
seek without reading the whole file.

Only registered files are served. Tokens are random, live for the process,
and a request can only name a token, never a path. Nothing here writes.
"""
from __future__ import annotations

import os
import re
import secrets
import threading
from collections import OrderedDict

ROUTE_PREFIX = '/media/'
_MAX_TOKENS = 512
_CHUNK = 1024 * 1024
_TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{20,64}$')
_RANGE_RE = re.compile(r'^bytes=(\d*)-(\d*)$')

_lock = threading.Lock()
_by_token: "OrderedDict[str, tuple[str, str]]" = OrderedDict()
_by_path: dict[str, str] = {}


def register(path: str, mime: str) -> str:
    """Return the URL path that serves ``path``. The caller has validated it."""
    real = os.path.realpath(path)
    with _lock:
        token = _by_path.get(real)
        if token and token in _by_token:
            _by_token.move_to_end(token)
            return ROUTE_PREFIX + token
        token = secrets.token_urlsafe(24)
        _by_token[token] = (real, mime)
        _by_path[real] = token
        while len(_by_token) > _MAX_TOKENS:
            _old, (old_path, _m) = _by_token.popitem(last=False)
            _by_path.pop(old_path, None)
    return ROUTE_PREFIX + token


def lookup(token: str):
    """(path, mime) for a token, or None."""
    if not _TOKEN_RE.match(token or ''):
        return None
    with _lock:
        return _by_token.get(token)


def parse_range(header: str, size: int):
    """(start, end) inclusive for a single ``bytes=`` range, None for the
    whole file, or 'invalid' when the range cannot be satisfied."""
    if not header:
        return None
    m = _RANGE_RE.match(header.strip())
    if not m or (not m.group(1) and not m.group(2)):
        return 'invalid'
    if m.group(1):
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else size - 1
    else:  # suffix range: the last N bytes
        n = int(m.group(2))
        if n == 0:
            return 'invalid'
        start, end = max(0, size - n), size - 1
    end = min(end, size - 1)
    if start > end or start >= size:
        return 'invalid'
    return start, end


def serve(handler, url_path: str) -> None:
    """Answer a GET for ``/media/<token>`` on ``handler`` (a request handler)."""
    token = url_path[len(ROUTE_PREFIX):].split('?', 1)[0]
    hit = lookup(token)
    if not hit:
        handler.send_error(404)
        return
    path, mime = hit
    try:
        f = open(path, 'rb')
    except OSError:
        handler.send_error(404)
        return
    with f:
        size = os.fstat(f.fileno()).st_size
        rng = parse_range(handler.headers.get('Range', ''), size)
        if rng == 'invalid':
            handler.send_response(416)
            handler.send_header('Content-Range', f'bytes */{size}')
            handler.send_header('Content-Length', '0')
            handler.end_headers()
            return
        start, end = rng if rng else (0, size - 1)
        length = max(0, end - start + 1)
        handler.send_response(206 if rng else 200)
        handler.send_header('Content-Type', mime)
        handler.send_header('Accept-Ranges', 'bytes')
        handler.send_header('Content-Length', str(length))
        if rng:
            handler.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        handler.end_headers()
        f.seek(start)
        remaining = length
        try:
            while remaining > 0:
                chunk = f.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # The player seeks by dropping the connection; that is normal.
