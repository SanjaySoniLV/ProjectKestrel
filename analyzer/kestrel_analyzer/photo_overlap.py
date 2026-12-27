"""Find and cut out the next photo's subjects while the current photo is being scored.

Model calls and CPU work alternate within a photo, so on its own a photo leaves the GPU idle during
the CPU part. One thread runs detection and masks a photo ahead, and a small pool prepares the crops
and the arrays the models take. Model calls from the two threads still run one at a time (see
``ml/resilient_session.py``). Photos are handed on in order, and errors surface when the main loop
asks for the result, inside its per-photo handler.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Generator, Iterator, List

CROP_WORKERS = min(4, max(2, (os.cpu_count() or 4) // 2))


class Subjects:
    """One photo's detections, and its crops as they become ready."""

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.prediction: tuple = ([], [], [], [])
        self.crops: List[Future] = []
        self.seconds = 0.0

    def result(self) -> tuple:
        if self.error is not None:
            raise self.error
        return self.prediction


class LookAhead:
    """``detect(decoded)`` returns (masks, boxes, classes, scores); ``cut(decoded, prediction, i)`` one crop."""

    def __init__(self, detect: Callable[[dict], tuple], cut: Callable[[dict, tuple, int], dict],
                 overlap: Callable[[], bool] = lambda: True):
        self._detect, self._cut = detect, cut
        # Asked before each photo. When False, detection waits until the main loop asks for that photo.
        self._overlap = overlap
        # One photo waits here, so at most two are held beyond the one being scored.
        self._ready: queue.Queue = queue.Queue(maxsize=1)
        self._stop = threading.Event()

    def iterate(self, frames: Iterator[dict]) -> Generator[dict, None, None]:
        """Yield ``frames`` in order, each readable one with its ``Subjects`` under "subjects".

        Close the generator to stop early: that waits for the detection in progress."""
        pool = ThreadPoolExecutor(CROP_WORKERS, thread_name_prefix="kestrel-crop")
        thread = threading.Thread(target=self._run, args=(frames, pool), name="kestrel-detect", daemon=True)
        thread.start()
        try:
            while (item := self._ready.get()) is not None:
                if isinstance(item, BaseException):
                    raise item
                if "subjects" not in item and self._readable(item):
                    item["subjects"] = self._find(item, pool)
                yield item
        finally:
            self._stop.set()
            thread.join()
            pool.shutdown(wait=True, cancel_futures=True)

    def _run(self, frames: Iterator[dict], pool: ThreadPoolExecutor) -> None:
        try:
            for decoded in frames:
                if self._stop.is_set():
                    break
                if self._overlap() and self._readable(decoded):
                    decoded["subjects"] = self._find(decoded, pool)
                if not self._put(decoded):
                    break
        except BaseException as exc:  # thread boundary: raised again in the main loop
            self._put(exc)
        finally:
            frames.close()
            self._put(None)

    @staticmethod
    def _readable(decoded: dict) -> bool:
        return decoded.get("error") is None and decoded.get("img") is not None

    def _find(self, decoded: dict, pool: ThreadPoolExecutor) -> Subjects:
        subjects = Subjects()
        t0 = time.perf_counter()
        try:
            subjects.prediction = self._detect(decoded)
            subjects.seconds = time.perf_counter() - t0
            subjects.crops = [pool.submit(self._cut, decoded, subjects.prediction, i)
                              for i in range(len(subjects.prediction[2]))]
        except Exception as exc:  # this photo's error, raised by Subjects.result()
            subjects.error = exc
        return subjects

    def _put(self, item) -> bool:
        while not self._stop.is_set():
            try:
                self._ready.put(item, timeout=0.2)
                return True
            except queue.Full:
                continue
        return False
