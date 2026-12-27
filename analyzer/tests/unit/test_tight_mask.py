"""Masks enlarged only around the subject must match a full-frame cv2 resize."""

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.mask_extent import mask_extent  # noqa: E402
from kestrel_analyzer.ml.tight_mask import TightMask, enlarge  # noqa: E402

pytestmark = pytest.mark.unit


def _blob(rng, h, w, cx, cy, r):
    yy, xx = np.mgrid[0:h, 0:w]
    noise = cv2.GaussianBlur(rng.standard_normal((h, w)).astype(np.float32), (0, 0), 6) * 8
    return (1 - ((xx - cx) ** 2 + (yy - cy) ** 2) / r ** 2).astype(np.float32) * 5 + noise * (
        np.hypot(xx - cx, yy - cy) < 1.5 * r) - 0.5


@pytest.mark.parametrize("out_hw", [(4000, 6000), (6000, 4000), (700, 1050), (5504, 8256)])
@pytest.mark.parametrize("where", ["middle", "corner", "edge", "whole"])
def test_enlarge_matches_cv2(out_hw, where):
    scale = 1024 / max(out_hw)
    h, w = round(out_hw[0] * scale), round(out_hw[1] * scale)
    cx, cy, r = {"middle": (w / 2, h / 2, 60), "corner": (3, 2, 50), "edge": (w - 2, h / 3, 40),
                 "whole": (w / 2, h / 2, 2000)}[where]
    frame = _blob(np.random.default_rng(5), h, w, cx, cy, r)
    want = cv2.resize(frame, out_hw[::-1], interpolation=cv2.INTER_LINEAR) > 0
    got = enlarge(frame, out_hw)
    # Rounding may differ on a pixel whose value is almost exactly zero, depending on the cv2 build.
    assert np.count_nonzero(np.asarray(got) != want) <= max(2, want.sum() // 100_000)
    assert got.shape == want.shape and mask_extent(got)[0] == pytest.approx(want.sum(), abs=60)


def test_an_empty_mask():
    got = enlarge(np.full((100, 150), -1.0, np.float32), (1000, 1500))
    assert mask_extent(got) == (0, 0, 0, 0, 0) and not np.asarray(got).any()
    assert not got.crop(10, 20, 10, 30).any()


def test_crop_and_extent_match_the_full_mask():
    full = np.zeros((90, 120), bool)
    full[20:50, 30:70] = np.random.default_rng(1).random((30, 40)) > 0.4
    tight = TightMask(full[10:60, 20:80].copy(), 10, 20, full.shape)
    assert np.array_equal(np.asarray(tight), full) and tight.extent == mask_extent(full)
    for y0, y1, x0, x1 in [(0, 90, 0, 120), (25, 40, 35, 60), (0, 22, 0, 33), (60, 90, 0, 10), (45, 80, 65, 119)]:
        assert np.array_equal(tight.crop(y0, y1, x0, x1), full[y0:y1, x0:x1])
