"""The effective ``quality`` of a folder's crops: the v5 score plus the influence settings.

Every crop analysed by pipeline 4 stores its raw quality v5 score (``quality_v5``, 0-1, see
``ml/quality_v5.py``). ``quality`` (in the CSV and in each ``crops_json`` entry) is that score
after the head-visibility and occlusion influence (``quality_adjust.py``), so every existing
reader -- ratings, Cull mode, the scene grid, XMP export, the Perch uploader -- works unchanged.

When the influence settings change, :func:`apply_influence` rewrites ``quality`` and each crop's
``rating`` from the stored scores; nothing is re-analysed. It runs lazily, when a folder's CSV is
read by the app (``Api.read_kestrel_csv``) and its ``kestrel_metadata.json`` records other
influence settings. Folders analysed before pipeline 4 have no ``quality_v5`` scores, so the
rewrite leaves them alone until they are upgraded (``upgrade.py``) or analysed again.
"""

from __future__ import annotations

import json
import math
import os
from typing import Optional, Tuple

from . import quality_adjust
from .ml.quality_v5 import COLUMN


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return f


def base_score(src: dict) -> Optional[float]:
    """The stored v5 score of a crop or row dict, or None when it has none."""
    return _num(src.get(COLUMN)) if isinstance(src, dict) else None


def _persisted_settings() -> dict:
    try:
        from ..settings_utils import load_persisted_settings  # type: ignore
    except (ImportError, ValueError):
        try:
            from settings_utils import load_persisted_settings  # type: ignore
        except ImportError:
            return {}
    try:
        return load_persisted_settings() or {}
    except Exception:  # settings I/O must never break reading a folder
        return {}


def settings_adjust_levels() -> Tuple[str, str]:
    """``(head, occlusion)`` influence levels from the persisted settings."""
    return quality_adjust.levels_from_settings(_persisted_settings())


def _folder_metadata(kestrel_dir: str) -> dict:
    from .config import METADATA_FILENAME
    try:
        with open(os.path.join(kestrel_dir, METADATA_FILENAME), encoding="utf-8") as f:
            meta = json.load(f)
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def adjust_metadata(levels: Tuple[str, str]) -> Optional[dict]:
    try:
        version = quality_adjust.shared_probes().version
    except (OSError, ValueError, KeyError):
        return None
    return quality_adjust.metadata_value(levels[0], levels[1], version)


def needs_apply(kestrel_dir: str, levels: Optional[Tuple[str, str]] = None) -> bool:
    """True when the folder holds v5 scores and its effective scores were written for other
    influence settings, or some crops have not had the influence applied yet (rows merged in
    after the last rewrite, e.g. Cloud Compute results)."""
    from .config import DATABASE_NAME
    db = os.path.join(kestrel_dir, DATABASE_NAME)
    if not os.path.isfile(db):
        return False
    try:
        from .database import read_database_text
        text = read_database_text(db)
    except Exception:  # unreadable CSV: leave it for the normal read path to report
        return False
    if COLUMN not in text.split("\n", 1)[0]:
        return False  # not analysed by pipeline 4 yet: nothing to rewrite from
    want = adjust_metadata(levels or settings_adjust_levels())
    if want is None:
        return False
    if _folder_metadata(kestrel_dir).get(quality_adjust.METADATA_KEY) != want:
        return True
    # Every crop with a v5 score gets a head_visible key (null when it has no embedding);
    # the header names the column once.
    return text.count(quality_adjust.HEAD_KEY) < text.count(COLUMN) - 1


def _rewrite_crops(crops_json, thresholds, filename: str = "",
                   probs: Optional[dict] = None, levels: Tuple[str, str] = ("none", "none")) -> str:
    """Per-crop ``quality``/``rating`` from each crop's stored v5 score, with the influence
    ``levels`` applied (``probs`` from :func:`quality_adjust.folder_probabilities`)."""
    from .ratings import quality_to_rating
    try:
        crops = json.loads(crops_json) if isinstance(crops_json, str) and crops_json else []
    except ValueError:
        return crops_json
    if not isinstance(crops, list) or not crops:
        return crops_json
    changed = False
    for i, c in enumerate(crops):
        base = base_score(c)
        if base is None:
            continue
        ph, po = (probs or {}).get((filename, i), (None, None))
        q = quality_adjust.adjust(base, ph, po, *levels)
        c[quality_adjust.BASE_KEY] = base
        c[quality_adjust.HEAD_KEY] = ph
        c[quality_adjust.OCCLUSION_KEY] = po
        c["quality"] = q
        c["rating"] = int(quality_to_rating(q, thresholds)) if q >= 0 else 0
        changed = True
    return json.dumps(crops) if changed else crops_json


def _primary_index(v) -> int:
    try:
        i = int(float(v))
    except (TypeError, ValueError):
        return 0
    return i if i >= 0 else 0


def thresholds_from_settings():
    from .ratings import resolve_thresholds
    sett = _persisted_settings()
    return resolve_thresholds(sett.get("rating_profile", "balanced"), sett.get("rating_thresholds_custom"))


def apply_influence(kestrel_dir: str, thresholds=None, log_path: Optional[str] = None,
                    levels: Optional[Tuple[str, str]] = None) -> bool:
    """Rewrite the folder's effective ``quality`` for the influence ``levels`` (``(head,
    occlusion)``, default: the settings). Returns True if written.

    Idempotent; writes the CSV atomically through ``save_database`` (which re-merges the UI's
    ``culled`` columns) and records the levels in the metadata. Never touches
    ``kestrel_scenedata.json`` (manual ratings, tags, scene names live there). The primary crop
    is never re-pointed: the user may have promoted a crop by hand.
    """
    from .config import DATABASE_NAME, METADATA_FILENAME
    from .database import read_database_csv, save_database, write_json_atomic
    from .logging_utils import log_warning

    db_path = os.path.join(kestrel_dir, DATABASE_NAME)
    if not os.path.isfile(db_path):
        return False
    df = read_database_csv(db_path)
    if df.empty or COLUMN not in df.columns:
        return False
    thresholds = thresholds if thresholds is not None else thresholds_from_settings()
    levels = levels or settings_adjust_levels()
    try:
        probs = quality_adjust.folder_probabilities(kestrel_dir)
    except (OSError, ValueError, KeyError) as e:
        probs = {}
        if log_path:
            log_warning(log_path, f"quality influence probes unavailable: {e}", stage="quality_model")
    n = len(df)
    old_q = df["quality"].tolist() if "quality" in df.columns else [-1.0] * n
    names = df["filename"].astype(str).tolist() if "filename" in df.columns else [""] * n
    prim = df["primary_crop_index"].tolist() if "primary_crop_index" in df.columns else [0] * n
    new_q = []
    for qv, qo, fn, pi in zip(df[COLUMN].tolist(), old_q, names, prim):
        base = _num(qv)
        if base is None:
            new_q.append(qo)
        else:
            ph, po = probs.get((fn, _primary_index(pi)), (None, None))
            new_q.append(quality_adjust.adjust(base, ph, po, *levels))
    df["quality"] = new_q
    if "crops_json" in df.columns:
        df["crops_json"] = [_rewrite_crops(cj, thresholds, fn, probs, levels)
                            for cj, fn in zip(df["crops_json"].tolist(), names)]
    save_database(df, db_path)
    meta_path = os.path.join(kestrel_dir, METADATA_FILENAME)
    try:
        meta = _folder_metadata(kestrel_dir)
        adj = adjust_metadata(levels)
        if adj is not None:
            meta[quality_adjust.METADATA_KEY] = adj
        write_json_atomic(meta_path, meta, indent=2)
    except OSError as e:
        if log_path:
            log_warning(log_path, f"quality influence metadata write failed: {e}", stage="quality_model")
    return True
