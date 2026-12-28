"""Unit tests for kestrel_analyzer/raw_develop.py on made-up sensor data."""

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import native_library, raw_develop

pytestmark = pytest.mark.unit

RGGB = np.array([[0, 1], [3, 2]], dtype=np.uint8)
needs_library = pytest.mark.skipif(
    not native_library.path("raw_develop").is_file(),
    reason="native library not built (python tools/build_native.py)",
)


_X_TRANS = ["GGRGGB", "GGBGGR", "BRGRBG", "GGBGGR", "GGRGGB", "RBGBRG"]
XTRANS = np.array([["RGB".index(c) for c in row] for row in _X_TRANS], dtype=np.uint8)


def fake_raw(samples, *, pattern=RGGB, flip=0, white_balance=(2.0, 1.0, 1.5, 1.0)):
    height, width = samples.shape
    return SimpleNamespace(
        raw_image_visible=samples,
        raw_pattern=pattern,
        num_colors=3,
        color_desc=b"RGBG",
        sizes=SimpleNamespace(height=height, width=width, pixel_aspect=1.0, flip=flip),
        camera_whitebalance=list(white_balance),
        color_matrix=np.zeros((3, 4)),
        # A camera whose colours are already sRGB.
        rgb_xyz_matrix=np.vstack([np.linalg.inv(raw_develop._XYZ_RGB), np.zeros(3)]),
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
    monkeypatch.setattr(raw_develop, "thread_count", lambda: 1)
    np.testing.assert_array_equal(raw_develop.develop_linear(fake_raw(samples), "a.nef"), many)


@needs_library
@pytest.mark.parametrize("flip,turns", [(3, 2), (5, 1), (6, 3)])
def test_rotation_follows_the_flip_flag(samples, flip, turns):
    upright = raw_develop.develop_linear(fake_raw(samples), "a.cr2")
    turned = raw_develop.develop_linear(fake_raw(samples, flip=flip), "a.cr2")
    np.testing.assert_array_equal(turned, np.rot90(upright, turns))


@needs_library
def test_only_a_dng_uses_the_matrix_stored_in_the_file(samples):
    plain = raw_develop.develop_linear(fake_raw(samples), "a.orf")
    raw = fake_raw(samples)
    raw.color_matrix = np.array([[1.6, -0.5, -0.1, 0], [-0.2, 1.5, -0.3, 0], [0, -0.6, 1.6, 0]])
    np.testing.assert_array_equal(raw_develop.develop_linear(raw, "a.orf", is_dng=False), plain)
    dng = raw_develop.develop_linear(raw, "a.dng")
    assert not np.array_equal(dng, plain)
    # The name says CR2, the content is a DNG, and a rawpy object cannot tell.
    assert raw_develop.develop_linear(raw, "a.cr2") is None
    raw.is_dng = True
    np.testing.assert_array_equal(raw_develop.develop_linear(raw, "a.cr2"), dng)


@needs_library
def test_dead_panasonic_pixels_take_the_mean_of_their_neighbours(samples):
    samples = np.maximum(samples, 1)
    dead, repaired = samples.copy(), samples.copy()
    dead[100, 200] = dead[100, 202] = dead[0, 0] = 0
    around = [(r, c) for r in (98, 100, 102) for c in (198, 200, 202)]
    near = [int(dead[at]) for at in around if dead[at]]
    repaired[100, 200] = sum(near) // len(near)
    near = [int(repaired[r, c + 2]) for r, c in around if (r, c + 2) != (100, 202)]
    repaired[100, 202] = sum(near) // len(near)
    repaired[0, 0] = sum(int(samples[at]) for at in ((0, 2), (2, 0), (2, 2))) // 3
    given = dead.copy()
    np.testing.assert_array_equal(
        raw_develop.develop_linear(fake_raw(given), "a.rw2"), raw_develop.develop_linear(fake_raw(repaired), "a.rw2")
    )
    np.testing.assert_array_equal(given, dead)
    # Other makers can record a real 0.
    assert not np.array_equal(
        raw_develop.develop_linear(fake_raw(dead), "a.nef"), raw_develop.develop_linear(fake_raw(repaired), "a.nef")
    )


@needs_library
def test_frame_with_very_many_zeros_is_left_to_libraw(samples):
    assert raw_develop.develop_linear(fake_raw(np.zeros_like(samples)), "a.rw2") is None


@needs_library
@pytest.mark.parametrize("path", ["a.pef", "a.jpg", None])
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


def fake_xtrans(samples, *, pattern=XTRANS, offsets=0, **changes):
    raw = fake_raw(samples, pattern=pattern, **changes)
    raw.black_level_offsets = np.full(pattern.shape, offsets)
    return raw


@needs_library
def test_xtrans_grey_develops_to_neutral_grey():
    white_balance = np.array([2.0, 1.0, 1.5])
    grey = np.tile(512 + (6000 / white_balance)[XTRANS], (100, 120)).astype(np.uint16)
    out = raw_develop.develop_linear(fake_xtrans(grey), "a.raf")
    assert out.shape == (600, 720, 3)
    # A corner pixel may lack a colour among its neighbours, and LibRaw then leaves it at 0.
    np.testing.assert_allclose(out[1:-1, 1:-1], 6000 / (16383 - 512) * 65535, atol=2)
    # The same picture with part of the black level given by position.
    shifted = fake_xtrans(grey, offsets=np.arange(36).reshape(6, 6))
    shifted.raw_image_visible = grey + np.tile(np.arange(36, dtype=np.uint16).reshape(6, 6), (100, 120))
    np.testing.assert_array_equal(raw_develop.develop_linear(shifted, "a.raf"), out)


@needs_library
def test_xtrans_result_does_not_depend_on_threads_or_instruction_set(samples, monkeypatch):
    usual = raw_develop.develop_linear(fake_xtrans(samples), "a.raf")
    monkeypatch.setattr(raw_develop, "thread_count", lambda: 1)
    np.testing.assert_array_equal(raw_develop.develop_linear(fake_xtrans(samples), "a.raf"), usual)
    monkeypatch.setattr(raw_develop, "_ALLOW_AVX2", 0)
    np.testing.assert_array_equal(raw_develop.develop_linear(fake_xtrans(samples), "a.raf"), usual)


@needs_library
def test_unusual_xtrans_files_are_left_to_libraw(samples):
    # rawpy does not report black levels that vary by position.
    assert raw_develop.develop_linear(fake_raw(samples, pattern=XTRANS), "a.raf") is None
    assert raw_develop.develop_linear(fake_xtrans(samples, pattern=XTRANS[::-1] * 0), "a.raf") is None
    swapped = XTRANS.copy()
    swapped[0, :3] = [2, 1, 1]
    assert raw_develop.develop_linear(fake_xtrans(samples, pattern=swapped), "a.raf") is None
    assert raw_develop.develop_linear(fake_xtrans(samples[:300]), "a.raf") is None
    # Passes every other check, but its greens do not repeat every 3 pixels.
    uneven = np.array([[1, 1, 0, 1, 1, 2], [0, 1, 2, 1, 1, 0], [2, 0, 1, 0, 2, 1],
                       [1, 1, 2, 1, 1, 0], [1, 1, 0, 1, 1, 2], [1, 2, 1, 2, 0, 1]], dtype=np.uint8)
    assert raw_develop.develop_linear(fake_xtrans(samples, pattern=uneven), "a.raf") is None


def test_everything_reports_none_without_the_library(samples, monkeypatch):
    monkeypatch.setattr(raw_develop, "_load", lambda: None)
    image = np.zeros((4, 4, 3), dtype=np.uint16)
    assert not raw_develop.available()
    assert raw_develop.develop_linear(fake_raw(samples), "a.cr3") is None
    assert raw_develop.luminance_at_ranks(image, [0]) is None
    assert raw_develop.apply_lut(image, np.zeros(65536, dtype=np.uint8)) is None
