"""Prompt scaling and mask enlargement around the SAM-HQ decoder."""

import numpy as np
import pytest

from kestrel_analyzer.ml.sam_mask import box_prompt, enlarge_mask

pytestmark = pytest.mark.unit


def test_box_prompt_scales_photo_pixels_to_the_encoder_frame():
    got = box_prompt((0, 1000, 3000, 2000), (683, 1024), (2000, 3000))
    np.testing.assert_allclose(got, [[[0, 341.5], [1024, 683]]], rtol=1e-6)
    assert got.dtype == np.float32


def test_enlarged_mask_keeps_the_subject_in_place_and_drops_the_padding():
    low = np.full((256, 256), -8.0, np.float32)
    low[40:80, 100:140] = 8.0   # 160-320 down, 400-560 across in the 1024 frame
    low[180:, :] = 8.0          # below row 683: padding, not photo
    mask = enlarge_mask(low, (683, 1024), (1366, 2048))
    assert mask.shape == (1366, 2048) and mask.dtype == bool
    ys, xs = np.nonzero(mask)
    np.testing.assert_allclose([ys.min(), ys.max(), xs.min(), xs.max()], [320, 639, 800, 1119], atol=2)
