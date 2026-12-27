"""Advanced diagnostics: analyse one bundled reference photo and compare.

Settings > Performance > "Run advanced diagnostics" and the bug report's
"Run advanced diagnostics and include the report" both come here. The run
copies ``models/diagnostics/reference.CR3`` into a temporary folder and
analyses it with ``AnalysisPipeline.process_folder``, the code path every
local analysis takes, with the user's own analysis settings
(``analysis_options.options_from_settings``). It does that on the CPU and,
when ONNX Runtime offers a GPU provider, on the GPU, once per detector. Each
model's output is then compared with ``reference.json``, which
``tools/build_diagnostics_reference.py`` writes from a CPU run of the same
code. The point is to see *which* model goes wrong on a user's machine (the
detector finding nothing, a GPU graph drifting, a decode failure), not to
re-test the pipeline in a second implementation.

A few options that change the numbers but not the code path are pinned so a
run can be compared with the reference (``PINNED_OPTIONS``: species regions,
mask threshold, crop count, exposure quality, smart search). The user's own
values are still listed in the report.

The report carries no machine id, account or photo paths: the temporary
folder is replaced with ``<diagnostics>`` before anything leaves the run.
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from analysis_options import DETECTORS, options_from_settings
from kestrel_analyzer.config import MODELS_DIR

REFERENCE_DIR = MODELS_DIR / "diagnostics"
REFERENCE_PHOTO = "reference.CR3"
REFERENCE_JSON = "reference.json"
REPORT_FORMAT = "kestrel-advanced-diagnostics"
REPORT_VERSION = 1
MAX_REPORT_TEXT_CHARS = 48_000

# Settings that change what an analysis does or which hardware it uses.
SETTING_KEYS = (
    "wildlife_model_mode", "detector_name", "detection_threshold", "mask_threshold",
    "max_bird_crops", "parallel_prefetch", "scene_time_threshold", "scene_break_gap_seconds",
    "raw_use_embedded_preview", "tower_device", "bird_regions", "smart_search_enabled",
    "species_detection_enabled", "wildlife_enabled", "exposure_quality", "thumbnail_max_width",
    "thumbnail_jpeg_compression", "rating_profile", "rating_thresholds_custom",
    "quality_head_influence", "quality_occlusion_influence", "ui_language",
    "gpu", "enhanced_gpu_enabled", "gpu_resilience_enabled", "gpu_aggressive_recreate",
)
# Options that change a reference photo's numbers but not which code runs: pinned to the
# values the reference was built with, so a healthy machine with non-default settings
# still matches. The user's own values stay in the report's settings block.
PINNED_OPTIONS = {"mask_threshold": 0.5, "max_bird_crops": 10, "exposure_quality": "balanced",
                  "smart_search_enabled": True, "species_regions": ["global"]}

# (ok tolerance, still-usable tolerance). Past the second the step has failed.
TOL_SCORE = (0.05, 0.2)
TOL_STOPS = (0.15, 0.6)
TOL_COSINE = (0.98, 0.9)
MIN_BOX_IOU = 0.8

ProgressFn = Callable[[str, float], None]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------- environment

def _versions() -> Dict[str, str]:
    out: Dict[str, str] = {"python": platform.python_version()}
    for name in ("onnxruntime", "numpy", "cv2", "rawpy", "pandas", "PIL"):
        try:
            mod = __import__(name)
            out[name] = str(getattr(mod, "__version__", "?"))
        except Exception as e:  # a missing library is itself a finding
            out[name] = f"unavailable ({type(e).__name__})"
    try:
        import rawpy
        out["libraw"] = ".".join(str(p) for p in rawpy.libraw_version)
    except Exception as e:
        out["libraw"] = f"unavailable ({type(e).__name__})"
    return out


def _gpu_ep() -> str:
    from kestrel_analyzer.ml import GPU_EP
    return GPU_EP


def _available_providers() -> List[str]:
    try:
        import onnxruntime as ort
        return list(ort.get_available_providers())
    except Exception as e:
        return [f"unavailable ({type(e).__name__}: {e})"]


def _gpu_hardware() -> Dict[str, Any]:
    """GPU devices and drivers as ONNX Runtime and Windows ML see them (Windows only)."""
    if sys.platform != "win32":
        return {}
    try:
        from kestrel_analyzer.ml import enhanced_gpu
        return {"enhanced_gpu": enhanced_gpu.platform_status(),
                "hardware": enhanced_gpu.enumerate_hardware(download=False)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def _memory_gb() -> Optional[float]:
    try:
        import psutil
        return round(psutil.virtual_memory().total / 1e9, 1)
    except Exception:  # psutil is optional; the report just omits memory
        return None


def describe_system(app_version: str) -> Dict[str, Any]:
    return {
        "app_version": app_version,
        "frozen": bool(getattr(sys, "frozen", False)),
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "memory_gb": _memory_gb(),
        "versions": _versions(),
        "gpu_ep": _gpu_ep(),
        "available_providers": _available_providers(),
        "gpu": _gpu_hardware(),
    }


def relevant_settings(settings: dict) -> Dict[str, Any]:
    out = {k: settings[k] for k in SETTING_KEYS if k in settings}
    out["effective_analysis_options"] = options_from_settings(settings)
    return out


# ----------------------------------------------------------------------- reference

def load_reference() -> Dict[str, Any]:
    with open(REFERENCE_DIR / REFERENCE_JSON, encoding="utf-8") as f:
        return json.load(f)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def reference_key(detector: str, embedded_preview: bool) -> str:
    return f"{detector}|{'preview' if embedded_preview else 'raw'}"


# ---------------------------------------------------------------------- one run

def _stage_timings(entries: List[dict]) -> List[Dict[str, Any]]:
    """Each logged event with the seconds until the next one (how long that step took)."""
    def _ts(e):
        try:
            return datetime.fromisoformat(str(e.get("timestamp_utc", "")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    out = []
    for i, e in enumerate(entries):
        t0, t1 = _ts(e), _ts(entries[i + 1]) if i + 1 < len(entries) else None
        step = {"event": e.get("event"), "level": e.get("level")}
        if e.get("stage"):
            step["stage"] = e["stage"]
        if t0 is not None and t1 is not None:
            step["seconds"] = round(t1 - t0, 3)
        out.append(step)
    return out


def _read_run_log(kestrel_dir: Path) -> List[dict]:
    from kestrel_analyzer.logging_utils import read_log_entries
    entries: List[dict] = []
    for p in sorted(kestrel_dir.glob("*.jsonl")):
        entries.extend(read_log_entries(str(p)))
    entries.sort(key=lambda e: str(e.get("timestamp_utc", "")))
    return entries


def _embedding(kestrel_dir: Path, slot: Optional[str]) -> Optional[List[float]]:
    from kestrel_analyzer.embedding_store import load_embeddings
    keys, matrix, _ = load_embeddings(str(kestrel_dir), slot=slot)
    if not keys:
        return None
    return [round(float(x), 5) for x in matrix[0].astype("float32")]


def _extract_result(kestrel_dir: Path) -> Dict[str, Any]:
    """The per-model outputs of the one analysed photo, from the files the pipeline wrote."""
    from kestrel_analyzer.database import load_database
    db, _ = load_database(str(kestrel_dir), "advanced-diagnostics")
    if len(db) == 0:
        return {"rows": 0}
    row = db.iloc[0]
    try:
        crops = json.loads(str(row.get("crops_json") or "[]"))
    except ValueError:
        crops = []
    primary = crops[0] if crops else {}

    def num(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return None if f != f else round(f, 5)

    detections = [{"score": num(c.get("detection_confidence")),
                   "box": [num((c.get("bbox") or {}).get(k)) for k in
                           ("x_min_norm", "y_min_norm", "x_max_norm", "y_max_norm")]}
                  for c in crops]
    return {
        "rows": int(len(db)),
        "species": str(row.get("species") or ""),
        "species_confidence": num(row.get("species_confidence")),
        "detections": detections,
        "detection_scores": str(row.get("detection_scores") or ""),
        "animal_score": num(primary.get("animal_score")),
        "bird_prob": num(primary.get("bird_prob")),
        "quality_base": num(primary.get("quality_base")),
        "quality": num(row.get("quality")),
        "head_visible": num(primary.get("head_visible")),
        "occluded": num(primary.get("occluded")),
        "exposure_correction": num(row.get("exposure_correction")),
        "exposure_subject_stops": num(row.get("exposure_subject_stops")),
        "embeddings": {
            "bioclip": _embedding(kestrel_dir, None),
            "siglip": _embedding(kestrel_dir, "siglip2-b16"),
            "siglip_frame": _embedding(kestrel_dir, "siglip2-b16-frame"),
        },
    }


def analyse_reference(work_root: Path, *, use_gpu: bool, detector: str, settings: dict,
                      cancel_event: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Analyse the reference photo once, through the normal pipeline, and collect what it did."""
    from kestrel_analyzer.pipeline import AnalysisPipeline
    folder = work_root / f"{'gpu' if use_gpu else 'cpu'}-{detector}"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REFERENCE_DIR / REFERENCE_PHOTO, folder / REFERENCE_PHOTO)
    options = dict(options_from_settings(settings), **PINNED_OPTIONS)
    options.pop("detector_name")
    callback_msgs: List[str] = []
    fatal: Dict[str, str] = {}

    def on_error(kind, exc):
        callback_msgs.append(f"{kind}: {type(exc).__name__}: {exc}")
        if kind == "fatal":
            fatal["error"] = f"{type(exc).__name__}: {exc}"

    run: Dict[str, Any] = {"device": "gpu" if use_gpu else "cpu", "detector": detector,
                           "embedded_preview": bool(settings.get("raw_use_embedded_preview", False))}
    started = time.monotonic()
    pipeline = None
    try:
        pipeline = AnalysisPipeline(use_gpu=use_gpu, detector_name=detector)
        pipeline.process_folder(
            str(folder), cancel_event=cancel_event, analyzer_name="advanced-diagnostics",
            callbacks={"on_error": on_error, "on_warning": lambda m: callback_msgs.append(f"warning: {m}")},
            raw_use_embedded_preview=run["embedded_preview"],
            stop_on_gpu_loss=use_gpu, **options)
        run["error_count"] = int(getattr(pipeline, "error_count", 0) or 0)
        run["model_seconds"] = {k: round(v, 3) for k, v in (getattr(pipeline, "stage_times", None) or {}).items()}
        run["gpu_lost"] = getattr(pipeline, "gpu_lost", None) or None
        coord = getattr(getattr(pipeline, "sn_sam", None), "coord", None)
        run["cpu_fallbacks"] = list(getattr(coord, "cpu_fallbacks", []) or []) if coord else []
    except Exception as e:  # the report records it; the next run still goes ahead
        fatal["error"] = f"{type(e).__name__}: {e}"
    finally:
        run["seconds"] = round(time.monotonic() - started, 2)
        del pipeline
        gc.collect()
    kestrel_dir = folder / ".kestrel"
    entries = _read_run_log(kestrel_dir) if kestrel_dir.is_dir() else []
    run["steps"] = _stage_timings(entries)
    run["log"] = [e for e in entries if e.get("level") in ("warning", "error", "critical")
                  or e.get("event") in ("analysis_start", "models_loaded", "analysis_complete")]
    run["messages"] = callback_msgs[:50]
    if fatal:
        run["fatal"] = fatal["error"]
    if cancel_event is not None and cancel_event.is_set():
        run["cancelled"] = True
    try:
        run["result"] = _extract_result(kestrel_dir) if kestrel_dir.is_dir() else {"rows": 0}
    except Exception as e:
        run["result"] = {"rows": 0, "error": f"{type(e).__name__}: {e}"}
    return run


# ---------------------------------------------------------------------- compare

def _iou(a, b) -> float:
    if None in a or None in b:
        return 0.0
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _cosine(a, b) -> Optional[float]:
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return round(dot / (na * nb), 4) if na and nb else None


def _grade_delta(delta: Optional[float], tol) -> str:
    if delta is None:
        return "failed"
    return "ok" if delta <= tol[0] else ("differs" if delta <= tol[1] else "failed")


def _grade_cosine(cos: Optional[float]) -> str:
    if cos is None:
        return "failed"
    return "ok" if cos >= TOL_COSINE[0] else ("differs" if cos >= TOL_COSINE[1] else "failed")


def _delta(a, b) -> Optional[float]:
    return None if a is None or b is None else round(abs(float(a) - float(b)), 4)


def _check(step: str, model: str, status: str, detail: str) -> Dict[str, str]:
    return {"step": step, "model": model, "status": status, "detail": detail}


def _compare_detections(got: List[dict], want: List[dict], threshold: float) -> Dict[str, str]:
    want = [w for w in want if (w.get("score") or 0) >= threshold]
    model = "MegaDetector"
    if not want:
        return _check("Find subjects", model, "ok" if not got else "differs",
                      f"reference finds nothing above {threshold}; this run found {len(got)}")
    if not got:
        return _check("Find subjects", model, "failed",
                      f"found no subjects; the reference finds {len(want)} "
                      f"(best score {max(w['score'] for w in want):.3f})")
    worst = "ok"
    notes = []
    for w in want:
        best = max(got, key=lambda g: _iou(g["box"], w["box"]))
        iou = _iou(best["box"], w["box"])
        d = _delta(best.get("score"), w.get("score"))
        status = "failed" if iou < 0.5 else _grade_delta(d, TOL_SCORE)
        if iou < MIN_BOX_IOU and status == "ok":
            status = "differs"
        notes.append(f"score {best.get('score')} vs {w.get('score')}, box overlap {iou:.2f}")
        worst = max(worst, status, key=("ok", "differs", "failed").index)
    if len(got) != len(want) and worst == "ok":
        worst = "differs"
    return _check("Find subjects", model, worst, f"{len(got)} found, reference {len(want)}; " + "; ".join(notes[:5]))


def compare(run: Dict[str, Any], ref: Dict[str, Any], threshold: float) -> List[Dict[str, str]]:
    """One check per pipeline step / model, each ``ok``, ``differs`` or ``failed``."""
    got = run.get("result") or {}
    if run.get("fatal") or not got.get("rows"):
        return [_check("Analyse the photo", "pipeline", "failed",
                       run.get("fatal") or got.get("error") or "the pipeline wrote no result for the photo")]
    checks = [_check("Read the photo", "LibRaw", "failed" if run.get("error_count") else "ok",
                     f"{run.get('error_count', 0)} error rows; libraw decode"
                     f"{' of the embedded preview' if run.get('embedded_preview') else ''}")]
    checks.append(_compare_detections(got.get("detections") or [], ref.get("detections") or [], threshold))
    if not got.get("detections"):
        return checks
    d = _delta(got.get("animal_score"), ref.get("animal_score"))
    checks.append(_check("Is it an animal?", "BioCLIP 2 gate", _grade_delta(d, TOL_SCORE),
                         f"animal score {got.get('animal_score')} vs {ref.get('animal_score')}"))
    emb_got, emb_ref = got.get("embeddings") or {}, ref.get("embeddings") or {}
    cos = _cosine(emb_got.get("bioclip"), emb_ref.get("bioclip"))
    status = _grade_cosine(cos)
    if got.get("species") != ref.get("species"):
        status = "failed"
    checks.append(_check("Name the species", "BioCLIP 2", status,
                         f"{got.get('species')} ({got.get('species_confidence')}) vs {ref.get('species')} "
                         f"({ref.get('species_confidence')}); embedding similarity {cos}"))
    d = _delta(got.get("exposure_subject_stops"), ref.get("exposure_subject_stops"))
    checks.append(_check("Outline the subject", "SAM-HQ", _grade_delta(d, TOL_STOPS),
                         f"subject exposure {got.get('exposure_subject_stops')} vs "
                         f"{ref.get('exposure_subject_stops')} stops (measured inside the mask)"))
    d = _delta(got.get("quality_base"), ref.get("quality_base"))
    checks.append(_check("Score sharpness", "quality model", _grade_delta(d, TOL_SCORE),
                         f"sharpness {got.get('quality_base')} vs {ref.get('quality_base')}"))
    cos = _cosine(emb_got.get("siglip"), emb_ref.get("siglip"))
    deltas = [_delta(got.get("head_visible"), ref.get("head_visible")),
              _delta(got.get("occluded"), ref.get("occluded"))]
    d = max((x for x in deltas if x is not None), default=None)
    status = max(_grade_cosine(cos), _grade_delta(d, TOL_SCORE), key=("ok", "differs", "failed").index)
    checks.append(_check("Head and occlusion", "SigLIP 2", status,
                         f"head {got.get('head_visible')} vs {ref.get('head_visible')}, occluded "
                         f"{got.get('occluded')} vs {ref.get('occluded')}; embedding similarity {cos}"))
    if emb_ref.get("siglip_frame") and emb_got.get("siglip_frame"):
        cos = _cosine(emb_got["siglip_frame"], emb_ref["siglip_frame"])
        checks.append(_check("Smart search", "SigLIP 2", _grade_cosine(cos), f"frame embedding similarity {cos}"))
    return checks


# ----------------------------------------------------------------------- report

def _plan(gpu_available: bool) -> List[tuple]:
    devices = [False, True] if gpu_available else [False]
    return [(use_gpu, det) for use_gpu in devices for det in DETECTORS]


def _scrub(obj: Any, folder: str) -> Any:
    """Replace the temporary folder (which holds the user name on most systems) everywhere."""
    text = json.dumps(obj, default=str)
    forms = set()
    for base in {folder, os.path.realpath(folder)}:
        for f in (base, base.replace("\\", "/")):
            forms.update({f, json.dumps(f)[1:-1]})
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, "<diagnostics>")
    return json.loads(text)


def run_diagnostics(settings: dict, app_version: str, *, progress: Optional[ProgressFn] = None,
                    cancel_event: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Run every planned analysis and return the full report (see the module docstring)."""
    def say(msg: str, frac: float) -> None:
        if progress:
            progress(msg, frac)

    say("Checking this computer", 0.02)
    report: Dict[str, Any] = {"format": REPORT_FORMAT, "version": REPORT_VERSION, "started_at": _now(),
                              "system": describe_system(app_version),
                              "settings": relevant_settings(settings), "runs": []}
    photo = REFERENCE_DIR / REFERENCE_PHOTO
    try:
        reference = load_reference()
        sha_ok = photo.is_file() and _sha256(photo) == reference.get("photo_sha256")
    except (OSError, ValueError) as e:
        report.update(finished_at=_now(), verdict="failed",
                      checks=[_check("Reference files", "bundle", "failed", f"{type(e).__name__}: {e}")])
        return _scrub(report, str(REFERENCE_DIR))
    report["reference"] = {"photo": REFERENCE_PHOTO, "photo_intact": sha_ok,
                           "built_with": reference.get("built_with")}
    gpu_ep = report["system"]["gpu_ep"]
    plan = _plan(gpu_ep in report["system"]["available_providers"])
    threshold = options_from_settings(settings)["detection_threshold"]
    preview = bool(settings.get("raw_use_embedded_preview", False))
    work_root = Path(tempfile.mkdtemp(prefix="kestrel_diagnostics_"))
    checks: List[Dict[str, str]] = []
    if not sha_ok:
        checks.append(_check("Reference files", "bundle", "failed",
                             "the bundled reference photo is missing or damaged; reinstall Kestrel"))
    try:
        for i, (use_gpu, det) in enumerate(plan):
            if cancel_event is not None and cancel_event.is_set():
                report["cancelled"] = True
                break
            device = "GPU" if use_gpu else "CPU"
            say(f"Analysing the reference photo on the {device} with {det}", 0.05 + 0.9 * i / len(plan))
            run = analyse_reference(work_root, use_gpu=use_gpu, detector=det, settings=settings,
                                    cancel_event=cancel_event)
            ref = (reference.get("results") or {}).get(reference_key(det, preview)) or {}
            if run.get("cancelled"):
                report["cancelled"] = True
                break
            run["checks"] = compare(run, ref, threshold)
            for c in run["checks"]:
                checks.append(dict(c, device=device, detector=det))
            if run.get("result"):
                run["result"].pop("embeddings", None)
            report["runs"].append(run)
        if not report.get("cancelled") and not any(use_gpu for use_gpu, _ in plan):
            checks.append(_check("GPU analysis", gpu_ep, "skipped",
                                 f"ONNX Runtime offers no {gpu_ep} here, so only the CPU was tested"))
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    report["checks"] = checks
    statuses = {c["status"] for c in checks}
    report["verdict"] = "failed" if "failed" in statuses else ("differs" if "differs" in statuses else "ok")
    report["finished_at"] = _now()
    say("Done", 1.0)
    return _scrub(report, str(work_root))


def report_text(report: Dict[str, Any]) -> str:
    """A plain-text version for the bug report: the summary first, then the full JSON (capped)."""
    lines = [f"=== Kestrel advanced diagnostics ({report.get('verdict', '?')}) ===",
             f"started {report.get('started_at')} finished {report.get('finished_at')}"]
    sysinfo = report.get("system") or {}
    lines.append(f"app {sysinfo.get('app_version')} | {sysinfo.get('os')} | {sysinfo.get('machine')} | "
                 f"GPU provider {sysinfo.get('gpu_ep')} | available {sysinfo.get('available_providers')}")
    for c in report.get("checks") or []:
        where = f"{c.get('device', '')} {c.get('detector', '')}".strip()
        lines.append(f"[{str(c.get('status')).upper():7}] {where:22} {c.get('step')} ({c.get('model')}): {c.get('detail')}")
    for run in report.get("runs") or []:
        steps = ", ".join(f"{s.get('stage') or s.get('event')} {s.get('seconds', '?')}s" for s in run.get("steps") or [])
        models = ", ".join(f"{k} {v}s" for k, v in (run.get("model_seconds") or {}).items())
        lines.append(f"-- {run['device']} {run['detector']}: {run.get('seconds')}s; steps: {steps}; models: {models}")
    lines.append("--- full report (JSON) ---")
    text = "\n".join(lines) + "\n"
    body = json.dumps(report, indent=1, default=str)
    room = MAX_REPORT_TEXT_CHARS - len(text)
    if len(body) > room:
        body = body[: max(0, room - 40)] + "\n... (report truncated)"
    return text + body + "\n=== end of advanced diagnostics ===\n"
