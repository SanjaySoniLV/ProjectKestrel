"""A run over a folder that photos are still being copied into: pipeline, queue and queue panel."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import queue_manager  # noqa: E402
from kestrel_analyzer.folder_watch import FolderWatch, WatchState  # noqa: E402
from kestrel_analyzer import pipeline  # noqa: E402
from kestrel_analyzer.pipeline import AnalysisPipeline  # noqa: E402

pytestmark = pytest.mark.unit

COPY_STATUS_JS = str(Path(__file__).parents[2] / "js" / "copy-status.js")


class NoAnimals:
    def prepare_detector_input(self, _img):
        return None

    def get_prediction(self, *_a, **_k):
        return [], [], [], []


def _pipeline():
    pipe = AnalysisPipeline(use_gpu=False)
    pipe.load_models = lambda **_k: None
    pipe.sn_sam = NoAnimals()
    return pipe


def _view(seed, shift):
    """Views of one seed look alike; other seeds are other scenes."""
    rng = np.random.default_rng(seed)
    img = np.zeros((400, 600, 3), np.uint8)
    for _ in range(120):
        x, y, r = rng.integers(0, 600), rng.integers(0, 400), rng.integers(4, 30)
        cv2.circle(img, (int(x) + shift, int(y)), int(r), tuple(int(c) for c in rng.integers(0, 255, 3)), -1)
    return img


@pytest.fixture
def card(tmp_path):
    """Nine photos in three scenes, on the card."""
    path = tmp_path / "card"
    path.mkdir()
    for i in range(9):
        cv2.imwrite(str(path / f"IMG_{i}.JPG"), _view(i // 3, 3 * (i % 3)))
    return path


def _arrive(card, folder, name):
    """Put a photo in the folder in one step, so the test does not depend on seeing it half written."""
    shutil.copy(card / name, folder / "arriving.part")
    os.replace(folder / "arriving.part", folder / name)


def _database(folder):
    return pd.read_csv(folder / ".kestrel" / "kestrel_database.csv")


def _groups(folder):
    return [sorted(g) for _, g in _database(folder).groupby("scene_count")["filename"]]


def test_photos_arriving_out_of_order_give_the_results_of_a_normal_run(card, tmp_path):
    normal, copied = tmp_path / "normal", tmp_path / "copied"
    shutil.copytree(card, normal)
    copied.mkdir()
    _pipeline().process_folder(str(normal))

    order = [f"IMG_{i}.JPG" for i in (3, 4, 8, 0, 6, 1, 5, 2, 7)]
    _arrive(card, copied, order[0])

    def copy():
        for name in order[1:]:
            time.sleep(0.15)
            _arrive(card, copied, name)
        (copied / "clip.MP4").write_bytes(b"x")  # something later, so that no JPEG waits for its RAW

    copier = threading.Thread(target=copy)
    copier.start()
    # Ends on the ninth photo, not on a quiet spell: a build machine can stall longer than a short one.
    watch = FolderWatch(str(copied), on_state=lambda s: s.handed == len(order) and watch.finish(),
                        quiet_seconds=60, scan_seconds=0.05, settle_seconds=0.05)
    _pipeline().process_folder(str(copied), watch=watch)
    copier.join()

    assert _groups(normal) == [[f"IMG_{i}.JPG" for i in g] for g in ((0, 1, 2), (3, 4, 5), (6, 7, 8))]
    pd.testing.assert_frame_equal(_database(copied), _database(normal))
    for name in ("kestrel_scenedata.json",):
        a, b = (json.loads((f / ".kestrel" / name).read_text(encoding="utf-8"))["scenes"] for f in (copied, normal))
        assert {k: sorted(v["image_filenames"]) for k, v in a.items()} == {
            k: sorted(v["image_filenames"]) for k, v in b.items()}
    assert "scenes_unsettled" not in json.loads((copied / ".kestrel" / "kestrel_metadata.json").read_text())


def test_scenes_left_unsettled_are_settled_by_the_next_run_even_without_new_photos(card, tmp_path, monkeypatch):
    normal, folder = tmp_path / "normal", tmp_path / "f"
    shutil.copytree(card, normal)
    _pipeline().process_folder(str(normal))
    folder.mkdir()
    for part in ((0, 2, 4, 6, 8), (1, 3, 5, 7)):
        for i in part:
            _arrive(card, folder, f"IMG_{i}.JPG")
        with monkeypatch.context() as m:  # the run stops before it gets to settle
            m.setattr(pipeline, "settle_scenes", lambda *_a: (_ for _ in ()).throw(RuntimeError("stopped")))
            _pipeline().process_folder(str(folder))
    assert sorted(_groups(folder)) != _groups(normal)
    assert queue_manager._scenes_unsettled(str(folder))

    _pipeline().process_folder(str(folder))
    assert sorted(_groups(folder)) == _groups(normal)  # earlier scenes keep their numbers
    assert not queue_manager._scenes_unsettled(str(folder))


def test_a_raw_that_arrives_after_its_jpeg_was_analyzed_replaces_it(card, tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    for i in range(2):
        _arrive(card, folder, f"IMG_{i}.JPG")

    def on_image(entry):
        if entry["filename"] == "IMG_0.JPG":
            (folder / "IMG_0.CR3").write_bytes(b"not a real raw file" * 100)

    watch = FolderWatch(str(folder), on_state=lambda s: s.handed == 3 and watch.finish(),
                        quiet_seconds=60, scan_seconds=0.05, settle_seconds=0.05)
    _pipeline().process_folder(str(folder), watch=watch, callbacks={"on_image": on_image})
    rows = _database(folder)
    assert sorted(rows["filename"]) == ["IMG_0.CR3", "IMG_1.JPG"]


def test_cancelling_while_waiting_for_more_photos_finishes_the_folder(card, tmp_path):
    folder, cancel = tmp_path / "f", threading.Event()
    folder.mkdir()
    for i in (4, 0, 3):
        _arrive(card, folder, f"IMG_{i}.JPG")
    (folder / "clip.MP4").write_bytes(b"x")  # something later, so that no JPEG waits for its RAW
    watch = FolderWatch(str(folder), cancel, quiet_seconds=60, scan_seconds=0.05, settle_seconds=0.05)
    done = []

    def on_image(entry):
        done.append(entry["filename"])
        if len(done) == 3:
            cancel.set()

    started = time.monotonic()
    _pipeline().process_folder(str(folder), cancel_event=cancel, watch=watch,
                               callbacks={"on_image": on_image})
    assert time.monotonic() - started < 30
    assert _groups(folder) == [["IMG_0.JPG"], ["IMG_3.JPG", "IMG_4.JPG"]]
    assert (folder / ".kestrel" / "kestrel_scenedata.json").exists()


def test_an_error_while_watching_ends_the_run_instead_of_hanging(card, tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    for i in range(3):
        _arrive(card, folder, f"IMG_{i}.JPG")

    class Broken(FolderWatch):
        def names(self):
            yield "IMG_0.JPG"
            raise RuntimeError("the listing broke")

    result = []
    worker = threading.Thread(target=lambda: _pipeline().process_folder(
        str(folder), watch=Broken(str(folder)),
        callbacks={"on_error": lambda kind, exc: result.append((kind, str(exc)))}), daemon=True)
    worker.start()
    worker.join(30)
    assert not worker.is_alive()
    assert result == [("fatal", "the listing broke")]


# ---- queue ----

def test_waiting_for_the_card_is_not_counted_as_analysis_time(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(queue_manager._time_mod, "time", lambda: now[0])
    item = queue_manager._QueueItem("/photos", "photos")
    item.start_time, item.status = 100.0, "running"
    item.processed = 1
    now[0] = 110.0
    item.set_watch_state(WatchState(True, True, 2, 2, 25.0))
    assert not item.copy_waiting, "the second photo is still being analyzed"
    item.processed = 2
    item.set_watch_state(WatchState(True, True, 2, 2, 24.4))
    now[0] = 130.0
    shown = item.to_dict()
    assert (shown["copying"], shown["copy_waiting"], shown["copy_seconds_left"]) == (True, True, 25)
    assert shown["elapsed_seconds"] == 10.0
    item.set_watch_state(WatchState(True, False, 3, 3, None))
    now[0] = 135.0
    assert item.to_dict()["elapsed_seconds"] == 15.0
    item.end_watch()
    assert item.to_dict()["copying"] is False


def test_finish_now_reaches_the_running_folder(tmp_path):
    manager, waiting, finished = queue_manager.QueueManager(), threading.Event(), []

    class Pipeline:
        detector_name = None
        use_gpu = False

        def process_folder(self, _path, watch=None, **_kwargs):
            waiting.set()
            finished.append(watch._finish.wait(10))

    assert manager.finish_waiting()["success"] is False
    manager._pipeline = Pipeline()
    manager.enqueue([str(tmp_path)], use_gpu=False)
    assert waiting.wait(5)
    assert manager.finish_waiting() == {"success": True}
    assert manager.join_worker(timeout=10) is True
    assert finished == [True]
    assert manager.finish_waiting()["success"] is False


# ---- queue panel ----

_NODE = shutil.which("node")


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_queue_panel_counts_down_only_once_the_folder_has_gone_quiet():
    items = [
        {"processed": 4, "total": 9, "copying": False},
        {"processed": 4, "total": 9, "copying": True, "copy_waiting": False},
        {"processed": 9, "total": 9, "copying": True, "copy_waiting": True, "copy_seconds_left": 28},
        {"processed": 9, "total": 9, "copying": True, "copy_waiting": True, "copy_seconds_left": 12},
        {"processed": 9, "total": 9, "copying": True, "copy_waiting": True, "copy_seconds_left": 1},
        {"processed": 9, "total": 9, "copying": True, "copy_waiting": True, "copy_seconds_left": None},
    ]
    script = ("globalThis.window = {}; require(process.argv[1]);"
              "const S = window.KestrelCopyStatus;"
              "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(i => [S.count(i), S.waitingText(i)])))")
    out = subprocess.run([_NODE, "-e", script, COPY_STATUS_JS, json.dumps(items)],
                         capture_output=True, text=True, check=True, encoding="utf-8")
    assert json.loads(out.stdout) == [
        ["4 of 9", ""],
        ["4 of 9 so far", ""],
        ["9 of 9 so far", ""],
        ["9 of 9 so far", "Waiting for more photos. Finishing in 12 seconds."],
        ["9 of 9 so far", "Waiting for more photos. Finishing in 1 second."],
        ["9 of 9 so far", "Waiting for more photos"],
    ]
