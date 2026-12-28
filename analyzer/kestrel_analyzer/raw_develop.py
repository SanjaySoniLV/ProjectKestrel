"""Fast RAW develop: LibRaw unpacks the file, a small native library does the rest.

The library (source in analyzer/native/, built by tools/build_native.py) reproduces
LibRaw's white balance, AHD demosaic and colour conversion in one multi-threaded pass.
Everything here returns ``None`` when the library is missing or a file is outside what
it handles, and callers then use LibRaw or NumPy, so it is never required.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

import numpy as np

from .native_library import NativeLibrary

# Formats whose output was compared with LibRaw across many cameras. Everything else, and
# any file in these without a plain Bayer or X-Trans mosaic, takes LibRaw's path.
SUPPORTED_EXTENSIONS = frozenset({".cr2", ".cr3", ".arw", ".nef", ".orf", ".rw2", ".raf", ".dng"})

# Panasonic bodies write 0 for a sensor pixel known to be dead.
_ZERO_MEANS_DEAD = frozenset({".rw2"})
_MAX_DEAD_PIXELS = 100_000

_XYZ_RGB = np.array(
    [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]]
)
_D65_WHITE = np.array([0.95047, 1.0, 1.08883], dtype=np.float32)

_ALLOW_AVX2 = 1  # 0 forces the baseline code path, which must give the same image


def _declare(lib: ctypes.CDLL) -> None:
    u8, u16, f32 = (ctypes.POINTER(t) for t in (ctypes.c_uint8, ctypes.c_uint16, ctypes.c_float))
    i32, i64, c_int = ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int64), ctypes.c_int
    lib.kestrel_develop.argtypes = [u16, c_int, c_int, c_int, i32, f32, f32, f32, f32, u16, c_int, c_int]
    lib.kestrel_luminance_at_ranks.argtypes = [u16, c_int, c_int, i64, c_int, f32, c_int]
    lib.kestrel_apply_lut.argtypes = [u16, ctypes.c_int64, u8, u8, c_int]
    lib.kestrel_develop_xtrans.argtypes = lib.kestrel_develop.argtypes
    for fn in (lib.kestrel_develop, lib.kestrel_develop_xtrans, lib.kestrel_luminance_at_ranks, lib.kestrel_apply_lut):
        fn.restype = c_int


_library = NativeLibrary("raw_develop", _declare)


def _load() -> ctypes.CDLL | None:
    return _library.get()


def available() -> bool:
    return _load() is not None


def thread_count() -> int:
    return max(1, min(os.cpu_count() or 1, 16))


def _ptr(array: np.ndarray, ctype):
    return array.ctypes.data_as(ctypes.POINTER(ctype))


def _camera_to_srgb(raw, is_dng: bool | None) -> np.ndarray | None:
    """LibRaw's ``rgb_cam``: a DNG's own matrix, else derived from the camera's XYZ matrix.

    Olympus files hold a matrix too, but LibRaw only applies it on request. ``None`` when it
    matters whether this is a DNG and that is not known."""
    from_file = np.array(raw.color_matrix, dtype=np.float64)[:3, :3]
    if from_file[0, 0] > 0.125 and is_dng is not False:
        return from_file.astype(np.float32) if is_dng else None
    cam_rgb = np.array(raw.rgb_xyz_matrix, dtype=np.float64)[:3] @ _XYZ_RGB
    totals = cam_rgb.sum(axis=1, keepdims=True)
    if not np.all(totals > 0.00001):
        return None
    return np.linalg.inv(cam_rgb / totals).astype(np.float32)


def _camera_to_xyz(rgb_cam: np.ndarray) -> np.ndarray:
    """Accumulated in float32 in LibRaw's order, so rounding matches."""
    out = np.zeros((3, 3), dtype=np.float32)
    for i in range(3):
        for j in range(3):
            total = np.float32(0)
            for k in range(3):
                term = np.float32(_XYZ_RGB[i, k] * float(rgb_cam[k, j]) / float(_D65_WHITE[i]))
                total = np.float32(float(total) + float(term))
            out[i, j] = total
    return out


def _white_level(raw, visible: np.ndarray, black: np.ndarray) -> float:
    """Sensor range above black. LibRaw lowers it to the brightest sample when that is close."""
    period = len(black)
    limit = float(raw.white_level) - float(min(raw.black_level_per_channel))
    brightest = max(
        float(visible[y::period, x::period].max()) - float(black[y, x]) for y in range(period) for x in range(period)
    )
    return brightest if limit * 0.75 < brightest < limit else limit


def _repair_dead_pixels(visible: np.ndarray) -> np.ndarray | None:
    """Replace each 0 with the mean of its same-colour neighbours, as LibRaw does. In reading
    order, so that a repaired pixel counts for the next one."""
    rows, cols = np.nonzero(visible == 0)
    if not rows.size:
        return visible
    if rows.size > _MAX_DEAD_PIXELS:
        return None
    out = np.array(visible)
    for row, col in zip(rows.tolist(), cols.tolist(), strict=True):
        near = out[max(row - 2, row % 2):row + 3:2, max(col - 2, col % 2):col + 3:2]
        count = np.count_nonzero(near)
        if count:
            out[row, col] = int(near.sum()) // count
    return out


def _is_known_mosaic(raw) -> bool:
    pattern = raw.raw_pattern
    if pattern is None or raw.num_colors != 3:
        return False
    if pattern.shape == (6, 6):
        # rawpy leaves out part of an X-Trans file's black levels, so only BundledRaw will do.
        return hasattr(raw, "black_level_offsets")
    layouts = (b"RGGB", b"BGGR", b"GRBG", b"GBRG")
    return pattern.shape == (2, 2) and bytes(raw.color_desc[i] for i in pattern.ravel()) in layouts


def develop_linear(
    raw, image_path: str | os.PathLike | None, is_dng: bool | None = None
) -> np.ndarray | None:
    """Return what ``raw.postprocess(gamma=(1, 1), no_auto_bright=True, output_bps=16,
    use_camera_wb=True)`` would, or ``None`` if this file needs LibRaw's own path.

    *is_dng* is for a rawpy object, which cannot tell: some cameras' DNGs are named .CR2."""
    extension = Path(image_path).suffix.lower() if image_path is not None else ""
    if extension not in SUPPORTED_EXTENSIONS:
        return None
    if is_dng is None:
        is_dng = getattr(raw, "is_dng", True if extension == ".dng" else None)
    lib = _load()
    if lib is None:
        return None
    sizes = raw.sizes
    if not _is_known_mosaic(raw) or sizes.pixel_aspect != 1.0 or sizes.flip not in ROTATIONS:
        return None
    wb = np.array(raw.camera_whitebalance, dtype=np.float32)
    if wb[3] == 0:
        wb[3] = wb[1]
    rgb_cam = _camera_to_srgb(raw, is_dng)
    if rgb_cam is None or not np.all(wb > 0.00001):
        return None
    visible = raw.raw_image_visible
    if visible.shape != (sizes.height, sizes.width) or visible.strides[1] != 2:
        return None
    if extension in _ZERO_MEANS_DEAD and not is_dng:
        visible = _repair_dead_pixels(visible)
        if visible is None:
            return None

    pattern = np.ascontiguousarray(raw.raw_pattern, dtype=np.int32)
    black = np.array(raw.black_level_per_channel, dtype=np.float32)[pattern]
    black += np.asarray(getattr(raw, "black_level_offsets", 0), dtype=np.float32)
    limit = _white_level(raw, visible, black)
    if limit <= 0:
        return None
    scale = wb / wb.min() * np.float32(65535.0) / np.float32(limit)
    height, width = visible.shape
    out = np.empty((height, width, 3), dtype=np.uint16)
    develop = lib.kestrel_develop if pattern.shape == (2, 2) else lib.kestrel_develop_xtrans
    status = develop(
        _ptr(visible, ctypes.c_uint16), height, width, visible.strides[0] // 2,
        _ptr(pattern, ctypes.c_int32),
        _ptr(black, ctypes.c_float),
        _ptr(np.ascontiguousarray(scale[pattern]), ctypes.c_float),
        _ptr(_camera_to_xyz(rgb_cam), ctypes.c_float),
        _ptr(np.ascontiguousarray(rgb_cam), ctypes.c_float),
        _ptr(out, ctypes.c_uint16), thread_count(), _ALLOW_AVX2,
    )
    if status != 0:
        return None
    quarter_turns = ROTATIONS[sizes.flip]
    return np.ascontiguousarray(np.rot90(out, quarter_turns)) if quarter_turns else out


# LibRaw's flip code -> counter-clockwise quarter turns. Mirrored codes are left to LibRaw.
ROTATIONS = {0: 0, 3: 2, 5: 1, 6: 3}


def luminance_at_ranks(linear_u16: np.ndarray, ranks: list[int]) -> np.ndarray | None:
    """The float32 luminance values at these ascending ranks of the sorted frame."""
    lib = _load()
    if lib is None or not linear_u16.flags.c_contiguous:
        return None
    wanted = np.asarray(ranks, dtype=np.int64)
    out = np.empty(wanted.size, dtype=np.float32)
    status = lib.kestrel_luminance_at_ranks(
        _ptr(linear_u16, ctypes.c_uint16), linear_u16.shape[0], linear_u16.shape[1],
        _ptr(wanted, ctypes.c_int64), wanted.size, _ptr(out, ctypes.c_float), thread_count(),
    )
    return out if status == 0 else None


def apply_lut(image_u16: np.ndarray, lut_u8: np.ndarray) -> np.ndarray | None:
    """``lut_u8[image_u16]`` on several threads."""
    lib = _load()
    if lib is None or not image_u16.flags.c_contiguous:
        return None
    out = np.empty(image_u16.shape, dtype=np.uint8)
    status = lib.kestrel_apply_lut(
        _ptr(image_u16, ctypes.c_uint16), image_u16.size, _ptr(lut_u8, ctypes.c_uint8),
        _ptr(out, ctypes.c_uint8), thread_count(),
    )
    return out if status == 0 else None
