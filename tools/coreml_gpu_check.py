"""Does this Mac give Core ML a GPU? Lists the devices, then times one model on each.

    python tools/coreml_gpu_check.py [--model PATH] [--runs 5]

A device can be listed and still do no work, so the timing is the real test: if "CPU and
GPU" is no faster than "CPU only", Core ML is not getting a useful GPU here.
"""
from __future__ import annotations

import argparse
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[1]
DEVICES_SWIFT = """
import CoreML
import Metal
for d in MTLCopyAllDevices() { print("Metal device: \\(d.name), low power \\(d.isLowPower)") }
if #available(macOS 14.0, *) {
  for d in MLComputeDevice.allComputeDevices {
    switch d {
    case .cpu: print("Core ML device: CPU")
    case .gpu(let g): print("Core ML device: GPU (\\(g.metalDevice.name))")
    case .neuralEngine(let n): print("Core ML device: Neural Engine (\\(n.totalCoreCount) cores)")
    @unknown default: print("Core ML device: unknown")
    }
  }
}
"""


def list_devices() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "devices.swift"
        source.write_text(DEVICES_SWIFT, encoding="utf-8")
        done = subprocess.run(["swift", str(source)], capture_output=True, text=True, check=False)
    return done.stdout.strip() or f"could not list devices: {done.stderr.strip()[-500:]}"


def time_model(path: Path, providers: list, runs: int) -> tuple[float, np.ndarray]:
    session = ort.InferenceSession(str(path), providers=providers)
    rng = np.random.default_rng(0)
    feeds = {
        i.name: rng.random([d if isinstance(d, int) else 1 for d in i.shape], dtype=np.float32)
        for i in session.get_inputs()
    }
    output = session.run(None, feeds)[0]  # the first run compiles the model
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        session.run(None, feeds)
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times), output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", type=Path, default=ROOT / "analyzer/models/quality/model.onnx")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}, ONNX Runtime {ort.__version__}\n")
    print(list_devices())
    print(f"\n{args.model.name}, median of {args.runs} runs\n")
    print("| Where | Format | ms | Largest difference from CPU |\n|---|---|---|---|")
    base, reference = time_model(args.model, ["CPUExecutionProvider"], args.runs)
    print(f"| ONNX Runtime CPU | | {base:.0f} | |")
    for model_format in ("NeuralNetwork", "MLProgram"):
        for units in ("CPUOnly", "CPUAndGPU", "ALL"):
            options = {"ModelFormat": model_format, "MLComputeUnits": units}
            providers = [("CoreMLExecutionProvider", options), "CPUExecutionProvider"]
            ms, output = time_model(args.model, providers, args.runs)
            print(f"| Core ML {units} | {model_format} | {ms:.0f} | {np.abs(output - reference).max():.4f} |")


if __name__ == "__main__":
    main()
