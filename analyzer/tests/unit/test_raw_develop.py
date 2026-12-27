"""Unit tests for kestrel_analyzer/raw_develop.py on made-up sensor data."""

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import raw_develop

pytestmark = pytest.mark.unit

RGGB = np.array([[0, 1], [3, 2]], dtype=np.uint8)
needs_library = pytest.mark.skipif(
    not (Path(raw_develop.__file__).parent / "native" / raw_develop.LIBRARY_NAME).is_file(),
    reason="native library not built (python tools/build_native.py)",
)


def fake_raw(samples, *, pattern=RGGB, flip=0, white_balance=(2.0, 1.0, 1.5, 1.0)):
    height, width = samples.shape
    return SimpleNamespace(
        raw_image_visible=samples,
        raw_pattern=pattern,
        num_colors=3,
        color_desc=b"RGBG",
        sizes=SimpleNamespace(height=height, width=width, pixel_aspect=1.0, flip=flip),
        camera_whitebalance=list(white_balance),
        color_matrix=np.eye(3, 4),
        rgb_xyz_matrix=np.zeros((4, 3)),
        black_level_per_channel=[512, 512, 512, 512],
        white_level=16383,
    )


@pytest.fixture
def samples():
    """Smooth shading, hard edges and noise, on a sensor wider and taller than one tile."""
    rng = np.random.default_rng(3)
    y, x = np.mgrid[0:611, 0:903]
    scene = 3000 + 2500 * np.sin(x / 37) * np.cos(y / 23) + 6000 * ((x // 50 + y // 70) % 2)
    return np.clip(scene + rng.normal(0, 150, scene.shape), 0, 16383).astype(np.uint16)


@needs_library
def test_library_loads():
    assert raw_develop.available()


@needs_library
def test_neutral_grey_develops_to_neutral_grey():
    white_balance = np.array([2.0, 1.0, 1.5, 1.0])
    grey = 512 + (6000 / white_balance)[RGGB]
    flat = np.tile(grey, (150, 200)).astype(np.uint16)
    out = raw_develop.develop_linear(fake_raw(flat), "a.cr3")
    assert out.shape == (300, 400, 3)
    assert out.dtype == np.uint16
    # 6000 of a 16383 - 512 range. The camera is already sRGB here, so channels stay equal.
    np.testing.assert_allclose(out, 6000 / (16383 - 512) * 65535, atol=2)


@needs_library
def test_every_instruction_set_gives_the_same_image(samples, monkeypatch):
    fast = raw_develop.develop_linear(fake_raw(samples), "a.arw")
    monkeypatch.setattr(raw_develop, "_ALLOW_AVX2", 0)
    np.testing.assert_array_equal(raw_develop.develop_linear(fake_raw(samples), "a.arw"), fast)


@needs_library
def test_thread_count_does_not_change_the_image(samples, monkeypatch):
    many = raw_develop.develop_linear(fake_raw(samples), "a.nef")
    monkeypatch.setattr(raw_develop, "_threads", lambda: 1)
    np.testing.assert_array_equal(raw_develop.develop_linear(fake_raw(samples), "a.nef"), many)


@needs_library
@pytest.mark.parametrize("flip,turns", [(3, 2), (5, 1), (6, 3)])
def test_rotation_follows_the_flip_flag(samples, flip, turns):
    upright = raw_develop.develop_linear(fake_raw(samples), "a.cr2")
    turned = raw_develop.develop_linear(fake_raw(samples, flip=flip), "a.cr2")
    np.testing.assert_array_equal(turned, np.rot90(upright, turns))


@needs_library
@pytest.mark.parametrize("path", ["a.orf", "a.rw2", "a.jpg", None])
def test_other_formats_are_left_to_libraw(samples, path):
    assert raw_develop.develop_linear(fake_raw(samples), path) is None


@needs_library
@pytest.mark.parametrize(
    "changes",
    [
        {"pattern": None},
        {"pattern": np.ones((6, 6), dtype=np.uint8)},
        {"pattern": np.array([[0, 2], [1, 3]], dtype=np.uint8)},
        {"flip": 1},
        {"white_balance": (0.0, 0.0, 0.0, 0.0)},
    ],
    ids=["no-mosaic", "x-trans", "not-bayer", "mirrored", "no-white-balance"],
)
def test_unusual_sensors_are_left_to_libraw(samples, changes):
    assert raw_develop.develop_linear(fake_raw(samples, **changes), "a.cr3") is None


def test_everything_reports_none_without_the_library(samples, monkeypatch):
    monkeypatch.setattr(raw_develop, "_load", lambda: None)
    image = np.zeros((4, 4, 3), dtype=np.uint16)
    assert not raw_develop.available()
    assert raw_develop.develop_linear(fake_raw(samples), "a.cr3") is None
    assert raw_develop.luminance_at_ranks(image, [0]) is None
    assert raw_develop.apply_lut(image, np.zeros(65536, dtype=np.uint8)) is None
