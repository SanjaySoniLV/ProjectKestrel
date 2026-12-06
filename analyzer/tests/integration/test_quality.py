"""Integration tests for the quality model (``models/quality/model.onnx``): real inference.

Fixtures go through the pipeline's own ``get_square_crop`` so the input size cannot drift
from what analysis feeds the model.
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.ml import quality  # noqa: E402
from kestrel_analyzer.ml.provider_coordinator import ProviderCoordinator, ResilienceConfig  # noqa: E402
from kestrel_analyzer.ml.speciesnet_sam_hq import DetectorSAMHQWrapper  # noqa: E402

pytestmark = pytest.mark.integration


def _real_weights() -> bool:
    p = Path(quality.MODEL_PATH)
    return p.is_file() and p.stat().st_size > 1_000_000  # not an LFS pointer stub


@pytest.fixture(scope="module")
def clf():
    if not _real_weights():
        pytest.skip("quality model weights missing (run git lfs pull)")
    coord = ProviderCoordinator(user_gpu_enabled=False, cfg=ResilienceConfig())
    return quality.QualityClassifier(coord=coord)


def _crop(img, mask=None):
    if mask is None:
        mask = np.zeros(img.shape[:2], dtype=np.uint8)
        h, w = mask.shape
        mask[h // 4: 3 * h // 4, w // 4: 3 * w // 4] = 1
    wrapper = DetectorSAMHQWrapper.__new__(DetectorSAMHQWrapper)
    return wrapper.get_square_crop(mask, img, resize=True)


BIRD_CROP = (Path(__file__).parent.parent / "fixtures" / "test_sets" / "set_c_preanalyzed"
             / ".kestrel" / "crop" / "IMG_2013_crop_0.jpg")


def _bird():
    # A real in-focus bird: the model scores random noise near 0 whether or not it is blurred.
    img = cv2.imread(str(BIRD_CROP))
    assert img is not None, f"fixture missing: {BIRD_CROP}"
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def test_score_is_in_unit_range_and_repeatable(clf):
    crop, mask = _crop(_bird())
    a, b = clf.classify(crop, mask), clf.classify(crop, mask)
    assert 0.0 <= a <= 1.0
    assert a == pytest.approx(b, abs=1e-6)


def test_blurring_the_crop_lowers_the_score(clf):
    crop, mask = _crop(_bird())
    blurred = cv2.GaussianBlur(crop, (0, 0), 6)
    assert clf.classify(blurred, mask) < clf.classify(crop, mask) - 0.2


def test_malformed_input_is_unrated(clf):
    assert clf.classify(None, None) == -1.0
