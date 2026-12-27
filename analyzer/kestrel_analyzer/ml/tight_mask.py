"""A photo-sized mask that stores only the box around its true pixels.

A bird usually covers a few percent of the frame, so enlarging, comparing and measuring full-size
masks spends most of its time on empty pixels, once per bird.
"""

from __future__ import annotations

import cv2
import numpy as np

_BLOCK = 128


class TightMask:
    """``data`` (bool) placed at row ``y0``, column ``x0`` of a ``shape``-sized empty mask."""

    dtype = np.dtype(bool)
    ndim = 2

    def __init__(self, data: np.ndarray, y0: int, x0: int, shape: tuple[int, int]):
        self.shape = (int(shape[0]), int(shape[1]))
        m8 = data.view(np.uint8)
        self.area = int(cv2.countNonZero(m8)) if data.size else 0
        if self.area:
            x, y, w, h = cv2.boundingRect(m8)
            self.x0, self.y0 = x0 + x, y0 + y
            self.data = data[y:y + h, x:x + w]
        else:
            self.x0 = self.y0 = 0
            self.data = np.zeros((0, 0), dtype=bool)
        self.y1, self.x1 = self.y0 + self.data.shape[0], self.x0 + self.data.shape[1]

    @property
    def extent(self) -> tuple[int, int, int, int, int]:
        return self.area, self.x0, self.y0, self.x1, self.y1

    def crop(self, y0: int, y1: int, x0: int, x1: int) -> np.ndarray:
        """The same pixels as ``full_mask[y0:y1, x0:x1]`` for a box inside the frame."""
        out = np.zeros((max(0, y1 - y0), max(0, x1 - x0)), dtype=bool)
        r0, r1, c0, c1 = max(y0, self.y0), min(y1, self.y1), max(x0, self.x0), min(x1, self.x1)
        if r1 > r0 and c1 > c0:
            out[r0 - y0:r1 - y0, c0 - x0:c1 - x0] = self.data[r0 - self.y0:r1 - self.y0, c0 - self.x0:c1 - self.x0]
        return out

    def count(self, y0: int, y1: int, x0: int, x1: int) -> int:
        """True pixels inside a box."""
        r0, r1, c0, c1 = max(y0, self.y0), min(y1, self.y1), max(x0, self.x0), min(x1, self.x1)
        if r1 <= r0 or c1 <= c0:
            return 0
        return int(cv2.countNonZero(
            self.data[r0 - self.y0:r1 - self.y0, c0 - self.x0:c1 - self.x0].view(np.uint8)))

    def __array__(self, dtype=None, copy=None):
        full = np.zeros(self.shape, dtype=bool)
        full[self.y0:self.y1, self.x0:self.x1] = self.data
        return full if dtype is None else full.astype(dtype)

    def astype(self, dtype) -> np.ndarray:
        return self.__array__(dtype)


def _axis(n_out: int, n_in: int, lo: int, hi: int):
    """Source index and weight of output positions lo..hi, as in cv2's INTER_LINEAR.

    Weights come from float64 positions, which matches cv2 with IPP (x86) to within rounding."""
    scale = n_in / n_out
    f = (np.arange(lo, hi, dtype=np.float64) + 0.5) * scale - 0.5
    i = np.floor(f).astype(np.int64)
    w = (f - i).astype(np.float32)
    w[i < 0] = 0.0
    i = np.maximum(i, 0)
    end = i >= n_in - 1
    w[end] = 0.0
    i = np.minimum(i, n_in - 1)
    return i, np.minimum(i + 1, n_in - 1), w


def _out_range(first: int, last: int, n_in: int, n_out: int) -> tuple[int, int]:
    """Output positions that can touch source samples first..last, with a pixel to spare."""
    r = n_out / n_in
    return max(0, int((first - 1.0) * r) - 1), min(n_out, int((last + 2.0) * r) + 2)


def enlarge(frame: np.ndarray, out_hw: tuple[int, int]) -> TightMask:
    """``cv2.resize(frame, out, INTER_LINEAR) > 0``, computed only where it can be true."""
    out_h, out_w = int(out_hw[0]), int(out_hw[1])
    in_h, in_w = frame.shape
    x, y, w, h = cv2.boundingRect((frame > 0).view(np.uint8))
    if w == 0 or h == 0:
        return TightMask(np.zeros((0, 0), dtype=bool), 0, 0, (out_h, out_w))
    y0, y1 = _out_range(y, y + h - 1, in_h, out_h)
    x0, x1 = _out_range(x, x + w - 1, in_w, out_w)
    if (y1 - y0) * (x1 - x0) > out_h * out_w // 2:  # cv2 is faster once most of the frame is needed
        full = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_LINEAR) > 0.0
        return TightMask(full, 0, 0, (out_h, out_w))
    xa, xb, wx = _axis(out_w, in_w, x0, x1)
    ya, yb, wy = _axis(out_h, in_h, y0, y1)
    r0, r1 = int(ya[0]), int(yb[-1]) + 1
    src = frame[r0:r1]
    wide = src[:, xa] * (1.0 - wx) + src[:, xb] * wx
    out = np.empty((y1 - y0, x1 - x0), dtype=bool)
    for s in range(0, y1 - y0, _BLOCK):
        e = slice(s, s + _BLOCK)
        b = wy[e, None]
        v = wide[ya[e] - r0]
        v *= 1.0 - b
        v2 = wide[yb[e] - r0]
        v2 *= b
        v += v2
        np.greater(v, 0.0, out=out[e])
    return TightMask(out, y0, x0, (out_h, out_w))
