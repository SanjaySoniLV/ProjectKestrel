"""Native Apple CoreML (MLProgram) drop-in session backend for Apple Silicon.

Replaces ONNX Runtime's fragmented ``CoreMLExecutionProvider`` (which splits
SAM-HQ into ~80 partitions and cannot run BioCLIP 2's int8/wdq16 graphs) with
single-partition FP16 CoreML ``.mlpackage`` models executed directly on the
Apple Neural Engine (ANE) and Metal GPU via ``coremltools``.

Exposes the exact subset of ``onnxruntime.InferenceSession`` used by
``ResilientOnnxSession`` and the Kestrel wrappers:
  - ``run(output_names, input_feed, run_options=None)``
  - ``get_inputs()`` / ``get_outputs()``
  - ``get_providers()``

Disable at runtime with ``KESTREL_COREML_NATIVE=0``.
Override ``.mlpackage`` search directory with ``KESTREL_COREML_DIR=/path``.
Opt SigLIP 2 into CoreML FP16 (by default kept on CPU int8 for cross-machine
star-rating parity) with ``KESTREL_COREML_SIGLIP=1``.
"""

from __future__ import annotations

import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

# Empirically measured optimal ComputeUnit per model kind on Apple Silicon (M4 Pro):
# - CNNs & ANE-friendly ViTs (mdv5a, mdv1000-cedar, bioclip2, siglip2, quality_v5)
#   are ~2x faster on CPU_AND_NE (Neural Engine) than CPU_AND_GPU.
# - sam_enc (SAM-HQ ViT-Tiny encoder, 683x1024) is ~2x faster on CPU_AND_GPU (Metal GPU)
#   with higher FP16 cosine parity (0.999997 vs 0.999511).
PREFERRED_COMPUTE_UNIT: Dict[str, str] = {
    "detector": "CPU_AND_NE",
    "bird_species": "CPU_AND_NE",
    "siglip_image": "CPU_AND_NE",
    "quality_v5": "CPU_AND_GPU",
    "sam_enc": "CPU_AND_GPU",
}

# Friendly alias stems so a single .mlpackage name works regardless of whether
# the ONNX path is *_int8.onnx, *_wdq16.onnx, or the full filename stem.
_STEM_ALIASES: Dict[str, Tuple[str, ...]] if False else Dict[str, Sequence[str]] = {
    "bioclip2_image_int8": ("bioclip2", "bioclip2_image_int8"),
    "bioclip2_image_wdq16": ("bioclip2", "bioclip2_image_wdq16"),
    "siglip2_b16_image_int8": ("siglip2", "siglip2_b16_image_int8"),
    "siglip2_b16_image_wdq16": ("siglip2", "siglip2_b16_image_wdq16"),
    "sam_hq_vit_tiny_encoder": ("sam_enc", "sam_hq_vit_tiny_encoder"),
    "model": ("quality_v5", "model"),
}


@dataclass(frozen=True)
class _TensorMeta:
    name: str
    shape: List[int]
    type: str = "tensor(float)"


def is_enabled() -> bool:
    """True on Apple Silicon macOS unless disabled via KESTREL_COREML_NATIVE=0."""
    if sys.platform != "darwin" or platform.machine().lower() != "arm64":
        return False
    env = os.environ.get("KESTREL_COREML_NATIVE", "1").strip().lower()
    return env not in {"0", "false", "no", "off"}


def siglip_enabled() -> bool:
    """True only when the user explicitly opts SigLIP 2 into CoreML FP16."""
    env = os.environ.get("KESTREL_COREML_SIGLIP", "0").strip().lower()
    return env in {"1", "true", "yes", "on"}


def is_available() -> bool:
    if not is_enabled():
        return False
    try:
        import coremltools  # noqa: F401
        return True
    except Exception:
        return False


def find_mlpackage(onnx_path: Path | str, kind: str = "") -> Optional[Path]:
    """Locate a pre-converted ``.mlpackage`` matching ``onnx_path`` / ``kind``."""
    p = Path(onnx_path)
    stem = p.stem
    candidate_stems = list(_STEM_ALIASES.get(stem, (stem,)))
    if kind and kind not in candidate_stems:
        candidate_stems.append(kind)

    search_dirs: List[Path] = []
    env_dir = os.environ.get("KESTREL_COREML_DIR", "").strip()
    if env_dir:
        search_dirs.append(Path(env_dir))
    # 1. Sibling of the .onnx file
    search_dirs.append(p.parent)
    # 2. <models_root>/coreml/ (e.g. models/speciesnet/mdv5a.onnx -> models/coreml/mdv5a.mlpackage)
    search_dirs.append(p.parent.parent / "coreml")
    # 3. Repo/app models/coreml/ fallback
    try:
        from ..config import MODELS_DIR
        search_dirs.append(Path(MODELS_DIR) / "coreml")
    except Exception:
        pass

    seen = set()
    for d in search_dirs:
        if d in seen:
            continue
        seen.add(d)
        if not d.is_dir():
            continue
        for s in candidate_stems:
            cand = d / f"{s}.mlpackage"
            if cand.is_dir():
                return cand
    return None


def _resolve_compute_unit(kind: str):
    import coremltools as ct

    override = os.environ.get(f"KESTREL_COREML_CU_{kind.upper()}", "").strip().upper()
    name = override or PREFERRED_COMPUTE_UNIT.get(kind, "ALL")
    mapping = {
        "ALL": ct.ComputeUnit.ALL,
        "CPU_AND_NE": ct.ComputeUnit.CPU_AND_NE,
        "CPU_AND_GPU": ct.ComputeUnit.CPU_AND_GPU,
        "CPU_ONLY": ct.ComputeUnit.CPU_ONLY,
    }
    return mapping.get(name, ct.ComputeUnit.ALL), name


class CoreMLSession:
    """Drop-in ``ort.InferenceSession`` adapter backed by native CoreML MLModel."""

    def __init__(self, mlpackage_path: Path | str, kind: str = "") -> None:
        import coremltools as ct

        self.mlpackage_path = Path(mlpackage_path).resolve()
        self.kind = kind
        cu, cu_name = _resolve_compute_unit(kind)
        self._cu_name = cu_name
        self._model = ct.models.MLModel(str(self.mlpackage_path), compute_units=cu)
        spec = self._model.get_spec()

        self._inputs: List[_TensorMeta] = []
        for inp in spec.description.input:
            shape = list(inp.type.multiArrayType.shape) if inp.type.HasField("multiArrayType") else []
            self._inputs.append(_TensorMeta(name=inp.name, shape=shape))

        self._outputs: List[_TensorMeta] = []
        for out in spec.description.output:
            shape = list(out.type.multiArrayType.shape) if out.type.HasField("multiArrayType") else []
            self._outputs.append(_TensorMeta(name=out.name, shape=shape))

        self._output_names = [o.name for o in self._outputs]

    def get_providers(self) -> List[str]:
        return [f"CoreMLNative({self._cu_name})"]

    def get_inputs(self) -> List[_TensorMeta]:
        return list(self._inputs)

    def get_outputs(self) -> List[_TensorMeta]:
        return list(self._outputs)

    def run(
        self,
        output_names: Optional[Sequence[str]],
        input_feed: Dict[str, Any],
        run_options: Any = None,
    ) -> List[np.ndarray]:
        feed = {
            k: np.ascontiguousarray(v, dtype=np.float32) if isinstance(v, np.ndarray) else v
            for k, v in input_feed.items()
        }
        pred = self._model.predict(feed)
        names = list(output_names) if output_names else self._output_names
        results: List[np.ndarray] = []
        for name in names:
            arr = pred[name]
            if isinstance(arr, np.ndarray) and arr.dtype != np.float32:
                arr = arr.astype(np.float32, copy=False)
            results.append(arr)
        return results


def try_build_session(onnx_path: Path | str, kind: str = "") -> Optional[CoreMLSession]:
    """Return a ``CoreMLSession`` for ``(onnx_path, kind)`` if enabled and available, else ``None``."""
    if not is_available():
        return None
    if kind == "siglip_image" and not siglip_enabled():
        return None
    if kind == "sam_dec":
        # SAM-HQ decoder has dynamic prompt shapes and takes <5 ms on CPU.
        return None
    mlpkg = find_mlpackage(onnx_path, kind=kind)
    if mlpkg is None:
        return None
    return CoreMLSession(mlpkg, kind=kind)


__all__ = [
    "CoreMLSession",
    "PREFERRED_COMPUTE_UNIT",
    "find_mlpackage",
    "is_available",
    "is_enabled",
    "siglip_enabled",
    "try_build_session",
]
