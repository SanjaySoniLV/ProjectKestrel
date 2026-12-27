"""Detection runs a photo ahead of scoring: order, errors, early stop, and the shared GPU fallback."""

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.ml.provider_coordinator import FailureAction, ResilienceConfig  # noqa: E402
from kestrel_analyzer.ml.speciesnet_sam_hq import DetectorSAMHQWrapper  # noqa: E402
from kestrel_analyzer.photo_overlap import LookAhead  # noqa: E402

pytestmark = pytest.mark.unit


def _frames(n, closed=None, seen=None):
    try:
        for i in range(n):
            if seen is not None:
                seen.append(i)
            yield {"n": i, "img": np.zeros((2, 2, 3)), "error": None}
    finally:
        if closed is not None:
            closed.append(True)


def _detect(decoded):
    k = decoded["n"] % 3
    return [None] * k, [None] * k, ["animal"] * k, [0.9] * k


def _cut(decoded, prediction, i):
    time.sleep(0.001 * (3 - i))
    return decoded["n"], i


def _threads():
    return [t for t in threading.enumerate() if t.name.startswith(("kestrel-detect", "kestrel-crop"))]


def test_photos_and_crops_keep_their_order():
    out = [(d["n"], [c.result() for c in d["subjects"].crops]) for d in LookAhead(_detect, _cut).iterate(_frames(9))]
    assert out == [(n, [(n, i) for i in range(n % 3)]) for n in range(9)]
    assert not _threads()


def test_an_error_belongs_to_its_own_photo():
    def detect(decoded):
        if decoded["n"] == 1:
            raise ValueError("bad frame")
        return _detect(decoded)

    def cut(decoded, prediction, i):
        if decoded["n"] == 2 and i == 1:
            raise KeyError("bad crop")
        return _cut(decoded, prediction, i)

    got = list(LookAhead(detect, cut).iterate(_frames(4)))
    assert [d["n"] for d in got] == [0, 1, 2, 3]
    with pytest.raises(ValueError, match="bad frame"):
        got[1]["subjects"].result()
    assert got[2]["subjects"].crops[0].result() == (2, 0)
    with pytest.raises(KeyError):
        got[2]["subjects"].crops[1].result()
    assert got[3]["subjects"].error is None


def test_an_unreadable_photo_is_passed_on_without_detection():
    frame = {"n": 1, "img": None, "error": OSError("unreadable")}
    [out] = LookAhead(lambda d: pytest.fail("detected"), _cut).iterate(f for f in [frame])
    assert out is frame and "subjects" not in out


def test_a_decoder_failure_reaches_the_main_loop():
    def frames():
        yield from _frames(1)
        raise RuntimeError("decoder died")

    it = LookAhead(_detect, _cut).iterate(frames())
    assert next(it)["n"] == 0
    with pytest.raises(RuntimeError, match="decoder died"):
        next(it)
    assert not _threads()


def test_stopping_early_ends_the_threads_and_the_decoder():
    closed, seen = [], []
    it = LookAhead(_detect, _cut).iterate(_frames(100, closed, seen))
    next(it)
    it.close()
    assert closed == [True] and not _threads()
    assert len(seen) <= 4  # the one handed over, one waiting, one in progress, and a margin


def test_without_overlap_a_photo_is_only_detected_when_it_is_asked_for():
    allowed, detected = [True], []

    def detect(decoded):
        detected.append(decoded["n"])
        return _detect(decoded)

    it = LookAhead(detect, _cut, lambda: allowed[0]).iterate(_frames(8))
    first = next(it)
    allowed[0] = False
    seen = [first["n"]]
    for decoded in it:
        seen.append(decoded["n"])
        assert [c.result() for c in decoded["subjects"].crops] == [(decoded["n"], i) for i in range(decoded["n"] % 3)]
        if decoded["n"] >= 4:  # photos already under way when overlap went off are done by now
            time.sleep(0.02)
            assert max(detected) == decoded["n"]
    assert seen == detected == list(range(8))


class _Coord:
    """Dead sessions until ``recreate_all``; counts how often a failure was handled."""

    def __init__(self):
        self.cfg, self.rebuilds, self.handled, self.dead = ResilienceConfig(), 0, 0, True

    def on_run_failure(self, exc):
        self.handled += 1
        return FailureAction.RECREATE_AND_RETRY if self.handled == 1 else FailureAction.PROPAGATE

    def recreate_all(self):
        self.dead = False
        self.rebuilds += 1


def test_two_threads_hitting_one_dead_gpu_both_retry():
    coord = _Coord()
    wrapper = SimpleNamespace(_coord=coord, recreate_sessions=lambda target_use_gpu: coord.recreate_all())
    both_running = threading.Barrier(2)
    results = []

    def call(name):
        first = [True]

        def model():
            if first.pop() if first else False:
                both_running.wait(timeout=5)
                raise RuntimeError("887A0005 The GPU device instance has been suspended.")
            assert not coord.dead
            return name

        results.append(DetectorSAMHQWrapper.run_with_resilience(wrapper, model))

    threads = [threading.Thread(target=call, args=(n,)) for n in ("detect", "score")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["detect", "score"]
    assert coord.handled == 1 and coord.rebuilds == 1


def test_an_error_after_a_rebuild_by_this_thread_is_not_retried_forever():
    coord = _Coord()
    wrapper = SimpleNamespace(_coord=coord, recreate_sessions=lambda target_use_gpu: coord.recreate_all())

    def model():
        raise RuntimeError("887A0005 The GPU device instance has been suspended.")

    with pytest.raises(RuntimeError):
        DetectorSAMHQWrapper.run_with_resilience(wrapper, model)
    assert coord.rebuilds == 1


def test_a_pointer_stall_arrives_after_every_earlier_photo():
    """Cloud Compute stops at the first photo that has not been downloaded. Everything before it must
    have been scored by then, and closing must not wait for the photos after it."""
    closed = []

    def frames():
        try:
            yield from _frames(3)
            for i in range(3, 50):
                yield {"n": i, "img": None, "error": None, "pointer_stall": True}
        finally:
            closed.append(True)

    order = []
    photos = LookAhead(_detect, _cut).iterate(frames())
    for d in photos:
        if d.get("pointer_stall"):
            break
        order.append((d["n"], len(d["subjects"].result()[2])))
    photos.close()
    assert (d["n"], order) == (3, [(0, 0), (1, 1), (2, 2)])
    assert "subjects" not in d and closed and not _threads()
