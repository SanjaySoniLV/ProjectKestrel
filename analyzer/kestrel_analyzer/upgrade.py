"""Fast upgrade of an already-analysed folder to the current pipeline (4), from its saved crops.

No RAW decode and no re-detection on the full frame: everything comes from ``.kestrel/``.

* **Pipeline 3 -> 4.** Each subject crop JPEG (``crop/<base>_crop_<i>.jpg``, the 1024 px square
  crop the quality model sees) gets a fresh mask -- MegaDetector on the crop, then SAM-HQ with
  that box -- and is scored by the quality model (stored as ``quality_v5``). The influence settings are then
  applied as for a new analysis. The original mask came from the full-resolution frame and the
  crop is a re-compressed JPEG, so these scores are close to, not identical with, a fresh
  analysis; the folder's metadata records the upgrade (``fast_upgrade``) and the app says so.
* **Pipeline 2 -> 4** adds what pipeline 3 added first: each crop -> BioCLIP 2 embedding ->
  bird species/family re-ID (geofenced to the folder's regions), bird vs wildlife routing, and
  the false-positive gate, which may only **flag** a crop (``gate_flagged``) -- an upgrade never
  deletes a detection; the crop and the export JPEG (the downscaled whole frame) -> SigLIP 2
  embeddings for smart search and the head/occlusion probes.

What it never touches: ``kestrel_scenedata.json`` (scene membership, names, approve status,
manual star ratings in ``image_ratings``, user tags), the ``culled`` / ``culled_origin``
columns (``save_database`` re-merges them from disk), XMP sidecars, the primary-crop choice,
and the species/family of any image whose scene has user-edited or finalized tags.

Eligibility (``eligibility``): the folder must have been analysed by pipeline >= 2.0.0 -- the
first version that wrote MegaDetector + SAM-HQ square subject crops plus downscaled export
frames (``config.MIN_UPGRADABLE_VERSION``) -- and those JPEGs must still be on disk. Older
folders (1.x: Mask R-CNN-era or no ``crops_json``) need a re-analysis.

Crash safety / idempotency: the CSV is backed up once (``OLD_kestrel_database_pre-v4_<ts>.csv``),
rows are rewritten in memory and saved atomically every ``SAVE_EVERY`` images and at the end;
embeddings are append-only sidecar writes. A cancelled or crashed run leaves a consistent
partial upgrade that the next run completes (rows with a quality score and both embeddings are
skipped).
"""

from __future__ import annotations

import json
import os
import shutil
import threading
from typing import Callable, Dict, Optional

import numpy as np

from .config import (
    DATABASE_NAME,
    METADATA_FILENAME,
    MIN_UPGRADABLE_VERSION,
    PIPELINE_MAJOR,
)
from . import quality_model as quality_model_mod
from .ml.quality import COLUMN as V5_COLUMN, MODEL_ID as V5_MODEL_ID
from .pipeline_version import folder_pipeline_major, folder_pipeline_version

SAVE_EVERY = 25
BACKUP_PREFIX = "OLD_kestrel_database_pre-v4_"
# Margin (fraction of the crop's side) of the SAM box when MegaDetector finds no animal in a crop.
_FALLBACK_MARGIN = 0.05


def _parse_version(v) -> Optional[tuple]:
    try:
        parts = [int(p) for p in str(v or "").strip().lstrip("v").split(".")[:3]]
    except ValueError:
        return None
    if not parts:
        return None
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _read_meta(kestrel_dir: str) -> dict:
    try:
        with open(os.path.join(kestrel_dir, METADATA_FILENAME), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def eligibility(kestrel_dir: str) -> dict:
    """``{status, reason, version, pipeline_major, rows, missing}``.

    ``status``: ``"not_analyzed"`` | ``"current"`` (current pipeline, fully indexed)
    | ``"upgradable"`` | ``"reanalyze"`` (too old or crops missing).
    """
    from . import smart_search
    out = {"status": "not_analyzed", "reason": "", "version": "", "pipeline_major": 0,
           "rows": 0, "missing": 0}
    if not os.path.isfile(os.path.join(kestrel_dir, DATABASE_NAME)):
        return out
    meta = _read_meta(kestrel_dir)
    major = folder_pipeline_major(meta)
    created = folder_pipeline_version(meta)
    out.update(version=created, pipeline_major=major)
    rows = smart_search.read_folder_rows(kestrel_dir)
    out["rows"] = len(rows.analysed)
    cov = smart_search.coverage(kestrel_dir, None)
    missing = max(0, cov["indexable_images"] - cov["indexed_images"])
    missing = max(missing, cov["frame_indexable_images"] - cov["frame_indexed_images"])
    out["missing"] = int(missing)
    if major >= PIPELINE_MAJOR and missing == 0:
        out.update(status="current", reason=f"Analyzed with analysis version {PIPELINE_MAJOR}.0")
        return out
    ver = _parse_version(created)
    if major < PIPELINE_MAJOR and (ver is None or ver < MIN_UPGRADABLE_VERSION):
        out.update(status="reanalyze",
                   reason=f"Analyzed with analysis version {created or 'unknown'}, which is too old to upgrade. "
                          f"Analyze it again (upgrading needs version "
                          f"{'.'.join(map(str, MIN_UPGRADABLE_VERSION))} or newer).")
        return out
    # Crops / exports must still be on disk for (most of) the folder.
    checked = present = 0
    for fn in sorted(rows.analysed)[:200]:
        for crop in rows.crops.get(fn, [])[:1]:
            checked += 1
            if smart_search.resolve_crop_file(kestrel_dir, fn, crop):
                present += 1
    if checked and present < checked * 0.5:
        out.update(status="reanalyze", reason="Most of the saved bird crops are missing. Analyze the folder again.")
        return out
    out.update(status="upgradable",
               reason=f"Can be upgraded to analysis version {PIPELINE_MAJOR}.0 from its saved bird crops, "
                      "without analyzing again.")
    return out


def _scene_locks(kestrel_dir: str, rows) -> set:
    """Filenames whose species/family must not change: their scene has user-edited or finalized tags."""
    from . import smart_search
    tags = smart_search.read_scene_tags(kestrel_dir)
    locked = set()
    for fn in rows.analysed:
        sid = tags.scene_of.get(fn, rows.scene_of.get(fn, fn))
        if tags.finalized.get(sid) or tags.user_species.get(sid) or tags.user_families.get(sid):
            locked.add(fn)
    return locked


def _det_idx(c: dict) -> int:
    try:
        return int(c.get("detection_index", -1))
    except (TypeError, ValueError):
        return -1


def _json_list(raw) -> list:
    try:
        v = json.loads(raw) if isinstance(raw, str) and raw else (raw if isinstance(raw, list) else [])
        return v if isinstance(v, list) else []
    except ValueError:
        return []


def fast_mask(models, crop_rgb: np.ndarray) -> np.ndarray:
    """A bird mask for a saved square crop: MegaDetector's best animal box on the crop, then
    SAM-HQ with that box. The crop was centred on the bird, so with no detection a box over
    most of the crop stands in. Returns a uint8 0/1 mask the size of the crop."""
    from PIL import Image
    from .ml.speciesnet_sam_hq import _clip_xyxy, _md_bbox_to_pixel_box
    sam = models.sn_sam
    sam.ensure_loaded()
    h, w = crop_rgb.shape[:2]
    det = sam.detector.predict("crop", sam.detector.preprocess(Image.fromarray(crop_rgb)))
    animals = [d for d in det.get("detections", []) or [] if str(d.get("label", "")) == "animal"]
    if animals:
        best = max(animals, key=lambda d: float(d.get("conf", 0.0)))
        box = _clip_xyxy(*_md_bbox_to_pixel_box(best.get("bbox", [0, 0, 1, 1]), w, h), w, h)
    else:
        mx, my = int(w * _FALLBACK_MARGIN), int(h * _FALLBACK_MARGIN)
        box = (mx, my, w - mx, h - my)
    emb, interm, resized_hw, original_hw = sam.predictor.encode(crop_rgb)
    mask, _iou = sam.predictor.decode_box(emb, interm, box, resized_hw, original_hw)
    return np.asarray(mask, dtype=np.uint8)


def _score_crop(models, run, crop_rgb: np.ndarray) -> float:
    """Quality score for a saved crop (0-1, or -1 when it can't be scored)."""
    def _score():
        return float(models.quality_clf.classify(crop_rgb, fast_mask(models, crop_rgb)))
    q = run(_score)
    return round(q, 6) if q >= 0 else -1.0


def _num_or_none(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


class _V3Steps:
    """What pipeline 3 added to a pipeline-2 row: species re-ID, the false-positive gate and the
    BioCLIP/SigLIP crop embeddings. Rows that already have both embeddings skip it."""

    def __init__(self, models, kestrel_dir, settings, regions, locked, stats, run):
        from .ml.animal_gate import threshold_for
        self.models, self.locked, self.stats, self.run = models, locked, stats, run
        self.clf = models.species_clf
        self.clf.set_regions(regions)
        self.wildlife_enabled = bool(settings.get("wildlife_enabled", False))
        self.species_enabled = bool(settings.get("species_detection_enabled", True))
        try:
            det_threshold = float(settings.get("detection_threshold", 0.25))
        except (TypeError, ValueError):
            det_threshold = 0.25
        self.gate_threshold = threshold_for(det_threshold, getattr(models.animal_gate, "method", None))

    def crop(self, fn: str, c: dict, img: np.ndarray):
        """Update ``c`` in place; returns ``(bioclip, siglip)`` embeddings."""
        emb = self.run(lambda: self.clf.embed(img)[0])
        if self.models.animal_gate is not None:
            score = float(self.models.animal_gate.animal_score(emb))
            c["animal_score"] = round(score, 4)
            flagged = score < self.gate_threshold
            c["gate_flagged"] = bool(flagged)
            self.stats["flagged"] += int(flagged)
        route = self.clf.route(emb)
        c["bird_prob"] = round(float(route["bird_prob"]), 4)
        if fn not in self.locked:
            self._label(c, emb, route)
        sig = self.run(lambda: self.models.siglip_img.embed(img)[0])
        return emb, sig

    def _label(self, c: dict, emb, route) -> None:
        if route["route"] == "wildlife" and self.wildlife_enabled:
            c.update(subject="wildlife", species=route["wildlife_label"] or "Unknown",
                     species_confidence=float(route["wildlife_confidence"]), family="N/A",
                     family_confidence=0.0, wildlife_scientific=route["wildlife_scientific"],
                     wildlife_family=route["wildlife_family"], wildlife_class=route["wildlife_class"])
            return
        c["subject"] = "bird"
        if self.species_enabled:
            res = self.clf.classify_embedding(emb)
            labels, scores = res["top_species_labels"], res["top_species_scores"]
            fams, fscores = res["top_family_labels"], res["top_family_scores"]
            c["species"] = str(labels[0]) if len(labels) else "Unknown"
            c["species_confidence"] = float(scores[0]) if len(scores) else 0.0
            c["family"] = str(fams[0]) if len(fams) else "Unknown"
            c["family_confidence"] = float(fscores[0]) if len(fscores) else 0.0


def _write_row(df, ix, crops: list, species_changed: bool) -> None:
    """Copy the primary crop's results onto the CSV row (the primary choice itself is kept)."""
    subjects = [c for c in crops if isinstance(c, dict) and _det_idx(c) >= 0]
    if not subjects:
        return
    df.at[ix, "crops_json"] = json.dumps(crops)
    try:
        p = int(float(df.at[ix, "primary_crop_index"]))
    except (TypeError, ValueError):
        p = 0
    p = max(0, min(len(crops) - 1, p))
    prim = crops[p] if isinstance(crops[p], dict) else subjects[0]
    df.at[ix, V5_COLUMN] = prim.get(V5_COLUMN, -1.0)
    df.at[ix, "quality"] = prim.get("quality", df.at[ix, "quality"])
    if species_changed:
        for col in ("species", "species_confidence", "family", "family_confidence"):
            if col in prim:
                df.at[ix, col] = prim[col]
        all_crops = [c for c in crops if isinstance(c, dict)]
        df.at[ix, "secondary_species_list"] = json.dumps([str(c.get("species", "Unknown")) for c in all_crops])
        df.at[ix, "secondary_species_scores"] = json.dumps([float(c.get("species_confidence", 0.0)) for c in all_crops])
        df.at[ix, "secondary_family_list"] = json.dumps([str(c.get("family", "Unknown")) for c in all_crops])
        df.at[ix, "secondary_family_scores"] = json.dumps([float(c.get("family_confidence", 0.0)) for c in all_crops])


def _backup_once(kestrel_dir: str, db_path: str) -> str:
    from .logging_utils import utc_now_naive
    backup = os.path.join(kestrel_dir, f"{BACKUP_PREFIX}{utc_now_naive().strftime('%Y%m%d_%H%M%S')}.csv")
    try:
        if any(n.startswith(BACKUP_PREFIX) for n in os.listdir(kestrel_dir)):
            return ""
        shutil.copy2(db_path, backup)
        return os.path.basename(backup)
    except OSError as e:
        raise RuntimeError(f"could not back up the database before upgrading: {e}") from e


def _stamp_upgraded(kestrel_dir: str, meta: dict, settings: dict, models, from_version: str, from_major: int) -> None:
    from .logging_utils import utc_now_naive
    from .ml import siglip
    from .ml.animal_gate import GATE_METHOD
    from .ml.bioclip_species import MODEL_ID as SPECIES_MODEL_ID
    from .pipeline_version import read_app_version, stamp_pipeline
    stamp_pipeline(meta)
    meta.pop("quality_model", None)
    meta["fast_upgrade"] = {
        "from_pipeline_version": from_version,
        "from_pipeline_major": int(from_major),
        "utc": utc_now_naive().isoformat() + "Z",
        # Quality was scored on the saved crops with a mask made from the crop, not the frame.
        "quality_source": "saved_crops",
    }
    app_version = read_app_version()
    if app_version:
        meta["app_version"] = app_version
    meta["models"] = {
        "detector": str(settings.get("detector_name", "") or ""),
        "species": SPECIES_MODEL_ID,
        "siglip": siglip.MODEL_ID,
        "quality": V5_MODEL_ID,
        "animal_gate": GATE_METHOD if models.animal_gate is not None else None,
    }


def upgrade_folder(
    kestrel_dir: str,
    models,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    log_path: Optional[str] = None,
    only_missing: bool = True,
) -> dict:
    """Upgrade ``kestrel_dir`` in place. ``models`` is a loaded ``AnalysisPipeline``
    (``species_clf``, ``siglip_img``, ``animal_gate``, ``sn_sam``, ``quality_clf``).

    Returns ``{upgraded, skipped, failed, flagged, total, canceled, stopped, backup}``.
    """
    from . import embedding_store, smart_search
    from .database import ensure_columns, read_database_csv, save_database, write_json_atomic
    from .ml import siglip
    from .ml.bioclip_species import MODEL_ID as SPECIES_MODEL_ID
    from .ratings import quality_to_rating
    from .logging_utils import log_event, log_warning

    if models.species_clf is None or models.siglip_img is None or models.quality_clf is None or models.sn_sam is None:
        raise RuntimeError("upgrade needs the detector, SAM-HQ, BioCLIP, SigLIP and the quality model")

    def _warn(msg: str) -> None:
        if log_path:  # headless callers (tests, scripts) may pass no log
            log_warning(log_path, msg, stage="upgrade")

    meta = _read_meta(kestrel_dir)
    from_version, from_major = folder_pipeline_version(meta), folder_pipeline_major(meta)
    settings = meta.get("analysis_settings") if isinstance(meta.get("analysis_settings"), dict) else {}
    regions = meta.get("species_regions") or settings.get("species_regions") or ["NA"]
    thresholds = quality_model_mod.thresholds_from_settings()
    run = getattr(models.sn_sam, "run_with_resilience", None) or (lambda fn: fn())

    db_path = os.path.join(kestrel_dir, DATABASE_NAME)
    df = ensure_columns(read_database_csv(db_path))
    rows = smart_search.read_folder_rows(kestrel_dir)
    stats = {"upgraded": 0, "skipped": 0, "failed": 0, "flagged": 0, "total": 0,
             "canceled": False, "stopped": False, "backup": ""}
    v3 = _V3Steps(models, kestrel_dir, settings, regions, _scene_locks(kestrel_dir, rows), stats, run)

    bio_store = embedding_store.EmbeddingStore(kestrel_dir, model=SPECIES_MODEL_ID, log_path=log_path)
    crop_store = siglip.open_store(kestrel_dir, slot=siglip.MODEL_ID, log_path=log_path)
    frame_store = siglip.open_store(kestrel_dir, slot=siglip.FRAME_SLOT, log_path=log_path)

    def _done(i: int) -> bool:
        fn = str(df.at[df.index[i], "filename"])
        if fn not in rows.analysed:
            return True
        if not frame_store.has(fn):
            return False
        if not rows.crops.get(fn, []):
            return True
        return crop_store.has(fn) and _num_or_none(df.at[df.index[i], V5_COLUMN]) is not None

    todo = [i for i in range(len(df)) if not (only_missing and _done(i))]
    total = stats["total"] = len(todo)
    if progress_cb:
        progress_cb(0, total, "")
    if total:
        stats["backup"] = _backup_once(kestrel_dir, db_path)

    for n_done, i in enumerate(todo):
        if cancel_event is not None and cancel_event.is_set():
            stats["canceled"] = True
            break
        if should_stop is not None and should_stop():
            stats["stopped"] = True
            break
        ix = df.index[i]
        fn = str(df.at[ix, "filename"])
        try:
            if not frame_store.has(fn):
                exp = smart_search.resolve_export_file(kestrel_dir, fn, str(df.at[ix, "export_path"] or ""))
                if exp is not None:
                    fe = run(lambda _p=exp: models.siglip_img.embed(smart_search.load_rgb(_p))[0])
                    frame_store.put(fn, {0: fe})
            crops = _json_list(df.at[ix, "crops_json"])
            needs_v3 = not (crop_store.has(fn) and bio_store.has(fn))
            bio_vecs: Dict[int, np.ndarray] = {}
            sig_vecs: Dict[int, np.ndarray] = {}
            for c in crops:
                if not isinstance(c, dict) or _det_idx(c) < 0:
                    continue
                try:
                    ci = int(c.get("crop_index"))
                except (TypeError, ValueError):
                    continue
                path = smart_search.resolve_crop_file(kestrel_dir, fn, c)
                if path is None:
                    continue
                img = smart_search.load_rgb(path)
                if needs_v3:
                    bio_vecs[ci], sig_vecs[ci] = v3.crop(fn, c, img)
                q = _score_crop(models, run, img)
                c[V5_COLUMN] = q
                c["quality"] = q
                c["rating"] = int(quality_to_rating(q, thresholds)) if q >= 0 else 0
            if bio_vecs:
                bio_store.put(fn, bio_vecs)
            if sig_vecs:
                crop_store.put(fn, sig_vecs)
            _write_row(df, ix, crops, species_changed=needs_v3 and fn not in v3.locked)
            stats["upgraded"] += 1
        except Exception as e:  # one bad image must not stop the upgrade; the next run retries it
            stats["failed"] += 1
            if stats["failed"] <= 5:
                _warn(f"[upgrade] {fn}: {type(e).__name__}: {e}")
        if (n_done + 1) % SAVE_EVERY == 0:
            save_database(df, db_path)
        if progress_cb:
            progress_cb(n_done + 1, total, fn)

    save_database(df, db_path)
    for st in (bio_store, crop_store, frame_store):
        st.compact(df["filename"].astype(str).tolist())
    stale = os.path.join(kestrel_dir, embedding_store.EMBEDDINGS_DIRNAME, "clip-b16")
    if os.path.isdir(stale):
        shutil.rmtree(stale, ignore_errors=True)
    # Head-visibility and occlusion influence, from the SigLIP embeddings now on disk.
    quality_model_mod.apply_influence(kestrel_dir, thresholds, log_path)

    complete = not stats["canceled"] and not stats["stopped"] and stats["failed"] == 0
    meta = _read_meta(kestrel_dir)
    meta["schema_version"] = max(4, int(meta.get("schema_version") or 0))
    if complete:
        _stamp_upgraded(kestrel_dir, meta, settings, models, from_version, from_major)
    write_json_atomic(os.path.join(kestrel_dir, METADATA_FILENAME), meta, indent=2)
    if complete:
        try:  # bird numbers for primary-subject focus (needs the embeddings just written)
            from . import primary_subject
            primary_subject.ensure_links(kestrel_dir)
        except Exception as e:  # optional extra; the upgrade itself succeeded
            _warn(f"[upgrade] primary-subject links skipped: {e}")
    if log_path:
        use_gpu = bool(getattr(models, "use_gpu", False))
        enhanced = None
        if use_gpu:
            try:
                from .ml import enhanced_gpu
                enhanced = enhanced_gpu.mode_summary()
            except Exception as e:  # the upgrade already finished; the summary is diagnostic
                _warn(f"[upgrade] enhanced GPU summary skipped: {type(e).__name__}: {e}")
        try:
            log_event(log_path, {
                "level": "info", "event": "upgrade", "to_pipeline_major": PIPELINE_MAJOR,
                "use_gpu": use_gpu, "enhanced_gpu": enhanced, **stats,
            })
        except OSError as e:  # logging must never fail the upgrade
            _warn(f"[upgrade] log_event failed: {e}")
    return stats
