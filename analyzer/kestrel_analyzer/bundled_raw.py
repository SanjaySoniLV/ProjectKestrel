"""Open RAW files with the LibRaw build that ships with Kestrel, once it has proved itself.

The library (source in analyzer/native/libraw/, built by tools/build_native.py) is a newer
LibRaw than rawpy's, with threaded decoders. It covers cameras rawpy cannot read yet. It
is trusted per kind of file (camera, compression and frame size): the first file of each
kind is also decoded by rawpy, and

* if both read the same sensor data and calibration, the kind is trusted;
* otherwise the camera's own embedded JPEG decides, because either side can be the wrong
  one: rawpy opens some new cameras with the wrong colours.

rawpy handles everything else, and everything when the library is missing.
"""
from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from types import SimpleNamespace

import cv2
import numpy as np
import rawpy

from . import raw_develop
from .logging_utils import info, warn
from .native_library import NativeLibrary


# Raise this and RAW_INFO_VERSION in raw_reader.cpp together when RawInfo or a call changes.
# A library left over from an older build would otherwise fill the fields with wrong values.
_INFO_VERSION = 3


class _RawInfo(ctypes.Structure):
    """Mirrors RawInfo in analyzer/native/libraw/raw_reader.cpp."""

    _fields_ = [
        ("visible", ctypes.POINTER(ctypes.c_uint16)),
        ("height", ctypes.c_int32),
        ("width", ctypes.c_int32),
        ("stride", ctypes.c_int32),
        ("flip", ctypes.c_int32),
        ("is_dng", ctypes.c_int32),
        ("colors", ctypes.c_int32),
        ("period", ctypes.c_int32),
        ("pattern", ctypes.c_int32 * 36),
        ("black", ctypes.c_int32 * 4),
        ("white", ctypes.c_int32),
        ("black_offset", ctypes.c_int32 * 36),
        ("white_balance", ctypes.c_float * 4),
        ("camera_matrix", ctypes.c_float * 9),
        ("xyz_matrix", ctypes.c_float * 9),
        ("pixel_aspect", ctypes.c_float),
        ("color_desc", ctypes.c_char * 8),
        ("make", ctypes.c_char * 64),
        ("model", ctypes.c_char * 64),
        ("decoder", ctypes.c_char * 64),
    ]


def _declare(lib: ctypes.CDLL) -> None:
    version = lib.kestrel_raw_info_version()
    if version != _INFO_VERSION:
        raise OSError(f"built for version {version}, need {_INFO_VERSION}: run python tools/build_native.py")
    handle = ctypes.c_void_p
    lib.kestrel_raw_open.argtypes = [
        ctypes.c_char_p, ctypes.c_int64, ctypes.c_int, ctypes.POINTER(handle), ctypes.POINTER(_RawInfo),
    ]
    lib.kestrel_raw_open.restype = ctypes.c_int
    lib.kestrel_raw_close.argtypes = [handle]
    lib.kestrel_raw_close.restype = None
    lib.kestrel_raw_error.argtypes = [ctypes.c_int]
    lib.kestrel_raw_error.restype = ctypes.c_char_p
    lib.kestrel_raw_version.argtypes = []
    lib.kestrel_raw_version.restype = ctypes.c_char_p


_library = NativeLibrary("raw_reader", _declare)


def available() -> bool:
    return _library.get() is not None and raw_develop.available()


class BundledRaw:
    """The parts of ``rawpy.RawPy`` that ``raw_develop.develop_linear`` reads."""

    def __init__(self, path: str):
        """Raises ``ValueError`` when the library cannot read the file as a plain mosaic."""
        lib = _library.get()
        if lib is None:
            raise ValueError("the bundled RAW library is not available")
        self._lib = lib
        self._path = path
        self._fallback: rawpy.RawPy | None = None
        self._handle = ctypes.c_void_p()
        with open(path, "rb") as f:
            self._data = f.read()  # LibRaw reads from this buffer until close()
        info_ = _RawInfo()
        status = lib.kestrel_raw_open(
            self._data, len(self._data), raw_develop.thread_count(), ctypes.byref(self._handle), ctypes.byref(info_)
        )
        if status != 0:
            raise ValueError(lib.kestrel_raw_error(status).decode("ascii", "replace"))
        if not info_.visible:
            self.close()
            raise ValueError("not a plain mosaic")
        self.kind = (info_.make, info_.model, info_.decoder, info_.height, info_.width)
        self.is_dng = bool(info_.is_dng)
        self.num_colors = info_.colors
        self.color_desc = info_.color_desc
        period = info_.period
        self.raw_pattern = np.array(info_.pattern[:period**2], dtype=np.uint8).reshape(period, period)
        self.sizes = SimpleNamespace(
            height=info_.height, width=info_.width, flip=info_.flip, pixel_aspect=info_.pixel_aspect
        )
        self.camera_whitebalance = list(info_.white_balance)
        self.color_matrix = np.array(info_.camera_matrix, dtype=np.float32).reshape(3, 3)
        self.rgb_xyz_matrix = np.array(info_.xyz_matrix, dtype=np.float32).reshape(3, 3)
        self.black_level_per_channel = list(info_.black)
        # What rawpy does not report: black levels that also vary by position.
        self.black_level_offsets = np.array(info_.black_offset[:period**2]).reshape(period, period)
        self.white_level = info_.white
        # The last row may end before a full stride, so view only what is there.
        length = (info_.height - 1) * info_.stride + info_.width
        flat = np.ctypeslib.as_array(info_.visible, shape=(length,))
        self.raw_image_visible = np.lib.stride_tricks.as_strided(
            flat, (info_.height, info_.width), (info_.stride * 2, 2), writeable=False
        )

    def postprocess(self, **kwargs) -> np.ndarray:
        """LibRaw's own rendering, for the rare mosaic ``develop_linear`` leaves to it."""
        if self._fallback is None:
            self._fallback = rawpy.imread(self._path)
        return self._fallback.postprocess(**kwargs)

    def close(self) -> None:
        """``raw_image_visible`` is invalid afterwards, so it is dropped."""
        self.raw_image_visible = None
        if self._handle:
            self._lib.kestrel_raw_close(self._handle)
            self._handle = ctypes.c_void_p()
        self._data = b""
        if self._fallback is not None:
            self._fallback.close()
            self._fallback = None

    def __enter__(self) -> BundledRaw:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def __del__(self):
        if getattr(self, "_handle", None):
            self.close()


# ---------------------------------------------------------------------------
# Trust
# ---------------------------------------------------------------------------

_GRID = 64  # pictures are compared as _GRID x _GRID blocks
# On 714 sample files, correct decodes had a colour distance under 0.12 except for a few
# monochrome picture styles; wrong black levels or colours gave 0.13 to 0.34.
_MIN_STRUCTURE = 0.80
_MAX_COLOUR_DISTANCE = 0.12

_verdicts: dict[tuple, bool] = {}
_kind_locks: dict[tuple, threading.Lock] = {}
_registry_lock = threading.Lock()


def same_decode(ours: BundledRaw, theirs: rawpy.RawPy) -> bool:
    """True when both would develop to the same picture."""
    pattern = theirs.raw_pattern
    if pattern is None or pattern.shape != ours.raw_pattern.shape or theirs.num_colors != ours.num_colors:
        return False
    if pattern.max() >= len(theirs.color_desc):  # rawpy misreads the layout of some newer X-Trans files
        return False
    if [ours.color_desc[i] for i in ours.raw_pattern.ravel()] != [theirs.color_desc[i] for i in pattern.ravel()]:
        return False
    if (ours.sizes.height, ours.sizes.width, ours.sizes.flip) != (
        theirs.sizes.height, theirs.sizes.width, theirs.sizes.flip,
    ):
        return False
    numbers = (
        (ours.black_level_per_channel, theirs.black_level_per_channel),
        ([ours.white_level], [theirs.white_level]),
        (ours.camera_whitebalance[:3], theirs.camera_whitebalance[:3]),
        (ours.color_matrix, np.asarray(theirs.color_matrix)[:3, :3]),
        (ours.rgb_xyz_matrix, np.asarray(theirs.rgb_xyz_matrix)[:3]),
    )
    return all(np.allclose(a, b, rtol=1e-5, atol=1e-6) for a, b in numbers) and np.array_equal(
        ours.raw_image_visible, theirs.raw_image_visible
    )


def _blocks(linear: np.ndarray, aspect: float) -> np.ndarray:
    """Mean colour of each block after cropping centrally to *aspect* (width / height)."""
    height, width = linear.shape[:2]
    crop_w, crop_h = min(width, round(height * aspect)), min(height, round(width / aspect))
    top, left = (height - crop_h) // 2, (width - crop_w) // 2
    cropped = linear[top:top + crop_h, left:left + crop_w]
    return cv2.resize(cropped, (_GRID, _GRID), interpolation=cv2.INTER_AREA).astype(np.float32)


def compare_to_preview(linear_u16: np.ndarray, preview_u8: np.ndarray) -> tuple[float, float] | None:
    """How a developed picture relates to the camera's JPEG: (structure correlation, 0 to 1
    when alike; colour distance, 0 when alike). ``None`` if the scene is too flat to tell."""
    to_linear = ((np.arange(256) / 255.0) ** 2.2 * 65535).astype(np.uint16)
    shapes = [linear_u16.shape, preview_u8.shape]
    if (shapes[0][0] > shapes[0][1]) != (shapes[1][0] > shapes[1][1]):
        return None
    # The narrower view of the two, because cameras crop their JPEGs in some modes.
    aspect = shapes[1][1] / shapes[1][0]
    ours, camera = _blocks(linear_u16, aspect), _blocks(to_linear[preview_u8], aspect)
    # Tone curves differ by camera, so compare the order of brightness, not its value.
    ranks = [np.argsort(np.argsort(b.sum(axis=2).ravel())).astype(np.float64) for b in (ours, camera)]
    spread = np.percentile(camera.sum(axis=2), [5, 95])
    if spread[1] < 1.5 * (spread[0] + 200):
        return None
    structure = float(np.corrcoef(ranks[0], ranks[1])[0, 1])
    shares = [b / (b.sum(axis=2, keepdims=True) + 1) for b in (ours, camera)]
    brightness = camera.sum(axis=2)
    usable = (brightness > 3000) & (camera.max(axis=2) < 60000)
    if usable.sum() < _GRID:
        return None
    offset = np.median(shares[0][usable] - shares[1][usable], axis=0)
    return structure, float(np.abs(offset).max())


def _closer_to_preview(
    ours: BundledRaw, theirs: rawpy.RawPy | None, path: str, load_preview: Callable[[str], np.ndarray | None]
) -> bool | None:
    """Whether the camera's JPEG confirms our decode and does not prefer rawpy's."""
    preview = load_preview(path)
    linear = raw_develop.develop_linear(ours, path)
    if preview is None or linear is None:
        return None
    # Some cameras do not mark a turned JPEG as turned, so try it both ways.
    turned = np.rot90(preview, raw_develop.ROTATIONS[ours.sizes.flip])
    results = [(r, p) for p in (preview, turned) if (r := compare_to_preview(linear, p)) is not None]
    if not results:
        return None
    mine, preview = max(results, key=lambda pair: pair[0][0])
    del linear
    if mine[0] < _MIN_STRUCTURE or mine[1] > _MAX_COLOUR_DISTANCE:
        return False
    other_linear = raw_develop.develop_linear(theirs, path, is_dng=ours.is_dng) if theirs is not None else None
    other = compare_to_preview(other_linear, preview) if other_linear is not None else None
    return other is None or (mine[0] >= other[0] - 0.02 and mine[1] <= other[1] + 0.01)


def judge(ours: BundledRaw, path: str, load_preview: Callable[[str], np.ndarray | None]) -> bool | None:
    """True or False when this file settles whether its kind can be trusted, else ``None``."""
    try:
        theirs = rawpy.imread(path)
    except rawpy.LibRawError:
        return _closer_to_preview(ours, None, path, load_preview)
    with theirs:
        try:
            if same_decode(ours, theirs):
                return True
        except rawpy.LibRawError:  # opened, but its sensor data cannot be unpacked
            return _closer_to_preview(ours, None, path, load_preview)
        return _closer_to_preview(ours, theirs, path, load_preview)


def _trusted(ours: BundledRaw, path: str, load_preview: Callable[[str], np.ndarray | None]) -> bool:
    with _registry_lock:
        lock = _kind_locks.setdefault(ours.kind, threading.Lock())
    # Decode workers that meet the same kind wait here, so it is only checked once.
    with lock:
        verdict = _verdicts.get(ours.kind)
        if verdict is None:
            verdict = judge(ours, path, load_preview)
            name = " ".join(part.decode("ascii", "replace") for part in ours.kind[:3])
            if verdict is None:
                warn(f"Bundled RAW decoder not confirmed by {os.path.basename(path)} ({name}); using rawpy for it")
                return False
            _verdicts[ours.kind] = verdict
            info(f"Bundled RAW decoder {'confirmed' if verdict else 'rejected'} for {name}")
        return verdict


def open_raw(path: str, load_preview: Callable[[str], np.ndarray | None]) -> BundledRaw | rawpy.RawPy:
    """Open *path* with the bundled library if its kind of file is trusted, else with rawpy.

    *load_preview* returns a file's embedded JPEG as RGB, or ``None``. Raises what
    ``rawpy.imread`` raises.
    """
    if os.path.splitext(path)[1].lower() not in raw_develop.SUPPORTED_EXTENSIONS or not available():
        return rawpy.imread(path)
    try:
        ours = BundledRaw(path)
    except (OSError, ValueError):
        return rawpy.imread(path)  # reports the reason if it cannot open the file either
    try:
        if _trusted(ours, path, load_preview):
            return ours
    except BaseException:
        ours.close()
        raise
    ours.close()
    return rawpy.imread(path)


def check(path: str) -> str | None:
    """Why this install cannot decode *path* with the bundled libraries, or ``None`` if it can.

    ``open_raw`` falls back to rawpy without failing, so a build that lost the libraries looks healthy.
    """
    if not available():
        return "the bundled RAW libraries are missing or could not be loaded"
    try:
        raw = BundledRaw(path)
    except (OSError, ValueError) as exc:
        return f"the bundled RAW reader could not open {os.path.basename(path)}: {exc}"
    try:
        if raw_develop.develop_linear(raw, path, is_dng=raw.is_dng) is None:
            return f"the bundled RAW library could not develop {os.path.basename(path)}"
    finally:
        raw.close()
    return None
