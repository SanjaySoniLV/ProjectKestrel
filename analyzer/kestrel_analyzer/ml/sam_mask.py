"""Prompt and mask geometry for the SAM-HQ decoder.

The decoder graph takes one box and returns a 256 x 256 mask of the encoder's square 1024 x 1024
frame, whose lower part is padding when the photo is wider than tall. The mask is enlarged here and
not in the graph, so that every tensor in the graph has a fixed size.
"""

from __future__ import annotations

import cv2
import numpy as np

FRAME_SIZE = 1024


def box_prompt(box_xyxy, resized_hw: tuple[int, int], original_hw: tuple[int, int]) -> np.ndarray:
    """A pixel box of the photo as the decoder's ``point_coords``: ``[1, 2, 2]`` corners in the frame."""
    (orig_h, orig_w), (res_h, res_w) = original_hw, resized_hw
    x1, y1, x2, y2 = box_xyxy
    return np.array([[[x1 * res_w / orig_w, y1 * res_h / orig_h],
                      [x2 * res_w / orig_w, y2 * res_h / orig_h]]], dtype=np.float32)


def enlarge_mask(low_res: np.ndarray, resized_hw: tuple[int, int], original_hw: tuple[int, int]) -> np.ndarray:
    """The decoder's mask logits as a bool mask the size of the photo."""
    frame = cv2.resize(np.asarray(low_res, dtype=np.float32), (FRAME_SIZE, FRAME_SIZE),
                       interpolation=cv2.INTER_LINEAR)
    frame = frame[: resized_hw[0], : resized_hw[1]]
    return cv2.resize(frame, (original_hw[1], original_hw[0]), interpolation=cv2.INTER_LINEAR) > 0.0
