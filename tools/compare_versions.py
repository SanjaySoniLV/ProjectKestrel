"""Analyse the same photos with two checkouts of Kestrel and compare speed and results.

    python tools/compare_versions.py OLD_CHECKOUT NEW_CHECKOUT PHOTOS [--runs 2] [--no-gpu]

Runs each checkout's own cli.py on a fresh copy of the photos, alternating the order so
that a machine slowing down over time does not favour one side. One photo is analysed
first, untimed, so that neither side pays for reading its models off a cold disk.
Prints Markdown.
Not for Windows: CPU time and memory come from os.wait4.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# ru_maxrss is in bytes on macOS and in kilobytes on Linux.
RSS_TO_GB = 1e-9 if sys.platform == "darwin" else 1e-6


def analyse(checkout: Path, photos: list[Path], work: Path, gpu: bool) -> dict:
    folder = work / "photos"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for photo in photos:
        shutil.copy2(photo, folder)
    command = [sys.executable, str(checkout / "analyzer/cli.py"), str(folder), "--gpu" if gpu else "--no-gpu"]
    log = work / "run.log"
    start = time.perf_counter()
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(command, cwd=checkout, stdout=out, stderr=subprocess.STDOUT)
        _, status, usage = os.wait4(process.pid, 0)
    seconds = time.perf_counter() - start
    process.returncode = os.waitstatus_to_exitcode(status)
    text = log.read_text(encoding="utf-8", errors="replace")
    if process.returncode:
        raise SystemExit(f"{checkout.name} failed ({process.returncode}):\n{text[-4000:]}")
    with (folder / ".kestrel/kestrel_database.csv").open(encoding="utf-8-sig", newline="") as table:
        rows = {row["filename"]: row for row in csv.DictReader(table)}
    return {
        "seconds": seconds,
        "cpu": usage.ru_utime + usage.ru_stime,
        "memory": usage.ru_maxrss * RSS_TO_GB,
        "rows": rows,
        "log": text,
    }


def number(value: str) -> float:
    return float(value) if value else 0.0


def compare(old: dict, new: dict) -> list[str]:
    lines = []
    if set(old) != set(new):
        lines.append(f"- Different photos in the database: {sorted(set(old) ^ set(new))}")
    same_species = same_scene = same_stars = 0
    quality = exposure = 0.0
    names = sorted(set(old) & set(new))
    for name in names:
        a, b = old[name], new[name]
        crops_a, crops_b = (json.loads(row["crops_json"] or "[]") for row in (a, b))
        same_species += a["species"] == b["species"]
        same_scene += a["scene_count"] == b["scene_count"]
        same_stars += [c.get("rating") for c in crops_a] == [c.get("rating") for c in crops_b]
        quality = max(quality, abs(number(a["quality"]) - number(b["quality"])))
        exposure = max(exposure, abs(number(a["exposure_correction"]) - number(b["exposure_correction"])))
        labels_a, labels_b = ([c.get("species") for c in crops] for crops in (crops_a, crops_b))
        if labels_a != labels_b:
            lines.append(f"- {name}: crops {labels_a} became {labels_b}")
    total = len(names)
    return [
        f"- Same main species: {same_species} of {total}",
        f"- Same scene: {same_scene} of {total}",
        f"- Same stars on every crop: {same_stars} of {total}",
        f"- Largest quality change: {quality:.4f}; largest exposure change: {exposure:.4f} stops",
        *lines,
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("photos", type=Path)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--no-gpu", dest="gpu", action="store_false")
    parser.add_argument("--logs", type=Path, help="keep each run's output in this folder")
    args = parser.parse_args()

    checkouts = {"old": args.old.resolve(), "new": args.new.resolve()}
    photos = sorted(p for p in args.photos.iterdir() if p.is_file() and not p.name.startswith("."))
    results: dict[str, list[dict]] = {"old": [], "new": []}
    with tempfile.TemporaryDirectory() as tmp:
        for checkout in checkouts.values():
            analyse(checkout, photos[:1], Path(tmp), args.gpu)
        for i in range(args.runs):
            for side in ("old", "new") if i % 2 == 0 else ("new", "old"):
                run = analyse(checkouts[side], photos, Path(tmp), args.gpu)
                results[side].append(run)
                print(f"{side} run {i + 1}: {run['seconds']:.1f} s", file=sys.stderr, flush=True)
                if args.logs:
                    args.logs.mkdir(parents=True, exist_ok=True)
                    name = f"{side}-{'gpu' if args.gpu else 'cpu'}-{i + 1}.log"
                    (args.logs / name).write_text(run["log"], encoding="utf-8")

    print(f"\n### {'GPU' if args.gpu else 'CPU only'}, {len(results['old'][0]['rows'])} photos\n")
    print("| | Old | New |\n|---|---|---|")
    for key, label, unit in (("seconds", "Total time", "s"), ("cpu", "CPU time", "s"), ("memory", "Peak memory", "GB")):
        cells = []
        for side in ("old", "new"):
            values = [run[key] for run in results[side]]
            cells.append(f"{statistics.median(values):.1f} {unit} ({', '.join(f'{v:.1f}' for v in values)})")
        print(f"| {label} | {cells[0]} | {cells[1]} |")
    print()
    print("\n".join(compare(results["old"][0]["rows"], results["new"][0]["rows"])))


if __name__ == "__main__":
    main()
