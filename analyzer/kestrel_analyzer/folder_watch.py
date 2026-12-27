"""Hands a folder's photos to the analysis, including the ones still being copied into it.

Copying from a card can take longer than analysing, so a run starts while files are arriving and
ends once they stop. ``FolderWatch.names()`` yields one file name at a time and waits when every
finished photo has been handed out but the copy is still going.

What counts as finished differs per system. Windows sets a copied file's full size at the start and
fills it in, so its size says nothing, but the copying program keeps it open for writing. Elsewhere
files grow as they are written, so a file is finished when its size and time stop changing. A file
that ends in zeros is suspicious everywhere (space reserved, not filled yet).

A doubtful photo is only ever delayed. Once the folder has been quiet for a while it is handed out
like any other, and a damaged one gets its Error row.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from bisect import bisect_right
from typing import Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional

from .config import RAW_EXTENSIONS, select_camera_images
from .logging_utils import debug

QUIET_SECONDS = 30.0        # nothing new for this long: the copy is over
SETTLE_SECONDS = 2.0        # size and time unchanged for this long: the file is written
SCAN_SECONDS = 2.0
SCAN_MAX_SHARE = 0.1        # a slow folder (network, thousands of files) is listed less often
OPEN_LIMIT_SECONDS = 600.0  # a file left open this long is not a copy in progress
REREAD_SECONDS = 120.0      # a photo that changes size this soon after arriving was read too early
TAIL_BYTES = 4096

READY, WRITING, UNFILLED, GONE = "ready", "writing", "unfilled", "gone"

# Written beside photos by Kestrel and by editors, so they say nothing about a copy.
_IGNORED_EXTENSIONS = frozenset({".xmp"})


class WatchState(NamedTuple):
    copying: bool                   # files are still arriving
    waiting: bool                   # every finished photo has been handed out
    total: int                      # photos in the folder so far, copied fully or not
    handed: int                     # photos handed out so far, or analysed in an earlier run
    seconds_left: Optional[float]   # while waiting: when the run ends if nothing else arrives. None if
                                    # it is waiting for a file that is still open instead


class _Seen(NamedTuple):
    size: int
    mtime: float
    arrived: float   # when the file turned up
    changed: float   # when its size or time last changed


def _open_for_writing(path: str) -> bool:
    """Whether another program has ``path`` open for writing. Only Windows can tell."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, share_read_delete, open_existing, sharing_violation = 0x80000000, 0x1 | 0x4, 3, 32
    # Refusing to share writing makes this fail while a writer has the file open.
    handle = kernel32.CreateFileW(path, generic_read, share_read_delete, None, open_existing, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return ctypes.get_last_error() == sharing_violation
    kernel32.CloseHandle(handle)
    return False


def file_state(path: str) -> str:
    """``READY``, ``WRITING``, ``UNFILLED`` (ends in zeros) or ``GONE``."""
    try:
        if _open_for_writing(path):
            return WRITING
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - TAIL_BYTES))
            tail = f.read(TAIL_BYTES)
    except FileNotFoundError:
        return GONE
    except OSError:
        return READY  # unreadable for another reason: the decoder reports it properly
    return READY if tail.strip(b"\0") else UNFILLED


class FolderWatch:
    """One run's view of ``folder``. ``begin()`` first, then ``names()`` from a single thread.

    ``finish()`` and ``stop()`` may be called from any thread.
    """

    def __init__(self, folder: str, cancel_event: Optional[threading.Event] = None,
                 on_state: Optional[Callable[[WatchState], None]] = None, quiet_seconds: float = QUIET_SECONDS,
                 scan_seconds: float = SCAN_SECONDS, settle_seconds: float = SETTLE_SECONDS,
                 clock: Callable[[], float] = time.monotonic, wait: Optional[Callable[[float], object]] = None):
        self.folder = folder
        self.sizes: Dict[str, int] = {}  # file name -> size at the last listing
        self.handed: List[str] = []
        self._earlier = 0
        self._cancel_event = cancel_event
        self._on_state = on_state
        self._quiet, self._scan_every, self._settle = quiet_seconds, scan_seconds, settle_seconds
        self._clock = clock
        self._stop, self._finish = threading.Event(), threading.Event()
        self._wake = threading.Event()  # set by finish() and stop() to end a wait early
        self._wait = wait or self._wake.wait
        self._seen: Dict[str, _Seen] = {}
        self._done: Dict[str, Optional[int]] = {}  # handed out or analysed earlier -> size then
        self._pending: List[str] = []
        self._neighbours: Dict[str, tuple] = {}
        self._scanned_at = float("-inf")
        self._next_scan = float("-inf")
        self._quiet_since = float("-inf")
        self._last_state: Optional[WatchState] = None

    # ---- from any thread ----

    def finish(self) -> None:
        """Stop waiting for more photos: the ones already copied are still handed out."""
        self._finish.set()
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set() or (self._cancel_event is not None and self._cancel_event.is_set())

    @property
    def everything_handed(self) -> bool:
        return not self._pending

    @property
    def total(self) -> int:
        """Photos analysed earlier, handed out, and still to hand out."""
        return self._earlier + len(self.handed) + len(self._pending)

    def neighbours(self, name: str) -> tuple:
        """(photo handed out before ``name``, photo expected after it, whether another may come instead)."""
        return self._neighbours[name]

    # ---- the listing ----

    def begin(self, already_done: Iterable[str]) -> None:
        """List the folder for the first time. ``already_done`` names are not handed out."""
        self._scan()
        self._done.update((name, self.sizes.get(name)) for name in already_done)
        self._earlier = len(self._done)
        self._refresh_pending()

    def copying(self) -> bool:
        """Whether files are still arriving, or one is still open for writing."""
        if self._finish.is_set():
            return False
        now = self._clock()
        return now - self._quiet_since < self._quiet or self._held_open(now)

    def _held_open(self, now: float) -> bool:
        if not self._seen:
            return False
        # The newest file may be a long video, which is never handed out but keeps the copy going.
        newest = max(self._seen, key=lambda n: self._seen[n].arrived)
        return any(now - self._seen[n].changed < OPEN_LIMIT_SECONDS and _open_for_writing(self._path(n))
                   for n in {newest, *self._pending})

    def _path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def _scan(self) -> None:
        started, first = self._clock(), not self._seen
        entries = {}
        try:
            with os.scandir(self.folder) as it:
                for e in it:
                    if e.name.startswith(".") or os.path.splitext(e.name)[1].lower() in _IGNORED_EXTENSIONS:
                        continue
                    try:
                        if e.is_file():
                            entries[e.name] = e.stat()
                    except OSError:
                        continue  # deleted or renamed since it was listed
        except OSError as exc:
            # A drive that drops out for a moment: keep the last listing. If it stays away the
            # folder goes quiet, and saving the results reports the problem.
            debug(f"[folder-watch] can't list the folder: {exc}")
            self._next_scan = self._clock() + self._scan_every
            return
        now, wall = self._clock(), time.time()
        seen = {}
        for name, st in entries.items():
            old = self._seen.get(name)
            if old is None:
                # st_ctime is when the copy was created on Windows, and last written elsewhere.
                at = now - max(0.0, wall - st.st_ctime) if first else now
                seen[name] = _Seen(st.st_size, st.st_mtime, at, at)
            elif (old.size, old.mtime) != (st.st_size, st.st_mtime):
                seen[name] = _Seen(st.st_size, st.st_mtime, old.arrived, now)
            else:
                seen[name] = old
            self._quiet_since = max(self._quiet_since, seen[name].changed)
        self._seen = seen
        self.sizes.update((name, st.st_size) for name, st in entries.items())
        for name in self.sizes.keys() - entries.keys():
            del self.sizes[name]
        self._scanned_at = now
        self._next_scan = now + max(self._scan_every, (now - started) / SCAN_MAX_SHARE)
        self._refresh_pending()

    def _refresh_pending(self) -> None:
        self._pending = sorted(n for n in select_camera_images(self._seen) if self._wanted(n))

    def _wanted(self, name: str) -> bool:
        if name not in self._done:
            return True
        size, seen = self._done[name], self._seen[name]
        return (name in self._neighbours and size != seen.size
                and seen.changed - seen.arrived < REREAD_SECONDS)

    # ---- handing out ----

    def names(self) -> Iterator[str]:
        while not self.stopped:
            if self._clock() >= self._next_scan:
                self._scan()
            name = self._next_ready()
            if name is not None:
                self._hand_out(name)
                self._report(waiting=False)
                yield name
                continue
            if not self.copying():
                scanned_at = self._scanned_at
                if not self._finish.is_set() and self._clock() - scanned_at >= self._scan_every:
                    self._scan()  # look once more before calling it finished
                    if self._scanned_at != scanned_at:
                        continue
                self._pending = []  # still being written when the person chose to finish
                self._report(waiting=False)
                return
            self._report(waiting=True)
            self._wake.clear()
            if not (self.stopped or self._finish.is_set()):
                self._wait(min(1.0, self._scan_every))

    def _next_ready(self) -> Optional[str]:
        """The next finished photo in name order, from the last one handed out onwards."""
        if not self._pending:
            return None
        start = bisect_right(self._pending, self.handed[-1]) if self.handed else 0
        for name in self._pending[start:] + self._pending[:start]:
            if self._is_ready(name):
                return name
        return None

    def _is_ready(self, name: str) -> bool:
        seen, now = self._seen[name], self._clock()
        # Judged by the last listing, not by the clock: only a listing can show the file has changed.
        if sys.platform != "win32" and self._scanned_at - seen.changed < self._settle:
            return False
        state = file_state(self._path(name))
        if state == GONE:
            self._pending = [n for n in self._pending if n != name]
            return False
        if state == WRITING:
            return now - seen.changed >= OPEN_LIMIT_SECONDS
        quiet = self._finish.is_set() or now - self._quiet_since >= self._quiet
        if state == UNFILLED:
            return quiet
        return quiet or not self._may_get_a_raw(name)

    def _may_get_a_raw(self, name: str) -> bool:
        """A lone JPEG waits until a later photo has arrived, in case its RAW is the next file."""
        stem, ext = os.path.splitext(name)
        if ext.lower() in RAW_EXTENSIONS:
            return False
        # Files found by one listing share an arrival time; copies mostly go in name order.
        mine = (self._seen[name].arrived, name)
        return not any((s.arrived, n) > mine and os.path.splitext(n)[0].lower() != stem.lower()
                       for n, s in self._seen.items())

    def _hand_out(self, name: str) -> None:
        previous = self.handed[-1] if self.handed else None
        self._pending.remove(name)
        i = bisect_right(self._pending, name)
        following = self._pending[i] if i < len(self._pending) else None
        open_ended = self._clock() - self._quiet_since < self._quiet
        try:  # it may have grown to its full size since the last listing
            self.sizes[name] = os.path.getsize(self._path(name))
        except OSError:
            pass  # gone or unreadable: the decoder reports it
        self._done[name] = self.sizes.get(name)
        self._neighbours[name] = (previous, following, open_ended)
        self.handed.append(name)

    def _report(self, waiting: bool) -> None:
        if self._on_state is None:
            return
        now = self._clock()
        copying = waiting or (not self._finish.is_set() and now - self._quiet_since < self._quiet)
        left = self._quiet - (now - self._quiet_since) if waiting else 0.0
        state = WatchState(copying, waiting, self.total, self._earlier + len(self.handed),
                           left if left > 0 else None)
        if state != self._last_state:
            self._last_state = state
            self._on_state(state)
