"""Fast RAW develop: LibRaw unpacks the file, a small native library does the rest.

The library (source in analyzer/native/, built by tools/build_native.py) reproduces
LibRaw's white balance, AHD demosaic and colour conversion in one multi-threaded pass.
Everything here returns ``None`` when the library is missing or a file is outside what
it handles, and callers then use LibRaw or NumPy, so it is never required.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path

import numpy as np

_BASENAME = "kestrel_raw_develop"
LIBRARY_NAME = {"win32": f"{_BASENAME}.dll", "darwin": f"lib{_BASENAME}.dylib"}.get(
    sys.platform, f"lib{_BASENAME}.so"
)

# Formats whose output was compared with LibRaw across many cameras. LibRaw scales some
# others (ORF, RW2, PEF) differently, so everything else takes its path.
SUPPORTED_EXTENSIONS = frozenset({".cr2", ".cr3", ".arw", ".nef"})

_XYZ_RGB = np.array(
    [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]]
)
_D65_WHITE = np.array([0.95047, 1.0, 1.08883], dtype=np.float32)

_load_lock = threading.Lock()
_library: ctypes.CDLL | None = None
_load_attempted = False
_ALLOW_AVX2 = 1  # 0 forces the baseline code path, which must give the same image


def _load() -> ctypes.CDLL | None:
    global _library, _load_attempted
    with _load_lock:
        if not _load_attempted:
            _load_attempted = True
            path = Path(__file__).resolve().parent / "native" / LIBRARY_NAME
            if path.is_file():
                try:
                    _library = _declare(ctypes.CDLL(str(path)))
                except (OSError, AttributeError) as exc:
                    print(f"[raw-develop] {path.name} not usable, using LibRaw: {exc}", file=sys.stderr)
        return _library


def _declare(lib: ctypes.CDLL) -> ctypes.CDLL:
    u8, u16, f32 = (ctypes.POINTER(t) for t in (ctypes.c_uint8, ctypes.c_uint16, ctypes.c_float))
    i32, i64, c_int = ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int64), ctypes.c_int
    lib.kestrel_develop.argtypes = [u16, c_int, c_int, c_int, i32, f32, f32, f32, f32, u16, c_int, c_int]
    lib.kestrel_luminance_at_ranks.argtypes = [u16, c_int, c_int, i64, c_int, f32, c_int]
    lib.kestrel_apply_lut.argtypes = [u16, ctypes.c_int64, u8, u8, c_int]
    for fn in (lib.kestrel_develop, lib.kestrel_luminance_at_ranks, lib.kestrel_apply_lut):
        fn.restype = c_int
    return lib


def available() -> bool:
    return _load() is not None


def _threads() -> int:
    return max(1, min(os.cpu_count() or 1, 16))


def _ptr(array: np.ndarray, ctype):
    return array.ctypes.data_as(ctypes.POINTER(ctype))


def _camera_to_srgb(raw) -> np.ndarray | None:
    """LibRaw's ``rgb_cam``: the file's own matrix, else derived from the camera's XYZ matrix."""
    from_file = np.array(raw.color_matrix, dtype=np.float64)[:3, :3]
    if from_file[0, 0] > 0.125:
        return from_file.astype(np.float32)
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


def _white_level(raw, visible: np.ndarray, pattern: np.ndarray, black: np.ndarray) -> float:
    """Sensor range above black. LibRaw lowers it to the brightest sample when that is close."""
    limit = float(raw.white_level) - float(black.min())
    brightest = max(
        float(visible[y::2, x::2].max()) - float(black[pattern[y, x]]) for y in range(2) for x in range(2)
    )
    return brightest if limit * 0.75 < brightest < limit else limit


def develop_linear(raw, image_path: str | os.PathLike | None) -> np.ndarray | None:
    """Return what ``raw.postprocess(gamma=(1, 1), no_auto_bright=True, output_bps=16,
    use_camera_wb=True)`` would, or ``None`` if this file needs LibRaw's own path."""
    if image_path is None or Path(image_path).suffix.lower() not in SUPPORTED_EXTENSIONS:
        return None
    lib = _load()
    if lib is None:
        return None
    pattern = raw.raw_pattern
    sizes = raw.sizes
    if (
        pattern is None
        or pattern.shape != (2, 2)
        or raw.num_colors != 3
        or bytes(raw.color_desc[i] for i in pattern.ravel()) not in (b"RGGB", b"BGGR", b"GRBG", b"GBRG")
        or sizes.pixel_aspect != 1.0
        or sizes.flip not in _ROTATIONS
    ):
        return None
    wb = np.array(raw.camera_whitebalance, dtype=np.float32)
    if wb[3] == 0:
        wb[3] = wb[1]
    rgb_cam = _camera_to_srgb(raw)
    if rgb_cam is None or not np.all(wb > 0.00001):
        return None
    visible = raw.raw_image_visible
    if visible.shape != (sizes.height, sizes.width) or visible.strides[1] != 2:
        return None

    black = np.array(raw.black_level_per_channel, dtype=np.float32)
    limit = _white_level(raw, visible, pattern, black)
    if limit <= 0:
        return None
    scale = wb / wb.min() * np.float32(65535.0) / np.float32(limit)
    pattern = np.ascontiguousarray(pattern, dtype=np.int32)
    height, width = visible.shape
    out = np.empty((height, width, 3), dtype=np.uint16)
    status = lib.kestrel_develop(
        _ptr(visible, ctypes.c_uint16), height, width, visible.strides[0] // 2,
        _ptr(pattern, ctypes.c_int32),
        _ptr(np.ascontiguousarray(black[pattern]), ctypes.c_float),
        _ptr(np.ascontiguousarray(scale[pattern]), ctypes.c_float),
        _ptr(_camera_to_xyz(rgb_cam), ctypes.c_float),
        _ptr(np.ascontiguousarray(rgb_cam), ctypes.c_float),
        _ptr(out, ctypes.c_uint16), _threads(), _ALLOW_AVX2,
    )
    if status != 0:
        return None
    quarter_turns = _ROTATIONS[sizes.flip]
    return np.ascontiguousarray(np.rot90(out, quarter_turns)) if quarter_turns else out


# LibRaw's flip code -> counter-clockwise quarter turns. Mirrored codes are left to LibRaw.
_ROTATIONS = {0: 0, 3: 2, 5: 1, 6: 3}


def luminance_at_ranks(linear_u16: np.ndarray, ranks: list[int]) -> np.ndarray | None:
    """The float32 luminance values at these ascending ranks of the sorted frame."""
    lib = _load()
    if lib is None or not linear_u16.flags.c_contiguous:
        return None
    wanted = np.asarray(ranks, dtype=np.int64)
    out = np.empty(wanted.size, dtype=np.float32)
    status = lib.kestrel_luminance_at_ranks(
        _ptr(linear_u16, ctypes.c_uint16), linear_u16.shape[0], linear_u16.shape[1],
        _ptr(wanted, ctypes.c_int64), wanted.size, _ptr(out, ctypes.c_float), _threads(),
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
        _ptr(out, ctypes.c_uint8), _threads(),
    )
    return out if status == 0 else None
