"""Unit tests for bundled_raw.py: when the bundled RAW library is trusted over rawpy."""

import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import rawpy

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import bundled_raw, raw_develop

pytestmark = pytest.mark.unit


def _scene(height=480, width=720, seed=3) -> np.ndarray:
    """A linear uint16 picture with varied brightness and colour."""
    coarse = np.random.default_rng(seed).uniform(0.05, 0.8, (8, 12, 3)).astype(np.float32)
    return (cv2.resize(coarse, (width, height), interpolation=cv2.INTER_CUBIC).clip(0.02, 0.9) * 65535).astype(np.uint16)


def _camera_jpeg(linear: np.ndarray) -> np.ndarray:
    return ((linear / 65535.0) ** (1 / 2.2) * 255).astype(np.uint8)


class _Raw:
    """Either decoder's raw object. ``linear`` is the picture it develops to."""

    def __init__(self, linear, flip=0, kind=(b"Maker", b"Body", b"decoder()", 480, 720), **changes):
        self.linear = linear
        self.kind = kind
        self.closed = False
        self.is_dng = False
        self.num_colors = 3
        self.color_desc = b"RGBG"
        self.raw_pattern = np.array([[0, 1], [3, 2]], dtype=np.uint8)
        self.sizes = SimpleNamespace(height=480, width=720, flip=flip)
        self.camera_whitebalance = [2.0, 1.0, 1.5, 1.0]
        self.color_matrix = np.zeros((3, 4))
        self.rgb_xyz_matrix = np.eye(4, 3)
        self.black_level_per_channel = [512] * 4
        self.white_level = 16383
        self.raw_image_visible = linear[..., 1]
        for name, value in changes.items():
            setattr(self, name, value)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def _ours(linear, **changes):
    raw = _Raw(linear, **changes)
    raw.color_matrix = raw.color_matrix[:3, :3]
    raw.rgb_xyz_matrix = raw.rgb_xyz_matrix[:3]
    return raw


@pytest.fixture
def decoders(monkeypatch):
    """Set ``ours`` and ``theirs`` to a raw object or an exception; counts rawpy opens."""
    state = SimpleNamespace(ours=None, theirs=None, preview=None, rawpy_opens=0)

    def give(value):
        if isinstance(value, Exception):
            raise value
        return value

    def rawpy_open(_path):
        state.rawpy_opens += 1
        return give(state.theirs)

    monkeypatch.setattr(bundled_raw, "available", lambda: True)
    monkeypatch.setattr(bundled_raw, "BundledRaw", lambda _path: give(state.ours))
    monkeypatch.setattr(bundled_raw.rawpy, "imread", rawpy_open)
    monkeypatch.setattr(raw_develop, "develop_linear", lambda raw, _path, **_options: raw.linear)
    monkeypatch.setattr(bundled_raw, "_verdicts", {})
    monkeypatch.setattr(bundled_raw, "_kind_locks", {})
    state.open = lambda path="photo.nef": bundled_raw.open_raw(path, lambda _p: state.preview)
    return state


def test_kind_is_trusted_after_one_file_that_matches_rawpy(decoders):
    scene = _scene()
    decoders.ours, decoders.theirs = _ours(scene), _Raw(scene)
    assert decoders.open() is decoders.ours
    assert decoders.open() is decoders.ours
    assert decoders.rawpy_opens == 1


def test_each_kind_is_checked_separately(decoders):
    scene = _scene()
    decoders.ours, decoders.theirs = _ours(scene), _Raw(scene)
    decoders.open()
    decoders.ours = _ours(scene, kind=(b"Maker", b"Body", b"other()", 480, 720))
    decoders.open()
    assert decoders.rawpy_opens == 2


def test_camera_rawpy_cannot_open_is_trusted_when_the_preview_agrees(decoders):
    scene = _scene()
    decoders.ours, decoders.theirs = _ours(scene), rawpy.LibRawFileUnsupportedError(b"new")
    decoders.preview = _camera_jpeg(scene)
    assert decoders.open() is decoders.ours


def test_preview_overrules_rawpy_with_wrong_colours(decoders):
    scene = _scene()
    pink = (scene * np.array([1.0, 0.45, 0.9])).astype(np.uint16)
    decoders.ours, decoders.theirs = _ours(scene), _Raw(pink, black_level_per_channel=[0] * 4)
    decoders.preview = _camera_jpeg(scene)
    assert decoders.open() is decoders.ours


def test_layout_that_rawpy_misreads_is_settled_by_the_preview(decoders):
    scene = _scene()
    decoders.ours = _ours(scene, raw_pattern=np.ones((6, 6), dtype=np.uint8))
    decoders.theirs = _Raw(scene, raw_pattern=np.full((6, 6), 18, dtype=np.uint8))
    decoders.preview = _camera_jpeg(scene)
    assert decoders.open() is decoders.ours


@pytest.mark.parametrize("wrong", [_scene(seed=9), (_scene() * np.array([1.0, 0.45, 0.9])).astype(np.uint16)])
def test_wrong_decode_is_rejected_for_the_kind(decoders, wrong):
    decoders.ours, decoders.theirs = _ours(wrong), _Raw(_scene())
    decoders.preview = _camera_jpeg(_scene())
    assert decoders.open() is decoders.theirs
    assert decoders.ours.closed
    assert list(bundled_raw._verdicts.values()) == [False]


@pytest.mark.parametrize("preview", [None, np.full((480, 720, 3), 90, np.uint8)], ids=["missing", "flat"])
def test_undecided_file_uses_rawpy_and_leaves_the_kind_open(decoders, preview):
    scene = _scene()
    decoders.ours, decoders.theirs = _ours(scene), _Raw(scene, white_level=15000)
    decoders.preview = preview
    assert decoders.open() is decoders.theirs
    decoders.preview = _camera_jpeg(scene)
    assert decoders.open() is decoders.ours


def test_file_the_library_cannot_read_goes_to_rawpy(decoders):
    decoders.ours, decoders.theirs = ValueError("damaged"), _Raw(_scene())
    assert decoders.open() is decoders.theirs
    decoders.theirs = rawpy.LibRawIOError(b"Input/output error")
    with pytest.raises(rawpy.LibRawIOError):
        decoders.open()


def test_other_formats_never_reach_the_library(decoders):
    decoders.ours, decoders.theirs = AssertionError("opened"), _Raw(_scene())
    assert decoders.open("photo.pef") is decoders.theirs


def test_missing_library_uses_rawpy(decoders, monkeypatch):
    monkeypatch.setattr(bundled_raw, "available", lambda: False)
    decoders.ours, decoders.theirs = AssertionError("opened"), _Raw(_scene())
    assert decoders.open() is decoders.theirs


@pytest.mark.parametrize("flip", [3, 5, 6])
def test_preview_stored_without_its_rotation_still_matches(decoders, flip):
    sensor = _scene()
    turned = np.ascontiguousarray(np.rot90(sensor, raw_develop.ROTATIONS[flip]))
    decoders.ours, decoders.theirs = _ours(turned, flip=flip), rawpy.LibRawFileUnsupportedError(b"new")
    decoders.preview = _camera_jpeg(sensor)
    assert decoders.open() is decoders.ours


def test_preview_cropped_by_the_camera_still_matches():
    scene = _scene()
    wide = _camera_jpeg(scene)[38:-38]  # 16:9 out of 3:2
    structure, colour = bundled_raw.compare_to_preview(scene, wide)
    assert structure > 0.95
    assert colour < 0.03


def test_a_library_from_an_older_build_is_not_used():
    old = SimpleNamespace(kestrel_raw_info_version=lambda: bundled_raw._INFO_VERSION - 1)
    with pytest.raises(OSError, match="build_native"):
        bundled_raw._declare(old)


def test_check_reports_a_build_without_the_libraries(monkeypatch):
    monkeypatch.setattr(bundled_raw, "available", lambda: False)
    assert "missing" in bundled_raw.check("photo.cr3")


@pytest.mark.skipif(not bundled_raw.available(), reason="native libraries not built")
def test_check_reports_a_file_it_cannot_open(tmp_path):
    broken = tmp_path / "broken.cr3"
    broken.write_bytes(b"not a photo")
    assert "broken.cr3" in bundled_raw.check(str(broken))
