"""Check the bundled RAW library against real camera files from https://raw.pixls.us.

    python tools/check_raw_samples.py [--list FILE] [--cache DIR] [--json OUT]

Run it after changing anything in analyzer/native/ or the LibRaw commit in
build_native.py. For every sample (all are public domain) it reports whether the library
is confirmed (same data as rawpy, or backed by the camera's own JPEG) and how long opening
the file takes with each. Exits with 1 if a sample does not meet its "expect" value:
"confirmed", or "rawpy" for files the library is meant to leave to rawpy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analyzer"))

import rawpy  # noqa: E402

from kestrel_analyzer import bundled_raw  # noqa: E402
from kestrel_analyzer.image_utils import decode_embedded_preview  # noqa: E402


def fetch(sample: dict, cache: Path) -> Path:
    path = cache / f"{sample['sha256'][:16]}{Path(sample['url']).suffix}"
    if not path.is_file():
        with urllib.request.urlopen(sample["url"], timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != sample["sha256"]:
            raise ValueError(f"checksum mismatch for {sample['url']}")
        path.write_bytes(data)
    return path


def _timed(action) -> tuple[object, int]:
    started = time.perf_counter()
    result = action()
    return result, round((time.perf_counter() - started) * 1000)


def _open_with_rawpy(path: Path) -> str:
    try:
        with rawpy.imread(str(path)) as raw:
            raw.raw_image_visible  # noqa: B018  (rawpy unpacks on first access)
        return "ok"
    except rawpy.LibRawError as exc:
        return type(exc).__name__


def check(path: Path) -> dict:
    theirs, rawpy_ms = _timed(lambda: _open_with_rawpy(path))
    row = {"rawpy": theirs, "rawpy_ms": rawpy_ms}
    try:
        ours, row["library_ms"] = _timed(lambda: bundled_raw.BundledRaw(str(path)))
    except ValueError as exc:
        return {**row, "result": "rawpy", "why": str(exc)}
    with ours:
        verdict = bundled_raw.judge(ours, str(path), decode_embedded_preview)
        return {**row, "result": "confirmed" if verdict else "rejected" if verdict is False else "undecided",
                "decoder": ours.kind[2].decode()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, default=ROOT / "tools" / "raw_samples.json")
    parser.add_argument("--cache", type=Path, default=ROOT / ".raw-samples")
    parser.add_argument("--json", type=Path, help="also write the results to this file")
    args = parser.parse_args()
    if not bundled_raw.available():
        print("The library is not built: python tools/build_native.py", file=sys.stderr)
        return 1
    args.cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for sample in json.loads(args.list.read_text(encoding="utf-8")):
        row = {**sample, **check(fetch(sample, args.cache))}
        rows.append(row)
        mark = "ok  " if row["result"] == sample["expect"] else "FAIL"
        times = f"{row['rawpy_ms']:5} -> {row.get('library_ms', '-'):>5} ms"
        print(f"{mark} {row['result']:9} {times}  {sample['camera']} | {sample['mode']} | "
              f"{row.get('decoder') or row.get('why')} | rawpy: {row['rawpy']}", flush=True)
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    failed = sum(row["result"] != row["expect"] for row in rows)
    print(f"{len(rows)} samples, {failed} not as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
