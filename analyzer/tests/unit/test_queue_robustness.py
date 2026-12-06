"""Regression tests for two queue robustness issues.

1. enqueue() decided whether to start the worker thread with an
   ``if not self.is_running:`` check performed OUTSIDE the lock, so two
   concurrent enqueue() calls (e.g. a double-clicked "Start") could both
   observe "not running" and start two worker threads on the same _items list.

2. The pipeline object is a manager-lifetime singleton reused across runs.
   _run() only refreshed ``detector_name`` on the cached pipeline, never
   ``use_gpu``, so toggling GPU/CPU between runs was silently ignored.

3. After the start-under-lock fix, a worker that had already seen an empty
   queue could still look alive, so enqueue() skipped starting a successor
   and left the new items unprocessed. Idle-exit now releases
   ``_worker_claimed`` under the same lock enqueue() uses.
"""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import queue_manager

pytestmark = pytest.mark.unit


def _alive_queue_workers():
    return [
        t for t in threading.enumerate()
        if t.name == "kestrel-queue" and t.is_alive()
    ]


def test_concurrent_enqueue_starts_a_single_worker(tmp_path):
    mgr = queue_manager.QueueManager()
    release = threading.Event()
    started = threading.Event()

    class _BlockingPipeline:
        detector_name = None
        use_gpu = False

        def process_folder(self, path, **kwargs):
            started.set()
            release.wait(5)   # hold the worker inside process_folder

    mgr._pipeline = _BlockingPipeline()

    folders = []
    for i in range(8):
        f = tmp_path / f"f{i}"
        f.mkdir()
        folders.append(str(f))

    # Fire many enqueue() calls at once.
    threads = [threading.Thread(target=lambda p=p: mgr.enqueue([p], use_gpu=False))
               for p in folders]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    try:
        assert started.wait(5)
        # Poll briefly so a duplicate worker that starts a tick late still
        # shows up, instead of sampling once at a lucky instant.
        max_n = 0
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            max_n = max(max_n, len(_alive_queue_workers()))
            time.sleep(0.02)
    finally:
        release.set()
        assert mgr.join_worker(timeout=10) is True

    assert max_n == 1, f"expected exactly one worker thread, got {max_n}"


def test_enqueue_during_idle_exit_starts_successor(tmp_path):
    """Worker has released its claim but is still alive; enqueue must start a successor."""
    mgr = queue_manager.QueueManager()
    processed: list[str] = []

    class _StubPipeline:
        detector_name = None
        use_gpu = False

        def process_folder(self, path, **kwargs):
            processed.append(path)

    mgr._pipeline = _StubPipeline()

    idle = threading.Event()
    gate = threading.Event()
    real_take = mgr._take_next_pending

    def gated_take():
        item = real_take()
        if item is None:
            idle.set()
            gate.wait(5)
        return item

    mgr._take_next_pending = gated_take

    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    mgr.enqueue([str(first)], use_gpu=False)
    assert idle.wait(5), "worker never reached idle-exit"
    assert mgr._worker_claimed is False
    assert mgr._thread is not None and mgr._thread.is_alive()

    res = mgr.enqueue([str(second)], use_gpu=False)
    assert res["success"] is True
    gate.set()
    assert mgr.join_worker(timeout=15) is True

    assert str(first) in processed
    assert str(second) in processed, "successor worker never processed the post-idle enqueue"


def test_use_gpu_change_between_runs_reaches_cached_pipeline(tmp_path):
    mgr = queue_manager.QueueManager()

    class _StubPipeline:
        detector_name = None
        use_gpu = True   # first run constructed with GPU

        def process_folder(self, path, **kwargs):
            return  # empty folder: return immediately

    stub = _StubPipeline()
    mgr._pipeline = stub

    f1 = tmp_path / "run1"; f1.mkdir()
    mgr.enqueue([str(f1)], use_gpu=True)
    assert mgr.join_worker(timeout=15) is True
    assert stub.use_gpu is True

    # Second run with GPU turned OFF must propagate onto the reused pipeline.
    f2 = tmp_path / "run2"; f2.mkdir()
    mgr.enqueue([str(f2)], use_gpu=False)
    assert mgr.join_worker(timeout=15) is True
    assert stub.use_gpu is False, "use_gpu toggle was not propagated to the cached pipeline"


def test_shared_pipeline_applies_use_gpu_when_pipeline_exists():
    mgr = queue_manager.QueueManager()

    class _Stub:
        use_gpu = True

    stub = _Stub()
    mgr._pipeline = stub
    assert mgr.shared_pipeline(False) is stub
    assert stub.use_gpu is False
    assert mgr.shared_pipeline(True) is stub
    assert stub.use_gpu is True


def test_analysis_run_waits_while_another_job_holds_the_pipeline(tmp_path):
    # A folder upgrade borrows the queue's pipeline. An analysis run must not
    # start (and reload models under it) until the upgrade is done with it.
    mgr = queue_manager.QueueManager()
    ran = threading.Event()

    class _Pipeline:
        detector_name = None
        use_gpu = False

        def process_folder(self, path, **kwargs):
            ran.set()

    mgr._pipeline = _Pipeline()
    folder = tmp_path / "f"
    folder.mkdir()
    with mgr.pipeline_turn() as ours:
        assert ours
        mgr.enqueue([str(folder)])
        assert not ran.wait(0.8)
        item = mgr.get_status()["items"][0]
        assert item["status"] == "pending"
    assert ran.wait(5)
    assert mgr.join_worker(5)


def test_pipeline_turn_gives_up_when_cancelled_while_waiting():
    mgr = queue_manager.QueueManager()
    cancel = threading.Event()
    waited = []
    result = {}

    def other():
        with mgr.pipeline_turn(cancel, on_wait=lambda: waited.append(1)) as ours:
            result["ours"] = ours

    with mgr.pipeline_turn() as ours:
        assert ours
        t = threading.Thread(target=other)
        t.start()
        time.sleep(0.2)
        cancel.set()
        t.join(5)
    assert result == {"ours": False} and waited == [1]
    with mgr.pipeline_turn() as ours:  # the turn was not left held
        assert ours


def test_pipeline_turn_refuses_when_cancel_is_already_set():
    mgr = queue_manager.QueueManager()
    cancel = threading.Event()
    cancel.set()
    with mgr.pipeline_turn(cancel) as ours:
        assert ours is False
    assert mgr._pipeline_use.acquire(blocking=False)
    mgr._pipeline_use.release()


def test_pipeline_turn_refuses_when_cancelled_as_the_turn_frees(monkeypatch):
    # The waiter is inside acquire() when the cancel lands and the lock frees.
    monkeypatch.setattr(queue_manager, "_PIPELINE_WAIT_POLL_S", 5.0)
    mgr = queue_manager.QueueManager()
    cancel = threading.Event()
    result = {}

    def other():
        with mgr.pipeline_turn(cancel) as ours:
            result["ours"] = ours

    mgr._pipeline_use.acquire()
    t = threading.Thread(target=other)
    t.start()
    time.sleep(0.3)
    cancel.set()
    mgr._pipeline_use.release()
    t.join(5)
    assert result == {"ours": False}
    assert mgr._pipeline_use.acquire(blocking=False)
    mgr._pipeline_use.release()
