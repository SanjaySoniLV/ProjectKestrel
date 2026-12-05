"""Integration tests for quality v5 (``models/quality_v5/model.onnx``): real inference.

Fixtures go through the pipeline's own ``get_square_crop`` so the input size cannot drift
from what analysis feeds the model.
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.ml import quality_v5  # noqa: E402
from kestrel_analyzer.ml.provider_coordinator import ProviderCoordinator, ResilienceConfig  # noqa: E402
from kestrel_analyzer.ml.speciesnet_sam_hq import DetectorSAMHQWrapper  # noqa: E402

pytestmark = pytest.mark.integration


def _real_weights() -> bool:
    p = Path(quality_v5.MODEL_PATH)
    return p.is_file() and p.stat().st_size > 1_000_000  # not an LFS pointer stub


@pytest.fixture(scope="module")
def clf():
    if not _real_weights():
        pytest.skip("quality v5 weights missing (run git lfs pull)")
    coord = ProviderCoordinator(user_gpu_enabled=False, cfg=ResilienceConfig())
    return quality_v5.QualityV5Classifier(coord=coord)


def _crop(img, mask=None):
    if mask is None:
        mask = np.zeros(img.shape[:2], dtype=np.uint8)
        h, w = mask.shape
        mask[h // 4: 3 * h // 4, w // 4: 3 * w // 4] = 1
    wrapper = DetectorSAMHQWrapper.__new__(DetectorSAMHQWrapper)
    return wrapper.get_square_crop(mask, img, resize=True)


def _textured(size=900, seed=7):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)


def test_score_is_in_unit_range_and_repeatable(clf):
    crop, mask = _crop(_textured())
    a, b = clf.classify(crop, mask), clf.classify(crop, mask)
    assert 0.0 <= a <= 1.0
    assert a == pytest.approx(b, abs=1e-6)


def test_blurring_the_crop_lowers_the_score(clf):
    crop, mask = _crop(_textured())
    blurred = cv2.GaussianBlur(crop, (0, 0), 6)
    assert clf.classify(blurred, mask) < clf.classify(crop, mask)


def test_malformed_input_is_unrated(clf):
    assert clf.classify(None, None) == -1.0
