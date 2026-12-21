"""The quality model, Kestrel's sharpness scorer: a ConvNeXt on the bird crop plus its SAM-HQ mask.

Input is ``[1, 4, 1024, 1024]`` NCHW: the ImageNet-normalized RGB crop plus the mask as a fourth
channel (``mask - 0.5``). The output is an unbounded logit (negative means blurry), mapped onto
Kestrel's 0-1 quality scale by the percentile curve in ``quality_normalization_data.csv``.
The raw 0-1 score is stored per crop as ``quality_v5``; ``quality`` is that score after the
head-visibility and occlusion influence (``quality_adjust.py``).
"""

from __future__ import annotations

import csv

import cv2
import numpy as np

from ..logging_utils import debug
from ..config import MODELS_DIR
from .resilient_session import ResilientOnnxSession

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
# (x / 255 - mean) / std folded into one multiply-add per pixel.
_RGB_SCALE = (1.0 / (255.0 * IMAGENET_STD)).astype(np.float32)
_RGB_OFFSET = (-IMAGENET_MEAN / IMAGENET_STD).astype(np.float32)

# Preserve the training formula's float32 rounding before FP16 inference.
_RGB_LUT = ((np.arange(256, dtype=np.float32)[:, None] / 255.0 - IMAGENET_MEAN) / IMAGENET_STD).T.copy()

MODEL_DIR = MODELS_DIR / "quality"
MODEL_PATH = MODEL_DIR / "model.onnx"
CURVE_PATH = MODEL_DIR / "quality_normalization_data.csv"
MODEL_ID = "kestrel-quality-v4-exp07e1"
COLUMN = "quality_v5"  # Stable .kestrel/ storage key shared with Cloud Compute and Perch.
INPUT_SIZE = 1024
# Routed to the enhanced-GPU vendor EP when that mode is active and this model passed its setup
# validation (enhanced_gpu.ROUTABLE_KINDS), else DirectML / CoreML / CPU.
SESSION_KIND = "quality_v5"


def preprocess(cropped_rgb: np.ndarray, cropped_mask: np.ndarray, size: int, *, apple_graph=False) -> np.ndarray:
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
    # Written channel by channel into one preallocated CHW array, scaling in place: at 1024 px
    # the float HWC temporaries, concatenate and transpose copy cost ~40 ms per crop, about as
    # much as the model itself on a GPU.
    out = np.empty((1, 4, size, size), dtype=np.float32)
    if apple_graph and rgb.dtype == np.uint8 and rgb.ndim == 3 and rgb.shape[2] == 3:
        for c, channel in enumerate(cv2.split(rgb)):
            cv2.LUT(channel, _RGB_LUT[c], dst=out[0, c])
    else:
        for c in range(3):
            plane = out[0, c]
            plane[...] = rgb[..., c]
            plane *= _RGB_SCALE[c]
            plane += _RGB_OFFSET[c]
    out[0, 3] = m
    out[0, 3] -= 0.5
    return out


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


class QualityClassifier:
    def __init__(self, *, coord, model_path=MODEL_PATH, curve_path=CURVE_PATH, size: int = INPUT_SIZE):
        self.size = int(size)
        self.curve = load_percentile_curve(str(curve_path))
        self.session = ResilientOnnxSession(SESSION_KIND, str(model_path), coord)
        self._input_name = self.session.get_inputs()[0].name
        debug(f"[Quality] {model_path}: providers {list(self.session.get_providers())}")

    def classify(self, cropped_image, cropped_mask) -> float:
        return self.classify_prepared(self.prepare(cropped_image, cropped_mask))

    def prepare(self, cropped_image, cropped_mask):
        try:
            return preprocess(cropped_image, cropped_mask, self.size,
                              apple_graph=getattr(self.session, "uses_apple_graph", False))
        except (TypeError, ValueError, AttributeError, IndexError, cv2.error):
            # Malformed crop/mask is a per-image data problem: "unrated", keep going.
            return None

    def classify_prepared(self, x) -> float:
        if x is None:
            return -1.0
        # Not wrapped: a dead GPU session must reach the caller's provider-resilience handling,
        # which rebuilds the sessions on the CPU and retries the image.
        out = self.session.run(None, {self._input_name: x})
        return logit_to_percentile(float(np.ravel(out[0])[0]), self.curve)
