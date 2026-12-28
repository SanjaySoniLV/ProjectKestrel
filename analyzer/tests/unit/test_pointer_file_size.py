"""A photo that arrives after the folder was listed is recorded with its real size.

The size is half of a row's identity. A row saved with the 0-byte pointer's size looks like a
different photo to the desktop app, which would then analyse it again.
"""
import os
import sys
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.pipeline import AnalysisPipeline  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def photo():
    ok, data = cv2.imencode(".jpg", np.full((48, 64, 3), 128, np.uint8))
    assert ok
    return data.tobytes()


def _pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(AnalysisPipeline, "_POINTER_WAIT_SEC", 0.02)
    monkeypatch.setattr(AnalysisPipeline, "_POINTER_MAX_WAIT_SEC", 5.0)
    p = AnalysisPipeline.__new__(AnalysisPipeline)
    p._log_path = str(tmp_path / "log.jsonl")
    return p


def _fill_later(path, data):
    def fill():
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    timer = threading.Timer(0.2, fill)
    timer.start()
    return timer


def test_size_is_measured_after_the_photo_arrives(tmp_path, monkeypatch, photo):
    path = tmp_path / "IMG_001.JPG"
    path.write_bytes(b"")
    timer = _fill_later(path, photo)
    result = _pipeline(tmp_path, monkeypatch)._decode_image(str(path), path.name)
    timer.join()
    assert result["error"] is None
    assert result["file_size"] == len(photo)


def test_photo_that_never_arrives_has_no_size(tmp_path, monkeypatch):
    path = tmp_path / "IMG_001.JPG"
    path.write_bytes(b"")
    p = _pipeline(tmp_path, monkeypatch)
    monkeypatch.setattr(AnalysisPipeline, "_POINTER_MAX_WAIT_SEC", 0.05)
    result = p._decode_image(str(path), path.name)
    assert result["pointer_stall"] is True
    assert "file_size" not in result
