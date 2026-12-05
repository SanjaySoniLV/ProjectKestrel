"""RGB + mask ConvNeXt quality scorers (the v4 architecture; quality v5 uses it) (``[1, 4, S, S]`` NCHW input).

The legacy CNN takes a Sobel magnitude image; these take the ImageNet-normalized RGB crop plus
the SAM-HQ mask as a fourth channel (``mask - 0.5``), at 1024 or 512 px. Their output is an
unbounded logit (negative means blurry), so the percentile curve is applied to every finite
value; the legacy classifier's ``quality < 0`` shortcut would leave blurry birds unnormalized.
"""

from __future__ import annotations

import csv

import cv2
import numpy as np

from ..logging_utils import debug
from .resilient_session import ResilientOnnxSession

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# One session kind for every RGB + mask model: routed to the enhanced-GPU vendor EP when that mode
# is active (see enhanced_gpu.HAND_VALIDATED_KINDS), else DirectML / CoreML / CPU.
SESSION_KIND = "quality_v4"


def preprocess(cropped_rgb: np.ndarray, cropped_mask: np.ndarray, size: int) -> np.ndarray:
    """``[1, 4, size, size]`` float32, matching the training preprocessing."""
    rgb = np.asarray(cropped_rgb)
    m = np.asarray(cropped_mask).astype(np.float32)
    if m.ndim == 3:
        m = m[..., 0]
    if m.size and m.max() > 1.0:
        m = m / 255.0
    m = np.clip(m, 0.0, 1.0)
    if rgb.shape[0] != size or rgb.shape[1] != size:
        rgb = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_AREA)
    if m.shape[0] != size or m.shape[1] != size:
        m = cv2.resize(m, (size, size), interpolation=cv2.INTER_LINEAR)
    rgb_norm = (rgb.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
    hwc = np.concatenate([rgb_norm, (m - 0.5)[..., None]], axis=-1)
    return np.ascontiguousarray(hwc.transpose(2, 0, 1), dtype=np.float32)[None, ...]


def load_percentile_curve(path: str):
    """``(logits, fractions)`` sorted by logit, from a ``percentile,quality`` CSV."""
    rows = []
    with open(path, "r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                p, q = float(row.get("percentile", "")), float(row.get("quality", ""))
            except (TypeError, ValueError):
                continue
            if np.isfinite(p) and np.isfinite(q) and 0.0 <= p <= 100.0:
                rows.append((q, p / 100.0))
    if not rows:
        raise ValueError(f"quality normalization CSV has no valid rows: {path}")
    rows.sort()
    return (np.array([q for q, _ in rows], dtype=np.float64),
            np.array([p for _, p in rows], dtype=np.float64))


def logit_to_percentile(logit: float, curve) -> float:
    """0-1 percentile of ``logit`` on the training-set curve; -1.0 for a non-finite logit."""
    if not np.isfinite(logit):
        return -1.0
    qs, ps = curve
    return float(np.interp(float(logit), qs, ps))


class QualityV4Classifier:
    def __init__(self, model_path: str, normalization_data_path: str, size: int, *, coord):
        self.size = int(size)
        self.curve = load_percentile_curve(normalization_data_path)
        self.session = ResilientOnnxSession(SESSION_KIND, model_path, coord)
        self._input_name = self.session.get_inputs()[0].name
        debug(f"[QualityV4] {model_path}: providers {list(self.session.get_providers())}")

    def classify(self, cropped_image, cropped_mask) -> float:
        try:
            x = preprocess(cropped_image, cropped_mask, self.size)
        except (TypeError, ValueError, AttributeError, cv2.error):
            # Malformed crop/mask is a per-image data problem: "unrated", keep going.
            return -1.0
        # Not wrapped: a dead GPU session must reach the pipeline's per-image handler (see
        # QualityClassifier.classify).
        out = self.session.run(None, {self._input_name: x})
        return logit_to_percentile(float(np.ravel(out[0])[0]), self.curve)
