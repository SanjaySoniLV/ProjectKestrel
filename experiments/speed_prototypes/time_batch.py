"""Time one image per run against five per run, and compare the outputs.

usage: time_batch.py MODELS_DIR [EP]   (run make_batch.py MODELS_DIR 5 first; EP defaults to DmlExecutionProvider)
For a vendor runtime, call main() with a function that builds a session from a path.
"""
import statistics
import sys
import time

import numpy as np

B = 5
GRAPHS = ("bioclip/bioclip2_image_wdq16", "siglip/siglip2_b16_image_wdq16", "quality/model_fp16")


def main(models, build):
    rng = np.random.default_rng(0)
    for g in GRAPHS:
        one, many = build(f"{models}/{g}.onnx"), build(f"{models}/{g}_b{B}.onnx")
        i = one.get_inputs()[0]
        x = rng.uniform(-1, 1, [B, *i.shape[1:]]).astype(np.float32)
        if "quality" in g:
            x[:, 3] = -0.5
            x[:, 3, 200:800, 300:700] = 0.5

        def singles(s=one, x=x, name=i.name):
            return np.concatenate([s.run(None, {name: x[k:k + 1]})[0] for k in range(B)])

        def batch(s=many, x=x, name=i.name):
            return s.run(None, {name: x})[0]

        times = {"singles": [], "batch": []}
        for r in range(23):
            for label, fn in (("singles", singles), ("batch", batch)):
                t = time.perf_counter()
                out = fn()
                if r >= 3:
                    times[label].append((time.perf_counter() - t) * 1000)
                if label == "singles":
                    a = out
        print(f"{g}: {B} singles {statistics.median(times['singles']):.1f} ms, one batch "
              f"{statistics.median(times['batch']):.1f} ms, largest output difference {np.abs(a - out).max():.4g} "
              f"of {np.abs(a).max():.3g}, providers {many.get_providers()}", flush=True)


if __name__ == "__main__":
    import onnxruntime as ort

    ep = sys.argv[2] if len(sys.argv) > 2 else "DmlExecutionProvider"
    so = ort.SessionOptions()
    so.enable_mem_pattern = False
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    main(sys.argv[1], lambda p: ort.InferenceSession(p, so, providers=[ep, "CPUExecutionProvider"]))
