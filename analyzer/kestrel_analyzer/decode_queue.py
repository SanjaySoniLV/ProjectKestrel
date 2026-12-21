"""Bounded, ordered RAW decoding and lookahead handoff."""
import concurrent.futures
import os
import queue
import threading
import time

from .logging_utils import log_event


def iter_decoded(file_list, folder, max_workers, *, decode, adaptive, pressure, debug, log_path):
    """Yield decoded image dicts in file_list order.

    Up to *max_workers* files are decoded concurrently by background threads.
    A semaphore limits total submitted-but-not-yet-consumed results to
    ``max_workers + 1`` so peak memory stays bounded regardless of how
    slowly the consumer processes each image.

    Observability
    -------------
    Emits periodic ``[decode-queue]`` stderr lines (roughly every 10% of
    the run, plus the first few images) and a final structured
    ``decode_queue_summary`` log event so the operator can tell whether
    the queue is actually hiding decode latency behind pipeline work.

    Interpreting the numbers:
      * ``wait_ms=0`` consistently     → pipeline is the bottleneck, the
        queue is fully hiding decode cost (good).
      * ``wait_ms`` grows vs ``decode_ms``  → decoder is the bottleneck,
        raising ``parallel_prefetch`` may help (if disk/CPU headroom).
      * ``inflight`` never exceeds 1   → decodes are effectively serial;
        check ``parallel_prefetch`` setting or whether the file list
        fell into the degenerate inline path.
    """
    total = len(file_list)
    if max_workers <= 1 or total == 0:
        for raw_file in file_list:
            yield decode(os.path.join(folder, raw_file), raw_file)
        return

    metrics_lock = threading.Lock()
    submitted = 0        # decodes handed to the pool
    completed = 0        # decodes that have finished (set by workers)
    total_decode_ms = 0.0
    total_wait_ms = 0.0
    peak_inflight = 0

    max_buffered = max_workers + 1
    held = max_buffered - 2 if adaptive and pressure() else 0
    pressure_frames = 0
    semaphore = threading.Semaphore(max_buffered - held)
    futures_q: queue.Queue = queue.Queue()
    stop_event = threading.Event()

    # Fixed cadence (every 10 images) rather than a percentage of total so
    # long runs remain observable in real time. First 3 images always
    # print for warm-up visibility, and the last image always prints.
    log_every_n = 10

    def _decode_and_time(image_path: str, raw_file: str) -> dict:
        t0 = time.monotonic()
        decoded = decode(image_path, raw_file)
        decode_ms = (time.monotonic() - t0) * 1000.0
        decoded["_decode_ms"] = decode_ms
        with metrics_lock:
            nonlocal completed, total_decode_ms
            completed += 1
            total_decode_ms += decode_ms
        return decoded

    def _submit_all() -> None:
        nonlocal submitted, peak_inflight
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            for raw_file in file_list:
                if stop_event.is_set():
                    break
                semaphore.acquire()
                if stop_event.is_set():
                    # Consumer abandoned the generator (cancel / fatal error)
                    # while we waited for a free buffer slot; stop submitting
                    # so the pool can drain and shut down.
                    break
                future = executor.submit(
                    _decode_and_time,
                    os.path.join(folder, raw_file),
                    raw_file,
                )
                with metrics_lock:
                    submitted += 1
                    inflight = submitted - completed
                    if inflight > peak_inflight:
                        peak_inflight = inflight
                futures_q.put(future)
        futures_q.put(None)

    submit_thread = threading.Thread(target=_submit_all, daemon=True)
    submit_thread.start()

    idx = 0
    following = None
    debug(
        f"[decode-queue] starting: files={total} workers={max_workers} "
        f"buffer={max_buffered}"
    )

    try:
        while True:
            future = following if following is not None else futures_q.get()
            following = None
            if future is None:
                break
            t_wait = time.monotonic()
            decoded = future.result()
            wait_ms = (time.monotonic() - t_wait) * 1000.0
            with metrics_lock:
                total_wait_ms += wait_ms
                snap_submitted = submitted
                snap_completed = completed
            idx += 1

            # Print for the first 3 images (warm-up visibility), then every
            # ~10% of the run, and always on the last image.
            if idx <= 3 or idx % log_every_n == 0 or idx == total:
                decode_ms = decoded.get("_decode_ms")
                decode_ms_str = f"{decode_ms:.0f}" if decode_ms is not None else "?"
                inflight_now = max(0, snap_submitted - snap_completed)
                ahead = max(0, snap_submitted - idx)
                debug(
                    f"[decode-queue] idx={idx}/{total} "
                    f"inflight={inflight_now} ahead={ahead} "
                    f"decode_ms={decode_ms_str} wait_ms={wait_ms:.0f}"
                )

            # Hand off the next already queued future without changing the semaphore
            # budget or waiting for the producer. Only this loop consumes frames.
            if adaptive and idx < total:
                try:
                    following = futures_q.get_nowait()
                except queue.Empty:
                    following = None
                if following is not None:
                    decoded["_following"] = following
            yield decoded
            decoded.pop("_following", None)
            # Withhold at most one slot per consumed frame, leaving the current
            # frame and one ahead. Never block the consumer to shrink the queue.
            if adaptive and pressure():
                pressure_frames += 1
                if held < max_buffered - 2:
                    held += 1
                    continue
            elif held:
                semaphore.release(held)
                held = 0
            semaphore.release()
    finally:
        # If the consumer abandons this generator early -- an outer cancel or
        # a fatal error makes process_folder return, which raises
        # GeneratorExit at the yield above -- the loop stops releasing the
        # semaphore. Signal the producer to stop and free one slot so it
        # unblocks from semaphore.acquire(), lets its ThreadPoolExecutor
        # drain, and exits. Without this the decode-worker threads (and their
        # buffered full-res images) leak for the rest of the process.
        stop_event.set()
        semaphore.release()

    submit_thread.join()

    # Final summary — this is the number you actually want to watch
    # when deciding whether to raise parallel_prefetch.
    avg_decode = total_decode_ms / max(1, total)
    avg_wait = total_wait_ms / max(1, total)
    try:
        log_event(
            log_path,
            {
                "level": "info",
                "event": "decode_queue_summary",
                "max_workers": int(max_workers),
                "file_count": int(total),
                "peak_inflight": int(peak_inflight),
                "pressure_frames": pressure_frames,
                "sum_decode_ms": round(total_decode_ms, 1),
                "sum_wait_ms": round(total_wait_ms, 1),
                "avg_decode_ms": round(avg_decode, 1),
                "avg_wait_ms": round(avg_wait, 1),
            },
        )
    except Exception as exc:
        debug(f"[decode-queue] Could not log summary: {exc}")
    debug(
        f"[decode-queue] done: files={total} peak_inflight={peak_inflight} "
        f"avg_decode_ms={avg_decode:.0f} avg_wait_ms={avg_wait:.0f}"
    )
