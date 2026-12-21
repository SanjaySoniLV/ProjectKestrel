"""Exercise bounded Apple Silicon scheduling without loading any models."""
import concurrent.futures
import threading
from types import SimpleNamespace

import pytest

from kestrel_analyzer import pipeline

pytestmark = pytest.mark.unit


def test_apple_switch(monkeypatch):
    monkeypatch.setattr(pipeline, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(pipeline.platform, "machine", lambda: "arm64")
    monkeypatch.delenv("KESTREL_APPLE_PIPELINE", raising=False)
    assert pipeline._apple_pipeline_enabled()
    monkeypatch.setenv("KESTREL_APPLE_PIPELINE", "0")
    assert not pipeline._apple_pipeline_enabled()
    monkeypatch.setenv("KESTREL_APPLE_PIPELINE", "1")
    monkeypatch.setattr(pipeline.platform, "machine", lambda: "x86_64")
    assert not pipeline._apple_pipeline_enabled()


def test_out_of_order_crops_bound_pending_work():
    second = threading.Event()
    seen = []

    def crop(i):
        if i == 0:
            assert second.wait(2)
        if i == 1:
            second.set()
        return i

    def indices():
        for i in range(15):
            seen.append(i)
            yield i

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = pipeline._ordered_crops(pool, crop, indices())
        assert next(results) == 0
        assert seen == [0, 1, 2]
        assert list(results) == list(range(1, 15))


def test_pressure_shrinks_then_restores_decode_window(monkeypatch, tmp_path):
    pipe = pipeline.AnalysisPipeline(use_gpu=True)
    monkeypatch.setattr(pipeline, "_apple_pipeline_enabled", lambda: True)
    samples = iter([True, True, False, False, True, True, True, False])
    monkeypatch.setattr(pipeline, "_memory_pressure", lambda: next(samples, False))
    reached = [threading.Event() for _ in range(12)]

    def decode(path, name):
        reached[int(name)].set()
        return {"file_name": name}

    monkeypatch.setattr(pipe, "_decode_image", decode)
    names = list(map(str, range(len(reached))))
    frames = pipe._iter_decoded(names, str(tmp_path), max_workers=3)
    try:
        assert next(frames)["file_name"] == "0"
        assert reached[1].wait(2) and not reached[2].is_set()
        assert next(frames)["file_name"] == "1"
        assert reached[2].wait(2) and not reached[3].is_set()
        assert next(frames)["file_name"] == "2"
        assert reached[5].wait(2)
        assert [f["file_name"] for f in frames] == names[3:]
    finally:
        frames.close()


@pytest.fixture
def wrapper(monkeypatch):
    from kestrel_analyzer.ml import speciesnet_sam_hq as sam

    monkeypatch.setattr(sam, "apple_phase5_enabled", lambda: True)
    monkeypatch.setattr(sam, "apple_memory_pressure", lambda: False)
    model = sam.DetectorSAMHQWrapper.__new__(sam.DetectorSAMHQWrapper)
    model._coord = SimpleNamespace(effective_use_gpu=True, should_try_promote=lambda: False,
                                   cfg=SimpleNamespace(max_attempts_per_image=1), on_run_success=lambda: None)
    model._ensure_detector = model._ensure_sam = lambda: None
    model.predictor = SimpleNamespace(_dec_session=SimpleNamespace(parallel_prompts=True))
    model._prepare_frame = lambda *args: ([], None)
    return model


def test_prepared_empty_frame_is_consumed_once(wrapper):
    seen = []
    def prepare(img, path, threshold):
        seen.append(path)
        return [], None
    wrapper._prepare_frame = prepare
    frame = dict(error=None, image_path="b", img=object())
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        wrapper.get_prediction(None, "a", submit_next=lambda fn, t: pool.submit(fn, frame, t))
        assert wrapper.get_prediction(frame["img"], "b") == ([], [], [], [])
    assert seen == ["a", "b"]
    assert wrapper._pending is None


@pytest.mark.parametrize("reason", ["error", "pressure", "rollback", "fallback"])
def test_lookahead_skips_unusable_frames(monkeypatch, wrapper, reason):
    from kestrel_analyzer.ml import speciesnet_sam_hq as sam

    monkeypatch.setattr(sam, "apple_phase5_enabled", lambda: reason != "rollback")
    monkeypatch.setattr(sam, "apple_memory_pressure", lambda: reason == "pressure")
    wrapper._coord.effective_use_gpu = reason != "fallback"
    calls = []
    def submit(fn, threshold):
        calls.append(1)
        assert fn({"error": ValueError("bad RAW")}, threshold) is None
    wrapper.get_prediction(None, "a", submit_next=submit)
    assert len(calls) == int(reason == "error")


def test_pending_failure_belongs_to_following_frame(wrapper):
    def submit(fn, threshold):
        future = concurrent.futures.Future()
        future.set_exception(RuntimeError("next detector failed"))
        return future
    assert wrapper.get_prediction(None, "a", submit_next=submit) == ([], [], [], [])
    with pytest.raises(RuntimeError, match="next detector failed"):
        wrapper.get_prediction(None, "b")
    assert wrapper.get_prediction(None, "c") == ([], [], [], [])


def test_stale_frame_and_cancel_do_not_leak(wrapper):
    future = concurrent.futures.Future()
    future.set_result(("stale", 0.75, (["wrong"], None)))
    wrapper._pending = future
    assert wrapper.get_prediction(None, "new") == ([], [], [], [])
    pending = concurrent.futures.Future()
    wrapper._pending = pending
    wrapper.discard_prepared()
    assert pending.cancelled() and wrapper._pending is None


def test_recovery_waits_for_running_encoder(wrapper):
    running = concurrent.futures.Future()
    running.set_running_or_notify_cancel()
    wrapper._pending = running
    wrapper._coord.recreate_all = lambda: running.done() or pytest.fail("recreated before drain")
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        recovered = pool.submit(wrapper.recreate_sessions, False)
        running.set_result(None)
        recovered.result(timeout=3)
    assert wrapper._pending is None
