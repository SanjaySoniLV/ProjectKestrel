"""ONNX Runtime execution-provider diagnostics and per-model device policy.

Two jobs:

1. **Placement diagnostics.** For every ``ResilientOnnxSession`` built, record
   the providers that were *requested*, the providers ORT *actually* enabled,
   and how many graph nodes landed on each EP. ORT only reports node
   placement in its VERBOSE session log (``session_state.cc ... Node
   placements`` / ``Node(s) placed on [XExecutionProvider]. Number of nodes:
   N``), which goes to the C stderr stream, so a throwaway *probe* session is
   built at VERBOSE inside an fd-level capture of stderr and the summary lines
   are parsed. The session that actually runs is built separately at the
   default severity: ORT fixes a session's log level at construction (neither
   ``RunOptions`` nor ``set_default_logger_severity`` lowers it later), and a
   VERBOSE session logs on every ``run()`` -- e.g. one ``execution_frame.cc``
   "fall back to default allocation" line per dynamically-sized tensor, ~200
   per image for SAM-HQ. Placement is cached per (model, providers, config) so
   a recreate does not probe again, and a CPU-only list is not probed at all
   (every node is on CPU by definition). For EPs that
   compile subgraphs (CoreML, DirectML partitions) a count is the number of
   *fused partitions* plus any loose nodes ORT assigned to that EP, so "many
   nodes on CPU next to a GPU EP" is the signature of a split graph that
   ping-pongs between devices. Each record is logged once
   (``[providers] ...``) and ``placement_summary()`` returns them all for the
   analysis log (``models_loaded`` event). Apple Silicon skips the duplicate
   Core ML build by default, retaining requested and actual providers. Set
   ``KESTREL_ORT_PLACEMENT_DIAG=1`` for node counts. Disable all records with
   ``KESTREL_ORT_PLACEMENT_DIAG=0``.

2. **Transformer-tower device policy.** BioCLIP 2 and SigLIP 2 image towers
   ship as two graphs over ONE shared external-data file of int8 weights
   (``tools/build_gpu_towers.py``):

   * ``*_int8.onnx`` -- dynamically quantised int8 (DynamicQuantizeLinear +
     MatMulInteger). Fast on CPU (BioCLIP ~125 ms), terrible on DirectML
     (13 s per crop: DML's integer kernels) and split into many CPU/CoreML
     partitions on CoreML (no kernels for those ops).
   * ``*_wdq16.onnx`` -- the same int8 weights behind DequantizeLinear with
     fp16 scales, the rest of the graph fp16 (fp32 I/O). Loaded with
     ``session.disable_quant_qdq=1`` ORT folds the DequantizeLinear nodes into
     fp16 weights at session creation: BioCLIP 52 ms / SigLIP 10 ms on an Arc
     140V. Slow on CPU (~800 ms), and CoreML places almost none of an fp16
     graph (macOS CI probe), so it is a DirectML-only graph.

   ``tower_graph`` picks the GPU graph when the session's providers include an
   EP in ``GPU_GRAPH_EPS`` (DirectML), else the int8 graph; ResilientOnnxSession
   falls back to the int8 graph on CPU if the GPU session cannot be built.
   The stock Core ML build keeps the towers on CPU in auto mode. Direct
   Apple Silicon builds can additionally bundle fixed SAM-HQ and mixed FP16
   BioCLIP graphs. ResilientOnnxSession selects these for GPU runs before
   applying stock graph routing. KESTREL_APPLE_MODELS=0 disables that override.
   Optional Phase 4 builds can add mixed FP16 quality and SigLIP and parallel
   CPU SAM decoding. KESTREL_APPLE_PHASE4=0 restores Phase 3 routing.
   The tower_device setting or KESTREL_TOWER_DEVICE=cpu keeps both towers on CPU.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import sys
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

TOWER_KINDS = frozenset({"bird_species", "siglip_image"})
# Stock graph routing. Optional Apple graphs are selected separately by apple_graph.
# SigLIP crop embeddings influence quality. The wdq16 graph moves ~12% of
# crops by one star against the CPU int8 graph (per-crop quantisation noise, not a shift
# a calibration refit could remove). Pinning it keeps stars identical across machines
# and between analysis and upgrade; SigLIP is ~44 ms/crop on CPU, small next to the
# detector. BioCLIP keeps its GPU graph (13 s -> 52 ms on DirectML; top-1 agrees 39/40).
CPU_PINNED_KINDS = frozenset({"siglip_image"})
# Kinds kept on the CPU when the GPU EP is CoreML (macOS). CoreML cannot run most of the
# SAM-HQ graph, so ORT splits the encoder into ~80 CoreML nodes interleaved with ~195 CPU
# nodes and copies tensors at every boundary: on an Apple Silicon runner the encoder took
# ~18.7 s per image on CoreML against ~1.6 s on the CPU (tools/ep_probe.py, ORT 1.23.2 and
# 1.28.0 alike, output identical). The detector and the quality CNN stay on CoreML.
COREML_CPU_PINNED_KINDS = frozenset({"sam_enc", "sam_dec"})
TOWER_DEVICES = ("auto", "cpu", "gpu")

# EPs that get the fp16 "wdq16" tower graph instead of the dynamic-int8 one.
GPU_GRAPH_EPS = frozenset({"DmlExecutionProvider"})
# Lets ORT constant-fold the wdq16 graph's DequantizeLinear nodes at load
# (without it they run on every call: BioCLIP 242 ms instead of 52 ms on DML).
GPU_GRAPH_SESSION_CONFIG = {"session.disable_quant_qdq": "1"}
_MIN_GRAPH_BYTES = 100_000  # LFS pointer stubs are ~130 bytes

_PLACED_RE = re.compile(r"placed on \[(\w+)\]\. Number of nodes: (\d+)")

_lock = threading.Lock()
# Set when a probe captured no placement lines at all: the onnxruntime-windowsml build (ORT 1.25.2)
# writes no log text to stdout/stderr, so probing would only build every model twice for nothing.
_probe_unsupported = False
_records: List[dict] = []
_placement_cache: Dict[tuple, Dict[str, int]] = {}


def _diag_enabled() -> bool:
    return os.environ.get("KESTREL_ORT_PLACEMENT_DIAG", "1").strip().lower() not in {"0", "false", "no", "off"}


def tower_device_setting() -> str:
    env = os.environ.get("KESTREL_TOWER_DEVICE", "").strip().lower()
    if env in TOWER_DEVICES:
        return env
    try:
        try:
            from ...settings_utils import load_persisted_settings  # type: ignore
        except (ImportError, ValueError):
            from settings_utils import load_persisted_settings  # type: ignore
        v = str((load_persisted_settings() or {}).get("tower_device", "auto")).strip().lower()
        return v if v in TOWER_DEVICES else "auto"
    except Exception:
        return "auto"


def tower_use_gpu(gpu_ep: str, device: Optional[str] = None) -> bool:
    """Whether a transformer tower should request the GPU EP (when the run is on GPU)."""
    d = device or tower_device_setting()
    if d == "cpu":
        return False
    if d == "gpu":
        return True
    return gpu_ep != "CoreMLExecutionProvider"


def _ep_name(p) -> str:
    return str(p[0]) if isinstance(p, (tuple, list)) else str(p)


def _usable(path) -> bool:
    try:
        return path is not None and Path(path).is_file() and Path(path).stat().st_size > _MIN_GRAPH_BYTES
    except OSError:
        return False


def tower_graph(providers: list, cpu_path, gpu_path) -> Tuple[str, list, Dict[str, str]]:
    """``(model_path, providers, session_config)`` for a transformer-tower session.

    A provider list containing a ``GPU_GRAPH_EPS`` EP gets the GPU graph plus
    ``GPU_GRAPH_SESSION_CONFIG``; if that graph is missing (e.g. an LFS stub)
    the tower runs the int8 graph on CPU rather than the int8 graph on DirectML
    (13 s per crop). Every other list (CPU, CoreML) gets the int8 graph unchanged.
    """
    if any(_ep_name(p) in GPU_GRAPH_EPS for p in providers):
        if _usable(gpu_path):
            return str(gpu_path), list(providers), dict(GPU_GRAPH_SESSION_CONFIG)
        return str(cpu_path), ["CPUExecutionProvider"], {}
    return str(cpu_path), list(providers), {}


def parse_placement(log_text: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for ep, n in _PLACED_RE.findall(log_text or ""):
        out[ep] = out.get(ep, 0) + int(n)
    return out


def _decode_ort_log(raw: bytes) -> str:
    """ORT writes its log to fd 2 as UTF-16LE on Windows; every character we parse is ASCII,
    so decoding as UTF-8 and dropping the NULs handles both encodings (and a mix of them)."""
    return raw.decode("utf-8", errors="replace").replace("\x00", "")


def _is_ort_log_line(line: str) -> bool:
    return ":onnxruntime:" in line and ("[V:" in line or "[I:" in line)


def _session_options(ort, config: Optional[Dict[str, str]]):
    so = ort.SessionOptions()
    for k, v in (config or {}).items():
        if k == "kestrel.sam_threads":
            so.intra_op_num_threads = int(v)
        else:
            so.add_session_config_entry(str(k), str(v))
    return so


def _apple_coreml(providers) -> bool:
    return (sys.platform == "darwin" and platform.machine() == "arm64"
            and any(_ep_name(p) == "CoreMLExecutionProvider" for p in providers))


def apple_memory_pressure():
    """macOS warning or critical pressure. An unavailable signal keeps the configured limit."""
    import ctypes

    try:
        level = ctypes.c_int()
        size = ctypes.c_size_t(ctypes.sizeof(level))
        result = ctypes.CDLL(None).sysctlbyname(
            b"kern.memorystatus_vm_pressure_level", ctypes.byref(level), ctypes.byref(size), None, 0,
        )
        return result == 0 and level.value in (2, 4)
    except (AttributeError, OSError):
        return False


def apple_phase4_enabled():
    return (sys.platform == "darwin" and platform.machine() == "arm64"
            and os.environ.get("KESTREL_APPLE_MODELS", "1") != "0"
            and os.environ.get("KESTREL_APPLE_PHASE4", "1") != "0")


def apple_phase5_enabled():
    return apple_phase4_enabled() and os.environ.get("KESTREL_APPLE_PHASE5", "1") != "0"


def parallel_sam_enabled(cpu_path):
    return (apple_phase4_enabled() and cpu_path.name == "sam_hq_vit_tiny_decoder.onnx"
            and (cpu_path.parent.parent / "apple" / "parallel-sam.enabled").is_file())


_APPLE_GRAPHS = {
    ("quality_v5", "model.onnx"): "quality.onnx",
    ("siglip_image", "siglip2_b16_image_int8.onnx"): "siglip.onnx",
    ("sam_enc", "sam_hq_vit_tiny_encoder.onnx"): "sam-encoder.onnx",
    ("bird_species", "bioclip2_image_int8.onnx"): "fp16.onnx",
}


def apple_graph(kind, cpu_path):
    """Optional fixed graphs in the direct Apple Silicon build, for GPU runs only."""
    name = _APPLE_GRAPHS.get((kind, cpu_path.name))
    if not name or sys.platform != "darwin" or platform.machine() != "arm64":
        return None
    if os.environ.get("KESTREL_APPLE_MODELS", "1") == "0":
        return None
    if kind in ("quality_v5", "siglip_image") and not apple_phase4_enabled():
        return None
    if kind == "quality_v5" and os.environ.get("KESTREL_COREML_CPU_QUALITY") == "1":
        return None
    path = cpu_path.parent.parent / "apple" / name
    if not _usable(path) or (kind in TOWER_KINDS and tower_device_setting() == "cpu"):
        return None
    return path


def _cache_providers(ort, model_path, providers, kind):
    """Cache Apple Silicon Core ML builds. An empty override disables caching."""
    root = os.environ.get("KESTREL_COREML_CACHE_DIR")
    cached = ("detector", "quality_v5", "sam_enc", "bird_species", "siglip_image")
    if root == "" or kind not in cached or not _apple_coreml(providers):
        return providers
    try:
        if root is None:
            root = Path.home() / "Library" / "Caches" / "org.ProjectKestrel" / "CoreML"
        model = Path(model_path)
        # ORT's default path-based cache key can survive a model replacement.
        digest = hashlib.sha256(repr((ort.__version__, platform.mac_ver()[0], providers)).encode())
        for path in (model, Path(str(model) + ".data")):
            if path != model and not path.exists():
                continue
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
        folder = Path(root).expanduser().resolve() / digest.hexdigest()
        folder.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError, ValueError):
        return providers
    return [(_ep_name(p), {**(p[1] if isinstance(p, (tuple, list)) else {}),
                           "ModelCacheDirectory": str(folder)})
            if _ep_name(p) == "CoreMLExecutionProvider" else p for p in providers]


def _needs_probe(providers: List[str]) -> bool:
    if _apple_coreml(providers) and "KESTREL_ORT_PLACEMENT_DIAG" not in os.environ:
        return False
    return any(_ep_name(p) != "CPUExecutionProvider" for p in providers)


def _probe_placement(ort, model_path: str, providers: List[str],
                     config: Optional[Dict[str, str]]) -> Optional[Dict[str, int]]:
    """Build a throwaway VERBOSE session with fd 2 captured and return its per-EP
    node counts, or None when the capture cannot be set up (no fd 2, frozen GUI
    app...). A build error propagates: the real build would fail the same way."""
    so = _session_options(ort, config)
    so.log_severity_level = 0
    so.log_verbosity_level = 0
    captured = ""
    with _lock:
        saved = None
        tmp = None
        try:
            sys.stderr.flush()
        except Exception:
            pass
        try:
            tmp = tempfile.TemporaryFile(mode="w+b")
            saved = os.dup(2)
            os.dup2(tmp.fileno(), 2)
        except Exception:
            if saved is not None:
                try:
                    os.dup2(saved, 2)
                    os.close(saved)
                except Exception:
                    pass
            if tmp is not None:
                try:
                    tmp.close()
                except Exception:
                    pass
            return None
        try:
            probe = ort.InferenceSession(model_path, sess_options=so, providers=providers)
            # Release before the real build so a GPU EP never holds two copies.
            del probe
        finally:
            try:
                os.dup2(saved, 2)
                os.close(saved)
            except Exception:
                pass
            try:
                tmp.seek(0)
                captured = _decode_ort_log(tmp.read())
            except Exception:
                captured = ""
            try:
                tmp.close()
            except Exception:
                pass
    # Re-emit anything that is not ORT's verbose/info chatter (warnings, other
    # threads' prints that landed in the capture window).
    if captured:
        rest = [ln for ln in captured.splitlines() if ln.strip() and not _is_ort_log_line(ln)]
        if rest:
            try:
                sys.stderr.write("\n".join(rest) + "\n")
            except Exception:
                pass
    return parse_placement(captured)


def _record_session(kind: str, model_path: str, requested: list, actual: list, nodes: Optional[Dict[str, int]],
                    config: Optional[Dict[str, str]]) -> None:
    record = {
        "kind": str(kind),
        "model": os.path.basename(str(model_path)),
        "requested": list(requested),
        "actual": actual,
        "nodes": nodes or {},
    }
    if config:
        record["config"] = dict(config)
    with _lock:
        _records.append(record)
        del _records[:-64]
    try:
        from ..logging_utils import debug
        nodes = ", ".join(f"{k.replace('ExecutionProvider', '')}={v}" for k, v in record["nodes"].items())
        if not nodes:
            nodes = "all CPU (not probed)" if actual == ["CPUExecutionProvider"] else "n/a"
        debug(
            f"[providers] {record['kind'] or record['model']} ({record['model']}): "
            f"requested={record['requested']} actual={record['actual']} nodes: {nodes}"
            + (f" config={record['config']}" if config else "")
        )
    except Exception:
        pass


def build_session(model_path: str, providers: List[str], kind: str = "",
                  config: Optional[Dict[str, str]] = None, vendor=None):
    """``ort.InferenceSession`` + placement record (see the module docstring).
    The returned session always logs at ORT's default severity.
    ``config`` = session config entries (``SessionOptions.add_session_config_entry``).
    ``vendor`` = an ``enhanced_gpu.VendorSpec``: build on that vendor EP's GPU device instead of
    ``providers`` (enhanced GPU mode; raises if it cannot, the caller falls back)."""
    import onnxruntime as ort

    if vendor is not None:
        from . import enhanced_gpu
        sess = enhanced_gpu.build_vendor_session(ort, model_path, _session_options(ort, config), vendor)
        try:
            actual = [str(p) for p in sess.get_providers()]
        except Exception:
            actual = []
        _record_session(kind, model_path, [f"{vendor.ep_name} (enhanced GPU)"], actual, None, config)
        return sess
    if (kind == "quality_v5" and os.environ.get("KESTREL_COREML_CPU_QUALITY") == "1"
            and _apple_coreml(providers)):
        providers = ["CPUExecutionProvider"]
    requested = providers
    providers = _cache_providers(ort, model_path, providers, kind)
    try:
        return _build_ort_session(ort, model_path, providers, requested, kind, config)
    except Exception as exc:
        if providers is requested:
            raise
        # A stale or partial cache must not break normal inference.
        from ..logging_utils import warn
        warn(f"[providers] {kind} cache failed ({type(exc).__name__}), retrying uncached")
        return _build_ort_session(ort, model_path, requested, requested, kind, config)


def _build_ort_session(ort, model_path, providers, requested, kind, config):
    if not _diag_enabled():
        return ort.InferenceSession(model_path, sess_options=_session_options(ort, config), providers=providers)
    key = (str(model_path), repr(list(providers)), tuple(sorted((config or {}).items())))
    with _lock:
        nodes = _placement_cache.get(key)
    global _probe_unsupported
    if nodes is None and not _probe_unsupported and _needs_probe(providers):
        nodes = _probe_placement(ort, model_path, providers, config)
        if nodes is not None:
            with _lock:
                _placement_cache[key] = nodes
            if not nodes:
                _probe_unsupported = True
    sess = ort.InferenceSession(model_path, sess_options=_session_options(ort, config), providers=providers)
    try:
        actual = [str(p) for p in sess.get_providers()]
    except Exception:
        actual = []
    _record_session(kind, model_path, requested, actual, nodes, config)
    return sess


def placement_summary() -> List[dict]:
    with _lock:
        return [dict(r) for r in _records]


def clear() -> None:
    global _probe_unsupported
    with _lock:
        _probe_unsupported = False
        _records.clear()
        _placement_cache.clear()
