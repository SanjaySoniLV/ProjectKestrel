"""What the Live Analysis view shows, and for how long.

Photos can go by faster than the view can fetch and draw them. Each photo is therefore shown whole
(thumbnail, detections, crops and labels together) and held for a moment once its results are in.
Photos that come and go during that time are analyzed as usual but not shown.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

HOLD_SECONDS = 1.0        # a finished photo stays at least this long
UNFINISHED_SECONDS = 0.5  # extra wait before switching to a photo that has no results yet

OVERLAY_MAX_DIM, OVERLAY_QUALITY = 720, 80
CROP_MAX_DIM, CROP_QUALITY = 224, 85


@dataclass
class _Photo:
    # Two sets of preview files, so writing the next photo never touches the one on screen.
    slot: int
    filename: str = ''
    export_path: str = ''
    overlay_rel: str = ''
    crops_rel: list = field(default_factory=list)
    crops_known: bool = False
    detections: list = field(default_factory=list)
    quality: list = field(default_factory=list)
    species: list = field(default_factory=list)
    finished_at: float | None = None


class LivePreview:
    """Feeds the ``current_*`` / ``live_*_ver`` fields of one queue item.

    The ``on_*`` methods run on the analysis thread, ``refresh`` on whichever thread reads the
    status. ``lock`` guards the item and must be held by ``refresh``'s caller.
    """

    def __init__(self, item, lock, write_jpeg, clock=time.monotonic):
        self._item, self._lock, self._write, self._clock = item, lock, write_jpeg, clock
        self._shown = _Photo(slot=1, finished_at=float('-inf'))
        self._next: _Photo | None = None               # waiting for its turn on screen
        self._current: _Photo | None = self._shown     # being analyzed; None when it won't be shown

    # -- callbacks -----------------------------------------------------------

    def on_thumbnail(self, filename: str, export_path: str) -> None:
        with self._lock:
            now = self._clock()
            if self._current is not None and self._current.finished_at is None:
                self._current.finished_at = now  # it ended without results (an error)
            self.refresh()
            if self._next is not None:
                self._current = None
                return
            self._current = self._next = _Photo(1 - self._shown.slot, filename, export_path.replace('\\', '/'))
            self.refresh()

    def on_detection(self, overlay) -> None:
        photo = self._current
        if photo is None:
            return
        rel = self._save(photo, 'overlay', overlay, OVERLAY_MAX_DIM, OVERLAY_QUALITY) if overlay is not None else ''
        with self._lock:
            photo.overlay_rel = rel
            if photo is self._shown:
                self._item.current_overlay_rel = rel
                self._item.live_overlay_ver += bool(rel)

    def on_crops(self, crops: list, confidences: list) -> None:
        photo = self._current
        if photo is None:
            return
        rels = [self._save(photo, f'crop_{i}', crop, CROP_MAX_DIM, CROP_QUALITY)
                for i, crop in enumerate(crops) if crop is not None]
        with self._lock:
            photo.crops_rel = [r for r in rels if r]
            photo.detections = [{'confidence': float(c)} for c in confidences]
            photo.crops_known = True
            if photo is self._shown:
                self._publish_labels(photo)
                self._item.live_crops_ver += 1

    def on_quality(self, results: list) -> None:
        with self._lock:
            if self._current is not None:
                self._current.quality = results
                if self._current is self._shown:
                    self._publish_labels(self._current)

    def on_species(self, results: list) -> None:
        """The last results of a photo: from here on it counts as finished."""
        with self._lock:
            if self._current is not None:
                self._current.species = results
                self._current.finished_at = self._clock()
                if self._current is self._shown:
                    self._publish_labels(self._current)

    # -- what is on screen ---------------------------------------------------

    def refresh(self, final: bool = False) -> None:
        """Switch to the waiting photo when the one on screen has had its time (``final``: right away)."""
        photo, since = self._next, self._shown.finished_at
        if photo is None or since is None:
            return
        wait = HOLD_SECONDS + (UNFINISHED_SECONDS if photo.finished_at is None else 0.0)
        if not final and self._clock() - since < wait:
            return
        self._shown, self._next = photo, None
        if photo.finished_at is not None:
            photo.finished_at = self._clock()  # its time on screen starts now
        item = self._item
        item.current_filename = photo.filename
        item.current_export_path = photo.export_path
        item.current_overlay_rel = photo.overlay_rel
        self._publish_labels(photo)
        item.live_frame_ver += 1
        item.live_overlay_ver += bool(photo.overlay_rel)
        item.live_crops_ver += photo.crops_known

    def _publish_labels(self, photo: _Photo) -> None:
        self._item.current_crops_rel = photo.crops_rel
        self._item.current_detections = photo.detections
        self._item.current_quality_results = photo.quality
        self._item.current_species_results = photo.species

    def _save(self, photo: _Photo, name: str, rgb, max_dim: int, quality: int) -> str:
        """Write one preview JPEG; its path relative to the folder, or '' when it couldn't be written."""
        path = os.path.join(self._item.path, '.kestrel', 'export', f"__live_{name}{'_b' if photo.slot else ''}.jpg")
        if not self._write(path, rgb, max_dim, quality):
            return ''
        return os.path.relpath(path, self._item.path).replace('\\', '/')
