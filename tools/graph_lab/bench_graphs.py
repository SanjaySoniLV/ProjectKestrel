"""Time and compare the shipped graphs with the ones build_graphs.py wrote, on every provider here.

    python tools/graph_lab/bench_graphs.py --graphs DIR [--models sam_enc,sam_dec] [--out result.json]

Providers: CPU always; Core ML on macOS; DirectML and the Windows ML vendor runtime (for example
OpenVINO on Intel) on Windows. Each combination runs in its own process, because a vendor runtime can
end the process. Outputs are compared with the shipped graph on the CPU.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analyzer"))
MODELS = ROOT / "analyzer" / "models"
SHIPPED = {
    "sam_enc": MODELS / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx",
    "sam_dec": MODELS / "speciesnet" / "sam_hq_vit_tiny_decoder.onnx",
    "quality": MODELS / "quality" / "model.onnx",
    "detector": MODELS / "speciesnet" / "mdv5a.onnx",
}
PHOTO_HW = (4660, 6984)  # full-size output the shipped decoder is asked for (32 MP photo)


def make_feeds(path: Path) -> None:
    """Inputs for every model from one bundled photo, saved once and shared by all runs."""
    import onnxruntime as ort
    from PIL import Image
    export = ROOT / "analyzer" / "sample_sets" / "1_mojave_desert" / ".kestrel" / "export"
    photo = Image.open(sorted(export.glob("*.jpg"))[0]).convert("RGB")
    chw = lambda w, h: np.asarray(photo.resize((w, h)), np.float32).transpose(2, 0, 1)[None]  # noqa: E731
    image = chw(1024, 683)
    enc = ort.InferenceSession(str(SHIPPED["sam_enc"]), providers=["CPUExecutionProvider"])
    emb, interm = enc.run(None, {"input_image": image})
    mask = np.zeros((1, 1, 1024, 1024), np.float32)
    mask[..., 200:800, 250:750] = 1
    np.savez(path, input_image=image, images=chw(1280, 1280) / 255.0, image_embeddings=emb,
             interm_embeddings=interm, point_coords=np.array([[[300, 180], [700, 520]]], np.float32),
             point_labels=np.array([[2, 3]], np.float32), mask_input=np.zeros((1, 1, 256, 256), np.float32),
             has_mask_input=np.zeros(1, np.float32), orig_im_size=np.array([PHOTO_HW], np.float32),
             padded_im_size=np.array([[683, 1024]], np.float32),
             input=np.concatenate([(chw(1024, 1024) / 255 - 0.45) / 0.225, mask - 0.5], 1).astype(np.float32))


def open_session(path: str, provider: str):
    import onnxruntime as ort
    if provider == "vendor":
        from kestrel_analyzer.ml import enhanced_gpu as eg
        registered = eg.ensure_runtime(download=False)
        names = eg.vendor_candidates(ort, registered)
        if not names:
            raise RuntimeError("no vendor runtime installed")
        so = ort.SessionOptions()
        so.add_provider_for_devices(eg.gpu_devices_for(ort, names[0]), {})
        return ort.InferenceSession(path, sess_options=so), {}
    providers = {
        "cpu": ["CPUExecutionProvider"],
        "coreml": ["CoreMLExecutionProvider", "CPUExecutionProvider"],
        "coreml_mlprogram": [("CoreMLExecutionProvider", {"ModelFormat": "MLProgram"}), "CPUExecutionProvider"],
        "dml": ["DmlExecutionProvider", "CPUExecutionProvider"],
    }[provider]
    nodes = {}
    if provider.startswith("coreml"):
        from kestrel_analyzer.ml.providers import _probe_placement
        nodes = _probe_placement(ort, path, providers, None) or {}
    return ort.InferenceSession(path, providers=providers), nodes


def run_one(path: str, provider: str, feeds: str, out: str, runs: int) -> None:
    t0 = time.perf_counter()
    sess, nodes = open_session(path, provider)
    load = time.perf_counter() - t0
    data = np.load(feeds)
    feed = {i.name: data[i.name] for i in sess.get_inputs()}
    names = [o.name for o in sess.get_outputs()]
    t0 = time.perf_counter()
    first = sess.run(None, feed)
    first_s = time.perf_counter() - t0
    for _ in range(2):
        sess.run(None, feed)
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        sess.run(None, feed)
        times.append(1000 * (time.perf_counter() - t0))
    np.savez(out + ".npz", **{n: v for n, v in zip(names, first, strict=True) if n != "masks"})
    Path(out).write_text(json.dumps({"ms": round(statistics.median(times), 1), "min_ms": round(min(times), 1),
                                     "load_s": round(load, 2), "first_s": round(first_s, 2), "nodes": nodes}))


def compare(ref, got) -> dict:
    a, b = np.load(ref), np.load(got)
    cos, diff = 1.0, 0.0
    for k in a.files:
        if k not in b.files:
            continue
        x, y = a[k].astype(np.float64).ravel(), b[k].astype(np.float64).ravel()
        if not np.isfinite(y).all():
            return {"cos": None, "max_diff": None, "finite": False}
        cos = min(cos, float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-30)))
        diff = max(diff, float(np.abs(x - y).max()))
    return {"cos": round(cos, 7), "max_diff": round(diff, 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graphs", type=Path)
    ap.add_argument("--models", default="sam_dec,sam_enc,quality,detector")
    ap.add_argument("--providers", default="")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--all-variants", action="store_true", help="every <model>*.onnx file in --graphs")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--out", type=Path, default=Path("graph_bench.json"))
    ap.add_argument("--one", nargs=4, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.one:
        return run_one(*a.one, a.runs)
    import onnxruntime as ort
    avail = ort.get_available_providers()
    providers = a.providers.split(",") if a.providers else (
        ["cpu"] + (["coreml", "coreml_mlprogram"] if "CoreMLExecutionProvider" in avail else [])
        + (["dml", "vendor"] if "DmlExecutionProvider" in avail else []))
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        feeds = os.path.join(tmp, "feeds.npz")
        make_feeds(Path(feeds))
        for model in a.models.split(","):
            graphs = {"shipped": SHIPPED[model], "new": a.graphs / f"{model}.onnx",
                      "new_fp16": a.graphs / f"{model}_fp16.onnx"}
            if a.all_variants:
                graphs = {"shipped": SHIPPED[model], **{f.stem: f for f in sorted(a.graphs.glob(f"{model}*.onnx"))}}
            ref = None
            for provider in providers:
                for tag, path in graphs.items():
                    # ORT's CPU kernels have no float16 path worth timing, and its Core ML
                    # provider places almost no float16 nodes.
                    if tag.endswith("_fp16") and not (provider in ("dml", "vendor")):
                        continue
                    out = os.path.join(tmp, f"{model}_{provider}_{tag}.json")
                    row = {"model": model, "provider": provider, "graph": tag}
                    try:
                        p = subprocess.run([sys.executable, __file__, "--runs", str(a.runs), "--one", str(path),
                                            provider, feeds, out], capture_output=True, text=True,
                                           errors="replace", timeout=a.timeout)
                        if os.path.exists(out):
                            row.update(json.loads(Path(out).read_text()))
                            ref = ref or out + ".npz"
                            row.update(compare(ref, out + ".npz"))
                        else:
                            row["error"] = f"exit {p.returncode}: {p.stderr.strip()[-300:]}"
                    except subprocess.TimeoutExpired:
                        row["error"] = f"no result after {a.timeout} s"
                    rows.append(row)
                    print(json.dumps(row), flush=True)
                    a.out.write_text(json.dumps({"ort": ort.__version__, "platform": sys.platform, "rows": rows},
                                                indent=1))


if __name__ == "__main__":
    main()
