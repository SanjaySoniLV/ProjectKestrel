"""Work on a decoded frame that needs no model, done in the decode workers.

The main loop waits on one model call after another. Anything it computes between those calls
leaves the GPU idle, so the steps that depend only on the frame's pixels run here instead, while
the models are busy with earlier frames.

Every step is optional: a missing key in the decoded dict makes the main loop compute that value
itself, through the same functions, with the same result.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import cv2
import numpy as np

from .exposure_compensation import linear_to_srgb_u8
from .logging_utils import debug
from .similarity import compute_capture_time_gap, prepare_akaze_features


def render_thumbnail(noauto_linear: Optional[np.ndarray], img: np.ndarray, max_width: int) -> np.ndarray:
    """Downscaled RGB uint8 frame.

    A RAW renders from ``noauto_linear``, without the meter scale, because the browser applies
    ``exposure_correction`` live and would otherwise apply that scale twice. The frame is shrunk
    before the sRGB curve: box-filtering linear values avoids edge and highlight artifacts, and
    the curve then runs on about 1 MP instead of the whole frame.
    """
    source = img if noauto_linear is None else noauto_linear
    src_h, src_w = source.shape[:2]
    width = min(max_width, int(src_w))
    height = max(1, int(width * src_h / src_w))
    small = cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)
    return small if noauto_linear is None else linear_to_srgb_u8(small)


@dataclass
class FramePrep:
    """What the decode workers need to know to prepare the frames of one folder run."""

    folder: str
    files: List[str]
    thumbnail_max_width: int
    jpeg_params: List[int]
    scene_time_threshold: float
    scene_break_gap_seconds: float
    detector_input: Callable[[np.ndarray], Optional[tuple]]
    _position: Dict[str, int] = field(init=False)

    def __post_init__(self) -> None:
        self._position = {name: i for i, name in enumerate(self.files)}

    def run(self, decoded: dict) -> None:
        """Add the prepared values to ``decoded``. Never raises."""
        if decoded.get("error") is not None or decoded.get("img") is None:
            return
        for step in (self._detector_input, self._thumbnail, self._akaze):
            try:
                step(decoded)
            except Exception as e:  # worker boundary: the main loop redoes the step and reports a real problem
                debug(f"[frame-prep] {step.__name__} failed for {decoded.get('file_name')}: {type(e).__name__}: {e}")

    def _detector_input(self, decoded: dict) -> None:
        decoded["detector_input"] = self.detector_input(decoded["img"])

    def _thumbnail(self, decoded: dict) -> None:
        small = render_thumbnail(decoded.get("noauto_linear"), decoded["img"], self.thumbnail_max_width)
        ok, jpeg = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR), self.jpeg_params)
        if ok:
            decoded["thumbnail"] = small
            decoded["thumbnail_jpeg"] = jpeg

    def _akaze(self, decoded: dict) -> None:
        i = self._position[decoded["file_name"]]
        if self._compares(i - 1, i) or self._compares(i, i + 1):
            decoded["akaze_features"] = prepare_akaze_features(decoded["img"])

    def _compares(self, i: int, j: int) -> bool:
        """Whether scene grouping will look at the pixels of files ``i`` and ``j``, or go by their times alone."""
        if i < 0 or j >= len(self.files):
            return False
        gap = compute_capture_time_gap(*(os.path.join(self.folder, self.files[k]) for k in (i, j)))
        if gap is None:
            return True
        return gap > self.scene_time_threshold and not 0 < self.scene_break_gap_seconds < gap
