"""The size and tight box of a mask, in one pass over the frame."""

from __future__ import annotations

import cv2
import numpy as np


def mask_extent(mask) -> tuple[int, int, int, int, int]:
    """Return (area, x0, y0, x1, y1): the true-pixel count and tight box of a mask.

    x1/y1 are exclusive. Empty masks return area 0 and a zero-size box. This is the
    one full-frame pass a mask needs; later work can stay inside its tight box.
    """
    if hasattr(mask, "extent"):  # a TightMask already knows its box
        return mask.extent
    arr = np.asarray(mask)
    m8 = arr.view(np.uint8) if arr.dtype == np.bool_ else (arr != 0).astype(np.uint8)
    area = int(cv2.countNonZero(m8))
    if area == 0:
        return 0, 0, 0, 0, 0
    x, y, w, h = cv2.boundingRect(m8)
    return area, x, y, x + w, y + h
