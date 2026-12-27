"""Frame work done ahead in the decode workers must equal what the main loop computes itself."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import frame_prep, similarity  # noqa: E402
from kestrel_analyzer.frame_prep import FramePrep, render_thumbnail  # noqa: E402

pytestmark = pytest.mark.unit

JPEG = [int(cv2.IMWRITE_JPEG_QUALITY), 75]


def _scene(seed, shift=0):
    rng = np.random.default_rng(seed)
    img = np.zeros((600, 900, 3), np.uint8)
    for _ in range(120):
        x, y, r = rng.integers(0, 900), rng.integers(0, 600), rng.integers(4, 40)
        cv2.circle(img, (int(x) + shift, int(y)), int(r), tuple(int(c) for c in rng.integers(0, 255, 3)), -1)
    return img


def _prep(times, monkeypatch, detector_input=lambda img: ("tensor", img.shape), **kw):
    base = datetime(2026, 1, 1)
    by_name = {f"{i}.jpg": None if t is None else base + timedelta(seconds=t) for i, t in enumerate(times)}

    def gap(a, b):
        ta, tb = by_name[Path(a).name], by_name[Path(b).name]
        return None if ta is None or tb is None else abs((ta - tb).total_seconds())

    monkeypatch.setattr(frame_prep, "compute_capture_time_gap", gap)
    settings = {"scene_time_threshold": 1.0, "scene_break_gap_seconds": 0.0, **kw}
    return FramePrep(folder="/photos", files=list(by_name), thumbnail_max_width=300, jpeg_params=JPEG,
                     detector_input=detector_input, **settings)


def _decoded(i, img=None):
    return {"file_name": f"{i}.jpg", "img": _scene(i) if img is None else img, "noauto_linear": None, "error": None}


def test_prepared_values_match_the_main_loop(monkeypatch):
    prep = _prep([0, 30], monkeypatch)
    d = _decoded(0)
    prep.run(d)
    assert d["detector_input"] == ("tensor", d["img"].shape)
    small = render_thumbnail(None, d["img"], 300)
    assert np.array_equal(d["thumbnail"], small)
    ok, jpeg = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR), JPEG)
    assert ok and np.array_equal(d["thumbnail_jpeg"], jpeg)


@pytest.mark.parametrize("shift,same_scene", [(12, True), (None, False)])
def test_similarity_is_the_same_with_features_computed_ahead(shift, same_scene):
    a = _scene(1)
    if shift is None:
        noise = np.random.default_rng(3).integers(0, 255, (600, 900, 3), np.uint8)
        b = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 3), None, 0, 255, cv2.NORM_MINMAX)
    else:
        b = _scene(1, shift)
    direct = similarity.compute_image_similarity_akaze(a, b)
    ahead = similarity.compute_image_similarity_akaze(
        a, b, features1=similarity.prepare_akaze_features(a), features2=similarity.prepare_akaze_features(b))
    assert direct == ahead
    assert direct["similar"] is same_scene


@pytest.mark.parametrize("times,kw,expected", [
    ([0, 0.2, 0.4, 0.6], {}, []),                                      # one burst: times decide
    ([0, 0.2, 30, 30.2], {}, [1, 2]),                                  # both sides of the pause
    ([0, 0.2, 30, 30.2], {"scene_break_gap_seconds": 10}, []),         # a long pause is a break by itself
    ([None, 1, 2], {}, [0, 1]),                                        # no capture time: compare pixels
])
def test_akaze_runs_only_for_frames_that_will_be_compared(times, kw, expected, monkeypatch):
    prep = _prep(times, monkeypatch, **kw)
    ran = []
    for i in range(len(times)):
        d = _decoded(i, np.zeros((60, 90, 3), np.uint8))
        prep.run(d)
        if "akaze_features" in d:
            ran.append(i)
    assert ran == expected


def test_a_failing_step_leaves_its_key_out_and_the_rest_run(monkeypatch):
    def broken(_img):
        raise RuntimeError("detector went away")

    prep = _prep([0, 30], monkeypatch, detector_input=broken)
    d = _decoded(0)
    prep.run(d)
    assert "detector_input" not in d
    assert "thumbnail" in d and "akaze_features" in d


def test_a_frame_that_failed_to_decode_is_left_alone(monkeypatch):
    d = {"file_name": "0.jpg", "img": None, "error": OSError("bad file")}
    _prep([0], monkeypatch).run(d)
    assert set(d) == {"file_name", "img", "error"}
