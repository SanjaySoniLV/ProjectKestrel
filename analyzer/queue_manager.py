"""Analysis queue manager for Project Kestrel.

Provides the QueueManager class which manages a thread-safe sequential queue
for folder analysis, and the _QueueItem dataclass used internally.
"""

from __future__ import annotations

import contextlib
import csv
import math
import os
import shutil
import sys
import threading
import time as _time_mod
from datetime import datetime, timezone

from settings_utils import load_persisted_settings, save_persisted_settings, debug, info, warn, error
from kestrel_analyzer.atomic_io import write_bytes_atomic

# Telemetry — failsafe import (never blocks startup)
try:
    import kestrel_telemetry as _telemetry
except ImportError:
    try:
        from analyzer import kestrel_telemetry as _telemetry
    except ImportError:
        _telemetry = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Optional: AnalysisPipeline from the sibling analyzer module.
# We do a lightweight directory check at import time but defer the actual
# pipeline/ML import until analysis is first requested, so the visualizer
# starts quickly when the user only wants to browse already-analyzed photos.
# ---------------------------------------------------------------------------
_pipeline_import_error = ''
_AnalysisPipeline = None   # populated lazily on first use
_DEFAULT_DETECTOR_NAME = 'mdv5a'
_ALLOWED_DETECTOR_NAMES = {'mdv5a'}


def _coerce_detector_name(value) -> str:
    name = str(value or _DEFAULT_DETECTOR_NAME).strip().lower()
    return name if name in _ALLOWED_DETECTOR_NAMES else _DEFAULT_DETECTOR_NAME


def _coerce_species_regions(value):
    """Per-item species geofence: ``None`` (use settings) or a sanitised list."""
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return None
    vals = [str(v).strip() for v in value if isinstance(v, str) and str(v).strip()]
    if not vals:
        return None
    try:
        try:
            from kestrel_analyzer.bird_catalog import resolve_species_regions
        except ImportError:
            from analyzer.kestrel_analyzer.bird_catalog import resolve_species_regions  # type: ignore
        return resolve_species_regions(vals)
    except Exception:
        return None


def _folder_identity(path: str) -> str:
    """Stable key for comparing photo-folder roots across queue and bridge."""
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _wipe_kestrel_dir(folder_path: str) -> None:
    """Remove ``folder/.kestrel``. Raises on failure; does not swallow errors."""
    kestrel_dir = os.path.join(folder_path, ".kestrel")
    if os.path.isdir(kestrel_dir):
        shutil.rmtree(kestrel_dir)


def _collect_photo_stats(folder_path: str) -> None:
    """Refresh the folder's lifetime-stats entry before the run reports 'done',
    so the milestone check that follows already counts these photos."""
    try:
        import photo_stats
        photo_stats.collect_folder(folder_path, os.path.join(folder_path, '.kestrel'))
    except Exception as e:  # worker thread: stats must never fail an analysis
        warn(f'[queue] photo stats not updated: {e}')


def _count_folder_scenes(folder_path: str) -> int | None:
    """Number of distinct scenes in ``folder/.kestrel/kestrel_database.csv``.

    Used only for the "Kestrel just sorted N photos into M scenes" line in the
    donate prompt, so it is failsafe: None when the CSV is missing, has no
    ``scene_count`` column, or can't be read.
    """
    try:
        db_path = os.path.join(folder_path, ".kestrel", "kestrel_database.csv")
        with open(db_path, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames or "scene_count" not in reader.fieldnames:
                return None
            scenes = {(row.get("scene_count") or "").strip() for row in reader}
        scenes.discard("")
        return len(scenes)
    except Exception:
        return None


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + 'Z'


def _ensure_pipeline_path() -> bool:
    """Insert the analyzer package directory into sys.path if present."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    for candidate in [
        os.path.join(script_dir, '..', 'analyzer'),
        os.path.join(script_dir, 'analyzer'),
        script_dir,
        os.path.join(script_dir, '..'),
    ]:
        candidate = os.path.normpath(candidate)
        if os.path.isdir(os.path.join(candidate, 'kestrel_analyzer')):
            if candidate not in sys.path:
                sys.path.insert(0, candidate)
            return True
    return False


# Lightweight check: just look for the kestrel_analyzer directory (no ML imports)
_PIPELINE_AVAILABLE = _ensure_pipeline_path()
if not _PIPELINE_AVAILABLE:
    _pipeline_import_error = 'kestrel_analyzer package not found alongside the visualizer (expected kestrel_analyzer in repo)'


def _get_pipeline_class():
    """Import and cache AnalysisPipeline on first call (deferred ML import)."""
    global _AnalysisPipeline, _PIPELINE_AVAILABLE, _pipeline_import_error
    debug("[queue] _get_pipeline_class() called, available:", _PIPELINE_AVAILABLE)
    if _AnalysisPipeline is not None:
        return _AnalysisPipeline
    try:
        info("[queue] Importing AnalysisPipeline from kestrel_analyzer.pipeline...")
        from kestrel_analyzer.pipeline import AnalysisPipeline  # type: ignore  # noqa: PLC0415
        info("[queue] AnalysisPipeline imported successfully.")
        _AnalysisPipeline = AnalysisPipeline
        _PIPELINE_AVAILABLE = True
        return _AnalysisPipeline
    except Exception as exc:
        _pipeline_import_error = str(exc)
        _PIPELINE_AVAILABLE = False
        return None


def _quality_to_raw_rating(quality: float) -> int:
    """Map raw quality score to fixed-threshold stars (1-5, or 0 for invalid)."""
    try:
        q = float(quality)
    except (TypeError, ValueError):
        return 0
    if q < 0:
        return 0
    if q < 0.15:
        return 1
    if q < 0.3:
        return 2
    if q < 0.6:
        return 3
    if q < 0.9:
        return 4
    return 5


try:
    from kestrel_analyzer.config import DEFAULT_MAX_CONSECUTIVE_ERRORS as _DEFAULT_MAX_CONSECUTIVE_ERRORS
except Exception:  # pragma: no cover - config import must never block the queue
    _DEFAULT_MAX_CONSECUTIVE_ERRORS = 10

_PIPELINE_WAIT_POLL_S = 0.5
_WAITING_FOR_UPGRADE_MSG = 'Waiting for a folder upgrade to finish'

_GPU_LOST_MESSAGE = (
    'The GPU stopped responding. Progress is saved. '
    'Restart Kestrel, then analyze this folder again to continue on the GPU.'
)

# Live-preview JPEG limits. The Live Analysis dialog shows these in panes a few
# hundred pixels wide, so full-size frames only cost encode time on the analysis
# thread and IPC/base64 time on the UI side.
_LIVE_OVERLAY_MAX_DIM = 720
_LIVE_OVERLAY_QUALITY = 80
_LIVE_CROP_MAX_DIM = 224
_LIVE_CROP_QUALITY = 85


def _write_live_jpeg(path: str, rgb, max_dim: int, quality: int) -> bool:
    """Best-effort write of a small live-preview JPEG from an RGB array.

    Downscales so the long edge is at most ``max_dim`` and writes to a temp file
    then replaces it, so the UI never reads a half-written frame. Returns
    True when the file was replaced; False (never raises) on any failure, in
    which case the previous frame stays in place.
    """
    try:
        import cv2 as _cv2
        h, w = rgb.shape[:2]
        longest = max(h, w)
        if longest > max_dim > 0:
            scale = max_dim / float(longest)
            rgb = _cv2.resize(rgb, (max(1, round(w * scale)), max(1, round(h * scale))),
                              interpolation=_cv2.INTER_AREA)
        ok, buf = _cv2.imencode('.jpg', _cv2.cvtColor(rgb, _cv2.COLOR_RGB2BGR),
                                [_cv2.IMWRITE_JPEG_QUALITY, int(quality)])
        if not ok:
            return False
        # No fsync: a frame is disposable and replaced every few images.
        write_bytes_atomic(path, buf.tobytes(), fsync=False)
        return True
    except Exception:
        return False


class _QueueItem:
    __slots__ = ('copying', 'copy_waiting', 'copy_seconds_left', 'idle_duration', 'idle_start_time',
                 'path', 'name', 'status', 'processed', 'total', 'error',
                 'start_time', 'end_time', 'paused_duration', 'pause_start_time',
                 'current_filename', 'current_export_path', 'current_status_msg',
                 'current_overlay_rel', 'current_crops_rel', 'current_detections',
                 'current_quality_results', 'current_species_results',
                 'initial_processed', 'warning', 'scene_total',
                 # Live-preview change counters: bumped each time the matching
                 # preview image is rewritten, so the UI refetches only on change.
                 'live_frame_ver', 'live_overlay_ver', 'live_crops_ver',
                 # Per-item options (set at enqueue time by the analyze
                 # dialog; honored by the worker just-before processing).
                 'delete_kestrel_on_start', 'skip_if_already_done',
                 # Species geofence for this folder: list of bird_catalog
                 # region codes, ["global"], or None = settings default.
                 'species_regions')

    def __init__(self, path: str, name: str):
        self.path = path
        self.name = name
        self.status = 'pending'   # pending | running | done | error | cancelled
        self.processed = 0
        self.total = 0
        self.error = ''
        self.start_time: float | None = None
        self.end_time: float | None = None
        self.paused_duration: float = 0.0
        self.pause_start_time: float | None = None
        # Files are still arriving in the folder; every photo so far is analyzed; the seconds until
        # Kestrel stops waiting for more (None: unknown). Idle time is not analysis time.
        self.copying: bool = False
        self.copy_waiting: bool = False
        self.copy_seconds_left: float | None = None
        self.idle_duration: float = 0.0
        self.idle_start_time: float | None = None
        self.current_filename: str = ''
        self.current_export_path: str = ''
        self.current_status_msg: str = ''
        self.current_overlay_rel: str = ''
        self.current_crops_rel: list = []
        self.current_detections: list = []
        self.current_quality_results: list = []
        self.current_species_results: list = []
        self.live_frame_ver: int = 0
        self.live_overlay_ver: int = 0
        self.live_crops_ver: int = 0
        self.initial_processed: int = 0  # files already done before this session
        # Persistent, user-facing problem with this folder's run (e.g. results
        # can't be saved). Unlike current_status_msg it is not overwritten per
        # image; the pipeline clears it when the problem goes away.
        self.warning: str = ''
        # Distinct scenes in the folder after a successful run (None until then
        # or when unknown). Feeds the donate prompt's "this run" copy.
        self.scene_total: int | None = None
        # Per-item flags set by the analyze dialog via enqueue's
        # per_item_options. Default False for callers that don't pass them.
        self.delete_kestrel_on_start: bool = False
        self.skip_if_already_done: bool = False
        self.species_regions: list | None = None

    def set_idle(self, idle: bool) -> None:
        now = _time_mod.time()
        if idle and self.idle_start_time is None:
            self.idle_start_time = now
        elif not idle and self.idle_start_time is not None:
            self.idle_duration += now - self.idle_start_time
            self.idle_start_time = None

    def set_watch_state(self, state) -> None:
        """Take over what the pipeline's FolderWatch reports."""
        self.total = state.total
        self.copying = state.copying
        self.copy_waiting = state.waiting and self.processed >= state.handed
        self.copy_seconds_left = state.seconds_left if self.copy_waiting else None
        self.set_idle(self.copy_waiting)

    def end_watch(self) -> None:
        self.set_idle(False)
        self.copying = self.copy_waiting = False
        self.copy_seconds_left = None

    def to_dict(self) -> dict:
        elapsed = 0.0
        if self.start_time is not None:
            end = self.end_time if self.end_time is not None else _time_mod.time()
            raw = end - self.start_time
            paused = self.paused_duration + self.idle_duration
            if self.idle_start_time is not None:
                paused += _time_mod.time() - self.idle_start_time
            if self.pause_start_time is not None:
                paused += _time_mod.time() - self.pause_start_time
            elapsed = max(0.0, raw - paused)
        return {
            'path': self.path,
            'name': self.name,
            'status': self.status,
            'processed': self.processed,
            'total': self.total,
            'error': self.error,
            'elapsed_seconds': round(elapsed, 1),
            'is_paused': self.pause_start_time is not None,
            'copying': self.copying,
            'copy_waiting': self.copy_waiting,
            'copy_seconds_left': None if self.copy_seconds_left is None else math.ceil(self.copy_seconds_left),
            'current_filename': self.current_filename,
            'current_export_path': self.current_export_path,
            'current_status_msg': self.current_status_msg,
            'current_overlay_rel': self.current_overlay_rel,
            'current_crops_rel': list(self.current_crops_rel),
            'current_detections': list(self.current_detections),
            'current_quality_results': list(self.current_quality_results),
            'current_species_results': list(self.current_species_results),
            'live_frame_ver': self.live_frame_ver,
            'live_overlay_ver': self.live_overlay_ver,
            'live_crops_ver': self.live_crops_ver,
            'warning': self.warning,
            'files_this_run': max(0, self.processed - self.initial_processed),
            'scene_total': self.scene_total,
            'species_regions': list(self.species_regions) if self.species_regions else None,
        }


class QueueManager:
    """Thread-safe manager for the sequential folder-analysis queue."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: list = []          # list[_QueueItem]
        self._pause_event = threading.Event()
        self._pause_event.set()         # set = NOT paused
        self._cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        # Claim owned by the running (or just-started) worker. enqueue() starts
        # a successor iff this is False — not by Thread.is_alive(), which stays
        # True while a worker that has already seen an empty queue is exiting.
        self._worker_claimed = False
        self._pipeline = None
        # Held by whoever is using the shared pipeline's models: an analysis run (for the whole run)
        # or one pipeline-3 folder upgrade. load_models() can rebuild the wrapper and classifiers, so
        # two users at once can leave one with a None classifier or a session torn down under it.
        self._pipeline_use = threading.Lock()
        self._use_gpu = True
        self._wildlife_enabled = True
        self._species_detection_enabled = True
        self._detection_threshold = 0.15
        self._scene_time_threshold = 1.0
        self._scene_break_gap_seconds = 0.0
        self._mask_threshold = 0.5
        self._max_bird_crops = 10
        self._parallel_prefetch = 3
        self._detector_name = _DEFAULT_DETECTOR_NAME
        self._retry_errored = False
        # Set when the GPU device is lost during a run ({'file', 'reason'}).
        # A lost device cannot be recovered inside this process, so it stays
        # set until the app is restarted; the UI shows a banner.
        self._gpu_lost: dict | None = None
        self._watch = None   # FolderWatch of the running item

    # ---- public read-only properties ----

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def has_running_writer(self, folder_path: str) -> bool:
        """True if a queue item for ``folder_path`` is currently ``running``.

        ``running`` means ``process_folder`` may be writing CSV/JSON/exports.
        Pending items are not writers yet; the pre-analysis ``.kestrel`` wipe
        happens while the item is still pending.
        """
        folder_key = _folder_identity(folder_path)
        with self._lock:
            return any(
                it.status == "running" and _folder_identity(it.path) == folder_key
                for it in self._items
            )

    def shared_pipeline(self, use_gpu: bool):
        """The manager-lifetime ``AnalysisPipeline`` (created on demand).

        Local jobs that need the analysis models outside the queue -- the
        in-place folder upgrade -- borrow it so the process keeps exactly
        one ONNX session per model (and one ProviderCoordinator) instead of
        loading a second BioCLIP / SigLIP next to the queue's.
        """
        with self._lock:
            if self._pipeline is None:
                cls = _get_pipeline_class()
                if cls is None:
                    raise RuntimeError(f"Analysis could not start: {_pipeline_import_error}")
                self._pipeline = cls(use_gpu=bool(use_gpu), detector_name=self._detector_name)
            else:
                # load_models rebuilds sessions only when this flag changes, so a
                # later borrow (the folder upgrade) must record the requested device.
                self._pipeline.use_gpu = bool(use_gpu)
            return self._pipeline

    @contextlib.contextmanager
    def pipeline_turn(self, cancel_event=None, on_wait=None):
        """Exclusive use of the shared pipeline's models, waiting for the current user to finish.

        Yields True once held, or False if ``cancel_event`` is set by the time it is. ``on_wait`` is
        called once if the models are busy when this starts.
        """
        got = self._pipeline_use.acquire(blocking=False)
        if not got and on_wait is not None:
            on_wait()
        while not got:
            if cancel_event is not None and cancel_event.is_set():
                yield False
                return
            got = self._pipeline_use.acquire(timeout=_PIPELINE_WAIT_POLL_S)
        # A cancel can land between the last check and acquire() succeeding.
        if cancel_event is not None and cancel_event.is_set():
            self._pipeline_use.release()
            yield False
            return
        try:
            yield True
        finally:
            self._pipeline_use.release()

    def _set_pending_msg(self, msg: str) -> None:
        with self._lock:
            for it in self._items:
                if it.status == 'pending':
                    it.current_status_msg = msg

    def get_status(self) -> dict:
        with self._lock:
            return {
                'available': _PIPELINE_AVAILABLE,
                'unavailable_reason': _pipeline_import_error if not _PIPELINE_AVAILABLE else '',
                'running': self.is_running,
                'paused': self.is_paused,
                'items': [it.to_dict() for it in self._items],
                'gpu_lost': dict(self._gpu_lost) if self._gpu_lost else None,
                'gpu_mode': self._gpu_mode(),
            }

    def _gpu_mode(self):
        """What analysis is running on (enhanced GPU / standard GPU / CPU fallback); None until models load."""
        try:
            coord = getattr(getattr(self._pipeline, 'sn_sam', None), 'coord', None)
            from kestrel_analyzer.ml import enhanced_gpu
            return enhanced_gpu.gpu_mode(bool(self._use_gpu), coord, bool(self._gpu_lost))
        except Exception:
            return None

    def cpu_fallbacks(self):
        """Components that fell back to the CPU after a GPU failure in the current pipeline."""
        try:
            return list(self._pipeline.sn_sam.coord.cpu_fallbacks)
        except Exception:
            return []

    # ---- control ----

    def enqueue(
        self,
        paths: list,
        use_gpu: bool = True,
        wildlife_enabled: bool = True,
        species_detection_enabled: bool = True,
        detector_name: str = _DEFAULT_DETECTOR_NAME,
        detection_threshold: float = 0.15,
        scene_time_threshold: float = 1.0,
        scene_break_gap_seconds: float = 0.0,
        mask_threshold: float = 0.5,
        max_bird_crops: int = 10,
        parallel_prefetch: int = 3,
        retry_errored: bool = False,
        # Per-path option map. Keys: path. Values: dict with optional
        # 'delete_kestrel_on_start' and 'skip_if_already_done' booleans, and
        # 'species_regions' (list of region codes or ["global"]).
        # Used by the analyze dialog to defer .kestrel deletion to just-before
        # the worker reaches that folder, and to silently-skip folders the
        # user accidentally queued that are already fully analyzed.
        per_item_options: dict | None = None,
    ) -> dict:
        if not _PIPELINE_AVAILABLE:
            return {'success': False, 'error': f'Analysis could not start: {_pipeline_import_error}'}
        per_item_options = per_item_options or {}
        with self._lock:
            path_to_item = {it.path: it for it in self._items}
            added = 0
            for p in paths:
                existing_item = path_to_item.get(p)
                opts = per_item_options.get(p, {}) if isinstance(per_item_options, dict) else {}
                if existing_item is not None:
                    if existing_item.status in ('done', 'error', 'cancelled'):
                        # Reset finalized item so it can be re-processed
                        existing_item.status = 'pending'
                        existing_item.processed = 0
                        existing_item.total = 0
                        existing_item.error = ''
                        existing_item.start_time = None
                        existing_item.end_time = None
                        existing_item.paused_duration = 0.0
                        existing_item.pause_start_time = None
                        existing_item.idle_duration = 0.0
                        existing_item.idle_start_time = None
                        existing_item.current_filename = ''
                        existing_item.current_export_path = ''
                        existing_item.current_status_msg = ''
                        existing_item.current_overlay_rel = ''
                        existing_item.current_crops_rel = []
                        existing_item.current_detections = []
                        existing_item.current_quality_results = []
                        existing_item.current_species_results = []
                        existing_item.live_frame_ver = 0
                        existing_item.live_overlay_ver = 0
                        existing_item.live_crops_ver = 0
                        existing_item.initial_processed = 0
                        existing_item.delete_kestrel_on_start = bool(opts.get('delete_kestrel_on_start'))
                        existing_item.skip_if_already_done = bool(opts.get('skip_if_already_done'))
                        existing_item.species_regions = _coerce_species_regions(opts.get('species_regions'))
                        added += 1
                    # If already pending/running, leave it alone (don't clobber flags either)
                else:
                    name = os.path.basename(p.rstrip('/\\')) or p
                    new_item = _QueueItem(p, name)
                    new_item.delete_kestrel_on_start = bool(opts.get('delete_kestrel_on_start'))
                    new_item.skip_if_already_done = bool(opts.get('skip_if_already_done'))
                    new_item.species_regions = _coerce_species_regions(opts.get('species_regions'))
                    self._items.append(new_item)
                    added += 1
            # Decide whether to start the worker AND start it while STILL
            # holding the lock, so two concurrent enqueue() calls (e.g. a
            # double-clicked "Start") can't both observe "not running" and start
            # two worker threads on the same _items list.
            #
            # Use _worker_claimed, not Thread.is_alive(). A worker that has
            # already taken the last pending item may still be alive while it
            # exits; is_alive() would then skip starting a successor and leave
            # newly enqueued items stranded.
            should_start = not self._worker_claimed
            if should_start:
                self._cancel_event.clear()
                self._pause_event.set()
                self._use_gpu = use_gpu
                self._wildlife_enabled = wildlife_enabled
                self._species_detection_enabled = bool(species_detection_enabled)
                self._detection_threshold = float(detection_threshold)
                self._scene_time_threshold = float(scene_time_threshold)
                try:
                    self._scene_break_gap_seconds = max(0.0, float(scene_break_gap_seconds))
                except (TypeError, ValueError):
                    self._scene_break_gap_seconds = 0.0
                self._mask_threshold = float(mask_threshold)
                self._detector_name = _coerce_detector_name(detector_name)
                try:
                    max_bird_crops_num = int(float(max_bird_crops))
                except (TypeError, ValueError):
                    max_bird_crops_num = 10
                self._max_bird_crops = max(1, min(20, max_bird_crops_num))
                try:
                    parallel_prefetch_num = int(float(parallel_prefetch))
                except (TypeError, ValueError):
                    parallel_prefetch_num = 3
                self._parallel_prefetch = max(1, min(5, parallel_prefetch_num))
                self._retry_errored = bool(retry_errored)
                self._worker_claimed = True
                self._thread = threading.Thread(target=self._run, daemon=True, name='kestrel-queue')
                # Start under the lock too. If start() ran outside it, a second
                # concurrent enqueue() could acquire the lock in the window
                # between creating the thread and starting it, see an
                # unclaimed worker, and launch a duplicate. start() returns
                # quickly and _run() doesn't take self._lock until later, so
                # holding it here can't deadlock.
                try:
                    self._thread.start()
                except BaseException:
                    self._worker_claimed = False
                    self._thread = None
                    raise
        return {'success': True, 'added': added}

    def pause(self) -> dict:
        self._pause_event.clear()
        with self._lock:
            running = next((it for it in self._items if it.status == 'running'), None)
            if running is not None and running.pause_start_time is None:
                running.pause_start_time = _time_mod.time()
        return {'success': True, 'paused': True}

    def resume(self) -> dict:
        with self._lock:
            running = next((it for it in self._items if it.status == 'running'), None)
            if running is not None and running.pause_start_time is not None:
                running.paused_duration += _time_mod.time() - running.pause_start_time
                running.pause_start_time = None
        self._pause_event.set()
        return {'success': True, 'paused': False}

    def finish_waiting(self) -> dict:
        """Stop waiting for more photos to be copied into the running folder and finish it."""
        watch = self._watch
        if watch is None:
            return {'success': False, 'error': 'No folder is being analyzed'}
        watch.finish()
        return {'success': True}

    def cancel(self) -> dict:
        self._cancel_event.set()
        self._pause_event.set()
        with self._lock:
            for it in self._items:
                if it.status == 'pending':
                    it.status = 'cancelled'
            running = next((it for it in self._items if it.status == 'running'), None)
            if running is not None:
                running.current_status_msg = 'Cancelling\u2026'
        return {'success': True}

    def join_worker(self, timeout: float | None = 120.0) -> bool:
        """Block until the analysis worker thread stops (e.g. after :meth:`cancel`).

        Returns True if no worker is running or the thread joined within *timeout*.
        Returns False if the thread is still alive after waiting (caller may exit anyway).
        """
        t = self._thread
        if t is None:
            return True
        if not t.is_alive():
            return True
        t.join(timeout=timeout)
        return not t.is_alive()

    def clear_done(self) -> dict:
        with self._lock:
            self._items = [it for it in self._items if it.status not in ('done', 'error', 'cancelled')]
        return {'success': True}

    # ---- internal ----

    def _take_next_pending(self):
        """Claim the next pending item, or release the worker claim and return None.

        Idle-exit and enqueue() share ``_worker_claimed`` under this lock so a
        worker that has seen an empty queue cannot leave newly enqueued items
        stranded: either this worker still owns the claim and will see the
        item, or it has released the claim and enqueue() starts a successor.
        """
        with self._lock:
            item = next((it for it in self._items if it.status == 'pending'), None)
            if item is None:
                self._worker_claimed = False
                return None
            # Deliberately does NOT mark the item running. #135 keeps the
            # status 'pending' through the per-item gates so clear_kestrel_data
            # cannot race a wipe against a writer that has not started yet; the
            # call site flips it to 'running' once the gates have passed.
            return item

    def _run(self):
        try:
            with self.pipeline_turn(self._cancel_event,
                                    lambda: self._set_pending_msg(_WAITING_FOR_UPGRADE_MSG)) as ok:
                if ok:
                    self._set_pending_msg('')
                    self._run_loop()
        finally:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._worker_claimed = False

    def _run_loop(self):
        if self._pipeline is None:
            cls = _get_pipeline_class()
            if cls is None:
                with self._lock:
                    for it in self._items:
                        if it.status in ('pending', 'running'):
                            it.status = 'error'
                            it.error = f'Analysis could not start: {_pipeline_import_error}'
                error('[queue] Pipeline unavailable, aborting:', _pipeline_import_error)
                return
            self._pipeline = cls(use_gpu=self._use_gpu, detector_name=self._detector_name)
        else:
            try:
                self._pipeline.detector_name = self._detector_name
                # Propagate the GPU/CPU choice too. The pipeline object is a
                # manager-lifetime singleton reused across runs, and
                # load_models() only rebuilds the model wrapper when
                # pipeline.use_gpu actually changes. Without this, toggling
                # "Use GPU" between runs was silently ignored (the first run's
                # setting stuck for the whole session).
                self._pipeline.use_gpu = self._use_gpu
            except Exception:
                pass

        while not self._cancel_event.is_set():
            item = self._take_next_pending()
            if item is None:
                break

            # The GPU was lost earlier in this process: it cannot come back
            # without a restart, so don't start more work on a dead device.
            if self._gpu_lost and self._use_gpu:
                with self._lock:
                    item.status = 'error'
                    item.end_time = _time_mod.time()
                    item.error = _GPU_LOST_MESSAGE
                continue

            # ── Per-item gates BEFORE marking running / pipeline ──
            # 1. skip_if_already_done — silently mark done without touching
            #    .kestrel if the folder is still fully analyzed with no errors.
            #    Re-inspect now (not at queue-build time) because state might
            #    have changed between dialog confirmation and the worker
            #    reaching this folder. Keep status pending until we know work
            #    will run, so UI clear cannot race a live writer.
            if item.skip_if_already_done and not self._retry_errored:
                try:
                    import folder_inspector as _inspector
                except Exception:
                    try:
                        from analyzer import folder_inspector as _inspector  # type: ignore[no-redef]
                    except Exception:
                        _inspector = None  # type: ignore[assignment]
                if _inspector is not None:
                    try:
                        info_dict = _inspector.inspect_folder(item.path)
                        total = int(info_dict.get('total') or 0)
                        processed = int(info_dict.get('processed') or 0)
                        errored = int(info_dict.get('errored') or 0)
                        if total > 0 and processed >= total and errored == 0:
                            info(f'[queue] Skipping {item.name!r}: already fully analyzed, no errors.')
                            with self._lock:
                                item.status = 'done'
                                item.end_time = _time_mod.time()
                                item.processed = processed
                                item.total = total
                                item.current_status_msg = 'Already analyzed — no work to do'
                            continue
                    except Exception as e:
                        warn(f'[queue] skip_if_already_done inspector failed for {item.path!r}: {e}; proceeding with analysis')

            # 2. delete_kestrel_on_start — wipe .kestrel JUST BEFORE this
            #    folder's analysis begins (NOT at queue-build time). If the
            #    user cancels mid-queue, later folders keep their .kestrel.
            #    Never wipe while a writer already holds this root (status
            #    running); a failed wipe aborts the item instead of analyzing
            #    into a half-deleted directory.
            if item.delete_kestrel_on_start:
                if self.has_running_writer(item.path):
                    with self._lock:
                        item.status = "error"
                        item.end_time = _time_mod.time()
                        item.error = (
                            "Refusing to delete .kestrel while analysis is "
                            "running for this folder"
                        )
                    error(f"[queue] {item.error}: {item.path!r}")
                    continue
                try:
                    _wipe_kestrel_dir(item.path)
                    info(f"[queue] Deleted .kestrel for {item.name!r} (per-item flag)")
                except Exception as e:
                    error(f"[queue] Failed to delete .kestrel for {item.path!r}: {e}")
                    with self._lock:
                        item.status = "error"
                        item.end_time = _time_mod.time()
                        item.error = str(e)
                    continue

            with self._lock:
                item.status = "running"
                item.start_time = _time_mod.time()
                item.initial_processed = 0

            try:
                current_settings = load_persisted_settings()
                if current_settings.get('active_analysis_path') != item.path:
                    current_settings['active_analysis_path'] = item.path
                    save_persisted_settings(current_settings)
            except Exception:
                pass

            try:
                # process_folder() logs a fatal error (e.g. a failed model load
                # or DB read) and returns normally instead of raising, so capture
                # it here; otherwise a folder that never analyzed is marked 'done'.
                fatal_error = {'exc': None}

                def _on_error(kind, exc, _fatal=fatal_error):
                    if kind == 'fatal':
                        _fatal['exc'] = exc

                def _on_progress(processed, total, _it=item):
                    with self._lock:
                        if _it.initial_processed == 0 and processed > 0 and _it.processed == 0:
                            _it.initial_processed = processed
                        _it.processed = processed
                        _it.total = total

                def _on_warning(msg, _it=item):
                    with self._lock:
                        _it.warning = str(msg or '')
                    if msg:
                        warn(f'[queue:{_it.name}]', msg)

                with self._lock:
                    item.warning = ''

                def _on_status(msg, _it=item):
                    with self._lock:
                        _it.current_status_msg = msg
                    debug(f'[queue:{_it.name}]', msg)

                def _on_thumbnail(data, _it=item):
                    with self._lock:
                        _it.current_filename = data.get('filename', '')
                        export_rel = data.get('export_path', '')
                        _it.current_export_path = export_rel.replace('\\', '/')
                        _it.current_overlay_rel = ''
                        _it.current_crops_rel = []
                        _it.current_detections = []
                        _it.current_quality_results = []
                        _it.current_species_results = []
                        _it.live_frame_ver += 1

                def _on_detection(data, _it=item):
                    overlay_np = data.get('overlay')
                    rel = ''
                    if overlay_np is not None:
                        overlay_path = os.path.join(_it.path, '.kestrel', 'export',
                                                     '__live_overlay.jpg')
                        if _write_live_jpeg(overlay_path, overlay_np,
                                            _LIVE_OVERLAY_MAX_DIM, _LIVE_OVERLAY_QUALITY):
                            rel = os.path.relpath(overlay_path, _it.path).replace('\\', '/')
                    with self._lock:
                        _it.current_overlay_rel = rel
                        if rel:
                            _it.live_overlay_ver += 1

                def _on_crops(data, _it=item):
                    crops = data.get('crops') or []
                    confidences = data.get('confidences') or []
                    saved_rels = []
                    export_dir = os.path.join(_it.path, '.kestrel', 'export')
                    for idx, crop in enumerate(crops):
                        if crop is None:
                            continue
                        cp = os.path.join(export_dir, f'__live_crop_{idx}.jpg')
                        if _write_live_jpeg(cp, crop, _LIVE_CROP_MAX_DIM, _LIVE_CROP_QUALITY):
                            saved_rels.append(
                                os.path.relpath(cp, _it.path).replace('\\', '/'))
                    with self._lock:
                        _it.current_crops_rel = saved_rels
                        _it.current_detections = [
                            {'confidence': float(c)} for c in confidences]
                        _it.live_crops_ver += 1

                def _on_quality(data, _it=item):
                    incoming = list(data.get('results') or [])
                    normalized = []
                    for entry in incoming:
                        if not isinstance(entry, dict):
                            continue
                        raw_quality = entry.get('quality', -1)
                        try:
                            quality = float(raw_quality)
                        except (TypeError, ValueError):
                            quality = -1.0
                        raw_rating = _quality_to_raw_rating(quality)
                        normalized.append({
                            'quality': quality,
                            'raw_rating': raw_rating,
                            # Keep legacy field for compatibility with existing UI readers.
                            'rating': raw_rating,
                        })
                    with self._lock:
                        _it.current_quality_results = normalized

                def _on_species(data, _it=item):
                    with self._lock:
                        _it.current_species_results = list(data.get('results') or [])

                def _on_watch_state(state, _it=item):
                    with self._lock:
                        _it.set_watch_state(state)

                from kestrel_analyzer.folder_watch import FolderWatch
                self._watch = FolderWatch(item.path, self._cancel_event, _on_watch_state)
                self._pipeline.process_folder(
                    item.path,
                    watch=self._watch,
                    pause_event=self._pause_event,
                    cancel_event=self._cancel_event,
                    callbacks={
                        'on_status': _on_status,
                        'on_progress': _on_progress,
                        'on_thumbnail': _on_thumbnail,
                        'on_detection': _on_detection,
                        'on_crops': _on_crops,
                        'on_quality': _on_quality,
                        'on_species': _on_species,
                        'on_error': _on_error,
                        'on_warning': _on_warning,
                    },
                    analyzer_name='visualizer-queue',
                    wildlife_enabled=self._wildlife_enabled,
                    species_detection_enabled=self._species_detection_enabled,
                    detection_threshold=self._detection_threshold,
                    scene_time_threshold=self._scene_time_threshold,
                    scene_break_gap_seconds=self._scene_break_gap_seconds,
                    mask_threshold=self._mask_threshold,
                    max_bird_crops=self._max_bird_crops,
                    parallel_prefetch=self._parallel_prefetch,
                    retry_errored=self._retry_errored,
                    species_regions=item.species_regions,
                    stop_on_gpu_loss=bool(self._use_gpu),
                    max_consecutive_errors=_DEFAULT_MAX_CONSECUTIVE_ERRORS,
                )
                self._watch = None
                with self._lock:
                    item.end_watch()
                lost = getattr(self._pipeline, 'gpu_lost', None)
                if isinstance(lost, dict) and lost and self._use_gpu:
                    # Device lost: process_folder stopped at an image boundary
                    # and saved everything done so far. Surface it and stop the
                    # queue; the user restarts Kestrel and re-runs the folder,
                    # which resumes where it left off.
                    self._gpu_lost = dict(lost)
                    error(f'[queue] GPU lost while processing {lost.get("file")!r} in {item.path!r}: '
                          f'{lost.get("reason")}')
                    with self._lock:
                        item.status = 'error'
                        item.end_time = _time_mod.time()
                        item.error = _GPU_LOST_MESSAGE
                    self._send_folder_analytics(item)
                    continue
                error_stop = getattr(self._pipeline, 'error_stop', None)
                if isinstance(error_stop, dict) and error_stop:
                    # Every frame was failing (broken session or device), not
                    # one bad photo. Progress is saved; frames not reached yet
                    # are picked up when the folder is analysed again.
                    msg = (f"Analysis stopped after {error_stop.get('consecutive')} frames in a row "
                           f"failed (last: {error_stop.get('last_file')}). Progress is saved. Restart "
                           "Kestrel and analyze this folder again; failed frames are retried when "
                           "'retry errored' is on.")
                    error(f'[queue] {msg} {error_stop.get("last_error")}')
                    with self._lock:
                        item.status = 'error'
                        item.end_time = _time_mod.time()
                        item.error = msg
                    self._send_folder_analytics(item)
                    continue
                # Counted before the item flips to 'done' so the first status
                # poll that sees 'done' already carries it.
                scene_total = None
                if fatal_error['exc'] is None:
                    # A cancelled run still summarises what it analysed; resuming
                    # it later summarises the folder again.
                    _collect_photo_stats(item.path)
                if not self._cancel_event.is_set() and fatal_error['exc'] is None:
                    scene_total = _count_folder_scenes(item.path)
                with self._lock:
                    if self._cancel_event.is_set():
                        item.status = 'cancelled'
                        item.end_time = _time_mod.time()
                    elif fatal_error['exc'] is not None:
                        # process_folder() caught a fatal error and returned
                        # without raising; surface it as an errored folder rather
                        # than a false 'done'.
                        item.status = 'error'
                        # Some exceptions stringify to '' (e.g. RuntimeError());
                        # fall back to the type name so the UI never shows a
                        # blank error for a failed folder.
                        _exc = fatal_error['exc']
                        item.error = str(_exc) or type(_exc).__name__
                        item.end_time = _time_mod.time()
                    else:
                        item.status = 'done'
                        item.end_time = _time_mod.time()
                        if item.total > 0:
                            item.processed = item.total
                        item.scene_total = scene_total
                self._send_folder_analytics(item)
            except Exception as exc:
                error(f'[queue] Error processing {item.path!r}:', exc)
                self._watch = None
                with self._lock:
                    item.end_watch()
                    item.status = 'error'
                    item.end_time = _time_mod.time()
                    item.error = str(exc) or type(exc).__name__
                self._send_folder_analytics(item)

        info('[queue] Run thread finished.')

    def _send_folder_analytics(self, item):
        """Send per-folder analytics (if opted-in) and completion telemetry (non-optional)."""
        try:
            if _telemetry is None:
                return
            settings = load_persisted_settings()
            machine_id = _telemetry.get_machine_id(settings)
            version = _telemetry._read_version()

            files_this_session = max(0, item.processed - item.initial_processed)

            elapsed = 0.0
            if item.start_time is not None:
                end = item.end_time if item.end_time is not None else _time_mod.time()
                elapsed = max(0.0, (end - item.start_time) - item.paused_duration - item.idle_duration)

            avg_time_per_file_s = elapsed / files_this_session if files_this_session > 0 else 0.0
            completed_at = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            _telemetry.send_analysis_completion_telemetry(
                files_analyzed=files_this_session,
                machine_id=machine_id,
                version=version,
                avg_time_per_file_s=avg_time_per_file_s,
            )

            settings['kestrel_impact_total_files'] = settings.get('kestrel_impact_total_files', 0) + files_this_session
            settings['kestrel_impact_total_seconds'] = round(
                settings.get('kestrel_impact_total_seconds', 0.0) + elapsed, 1
            )

            # Local perf sample, bucketed by compute mode. Used by the Analyze
            # dialog to swap the hardcoded baseline estimate for a per-machine
            # rolling average once enough samples have accrued. Discards small
            # or implausibly-slow runs to avoid poisoning the average:
            #   - imgs < 10: first-folder model-load dominates wall time
            #   - secs/img > 120: something went wrong (e.g. model load failure)
            if files_this_session >= 10 and elapsed > 0:
                secs_per_img = elapsed / files_this_session
                if secs_per_img <= 120.0:
                    mode_key = 'perf_samples_gpu' if self._use_gpu else 'perf_samples_cpu'
                    samples = settings.get(mode_key) or []
                    if not isinstance(samples, list):
                        samples = []
                    samples.append({
                        'imgs': int(files_this_session),
                        'secs': round(float(elapsed), 1),
                        'ts': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                    })
                    settings[mode_key] = samples[-50:]

            save_persisted_settings(settings)

            was_cancelled = (item.status == 'cancelled')
            stats = _telemetry.collect_folder_stats(
                item.path, files_this_session, item.total
            )

            analytics_payload = {
                'folder_path': item.path,
                'files_analyzed': files_this_session,
                'total_files': item.total,
                'active_compute_time_s': elapsed,
                'file_sizes_kb': stats.get('file_sizes_kb', []),
                'file_formats': stats.get('file_formats', {}),
                'was_cancelled': was_cancelled,
                'machine_id': machine_id,
                'version': version,
                'completed_at': completed_at,
            }

            if not settings.get('analytics_consent_shown', False):
                settings['pending_analytics'] = analytics_payload
                save_persisted_settings(settings)
            elif settings.get('analytics_opted_in', False):
                _telemetry.send_folder_analytics(**analytics_payload)
        except Exception:
            pass  # failsafe — never disrupt queue operation


# Module-level singleton — shared across Api and Handler
_queue_manager = QueueManager()
