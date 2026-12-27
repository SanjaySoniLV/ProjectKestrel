"""Prototype: find and cut out the next photo's birds while the current photo is being scored.

The main loop alternates between model calls and CPU work, so the GPU idles during the CPU part.
Here one thread runs detection and masks a photo ahead, a small pool prepares the bird crops and
the arrays the models take, and the main loop is left with the per-bird model calls.
"""

from __future__ import annotations

import os
import queue
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Iterator, List

_FLAGS = {f.strip() for f in os.environ.get("KESTREL_PROTO", "overlap").split(",")}
OVERLAP = "overlap" in _FLAGS
BATCH = "batch" in _FLAGS
CROP_WORKERS = min(4, max(2, (os.cpu_count() or 4) // 2))


class Subjects:
    """One photo's detections, and its crops as they become ready."""

    def __init__(self) -> None:
        self.error: BaseException | None = None
        self.prediction: tuple = ([], [], [], [])
        self.crops: List[Future] = []

    def result(self) -> tuple:
        if self.error is not None:
            raise self.error
        return self.prediction


class LookAhead:
    def __init__(self, detect: Callable[[dict], tuple], cut: Callable[[dict, tuple, int], dict]):
        self._detect, self._cut = detect, cut
        self._ready: queue.Queue = queue.Queue(maxsize=1)
        self._stop = threading.Event()

    def _run(self, frames, pool) -> None:
        try:
            for decoded in frames:
                if decoded.get("error") is None and decoded.get("img") is not None:
                    subjects = Subjects()
                    try:
                        subjects.prediction = self._detect(decoded)
                        n = len(subjects.prediction[2])
                        subjects.crops = [pool.submit(self._cut, decoded, subjects.prediction, i) for i in range(n)]
                    except Exception as exc:  # raised again by the main loop, inside its per-photo handler
                        subjects.error = exc
                    decoded["subjects"] = subjects
                if not self._put(decoded):
                    break
        except BaseException as exc:
            self._put(exc)
        finally:
            frames.close()
            self._put(None)

    def _put(self, item) -> bool:
        while not self._stop.is_set():
            try:
                self._ready.put(item, timeout=0.2)
                return True
            except queue.Full:
                continue
        return False

    def iterate(self, frames: Iterator[dict]) -> Iterator[dict]:
        with ThreadPoolExecutor(CROP_WORKERS, thread_name_prefix="kestrel-crop") as pool:
            thread = threading.Thread(target=self._run, args=(frames, pool), name="kestrel-detect", daemon=True)
            thread.start()
            try:
                while (item := self._ready.get()) is not None:
                    if isinstance(item, BaseException):
                        raise item
                    yield item
            finally:
                self._stop.set()
                thread.join()
