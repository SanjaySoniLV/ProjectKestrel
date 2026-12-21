"""Verify the R6 Mark III masked-pixel correction never applies to unverified data."""
from types import SimpleNamespace

import numpy as np
import pytest

from kestrel_analyzer.image_utils import r6_black_options

pytestmark = pytest.mark.unit


@pytest.fixture
def camera(tmp_path):
    path = tmp_path / "photo.CR3"
    path.write_bytes(b"Canon\x00Canon EOS R6 Mark III\x00")
    size = SimpleNamespace(raw_height=4760, raw_width=7144, top_margin=108, left_margin=172)
    raw = SimpleNamespace(sizes=size, white_level=16383, black_level_per_channel=[0, 38, 114, 76],
                          raw_image=np.broadcast_to(np.uint16(512), (4760, 7144)))
    return raw, path


@pytest.mark.parametrize("pedestal", [512, 2048])
def test_measures_pedestal(camera, pedestal):
    raw, path = camera
    raw.raw_image = np.broadcast_to(np.uint16(pedestal), (4760, 7144))
    assert r6_black_options(raw, path) == {"user_black": pedestal, "user_cblack": [0] * 4}


def test_skip_other_models_and_future_libraw(camera):
    raw, path = camera
    raw.black_level_per_channel = [512] * 4
    assert not r6_black_options(raw, path)
    raw.black_level_per_channel = [0, 38, 114, 76]
    path.write_bytes(b"Canon\x00Canon EOS R6 Mark II\x00")
    assert not r6_black_options(raw, path)


def test_skip_inconsistent_or_missing_borders(camera):
    raw, path = camera
    rows = np.full((4760, 1), 512, dtype=np.uint16)
    rows[:100] = 2048
    raw.raw_image = np.broadcast_to(rows, (4760, 7144))
    assert not r6_black_options(raw, path)
    raw.sizes.top_margin = 0
    assert not r6_black_options(raw, path)
    assert not r6_black_options(raw, None)
