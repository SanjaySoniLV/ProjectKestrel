"""Which quality scorer the ``quality`` column holds (pipeline 3.0.0).

Since 3.0.0 every crop is scored twice and both raw 0-1 scores are stored:

* ``quality_siglip`` -- zero-shot SigLIP 2 sharpness (optional; ``ml/siglip.py``)
* ``quality_legacy`` -- the original quality CNN (``models/quality.onnx``).
* ``quality_v5`` -- the default: a ConvNeXt on the RGB crop plus its mask at
  1024x1024 (``quality_candidates.py``), trained on the quality-feedback data.
  Folders analysed before it shipped have no ``quality_v5`` column and fall
  back to the legacy score.

``quality`` (in the CSV and in each ``crops_json`` entry) stays *the
effective score*, so every existing reader -- ratings, culling assistant,
scene grid, XMP export, Perch uploader -- works unchanged. The
``quality_model`` setting picks which stored score is effective; switching is
free because nothing is re-analysed: :func:`apply_quality_model` rewrites the
``quality`` column and each crop's ``quality``/``rating`` from the stored
scores (the primary crop itself is never re-pointed: it may be a manual pick).

When to rewrite: lazily, when a folder's CSV is read by the app
(``Api.read_kestrel_csv``) and its ``kestrel_metadata.json`` records a
different ``quality_model`` than the setting. The settings UI reloads the
open folders after a switch, so open folders update immediately and every
other folder updates the next time it is opened. Folders analysed before
3.0.0 have no ``quality_siglip`` scores until upgraded; for them the rewrite
is a no-op (the legacy score is the only one).

The same rewrite applies the head-visibility and occlusion influence settings
(``quality_adjust.py``) on top of the selected score, and records them in the
metadata so a change to either setting also triggers it.
"""

from __future__ import annotations

import json
import math
import os
from typing import Optional, Tuple

from . import quality_adjust

from .quality_candidates import CANDIDATES, COLUMNS as CANDIDATE_COLUMNS, column_for

# The RGB + mask models (quality_candidates.py) are selectable too; each falls back to the legacy
# score where its own column is missing (folders analysed before the model shipped).
QUALITY_MODELS = ("siglip", "legacy") + tuple(CANDIDATES)
DEFAULT_QUALITY_MODEL = "v5"
METADATA_KEY = "quality_model"


def resolve(value) -> str:
    v = str(value or "").strip().lower()
    return v if v in QUALITY_MODELS else DEFAULT_QUALITY_MODEL


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return f


def effective(q_siglip, q_legacy, model: str, candidates=None) -> float:
    """The score ``model`` selects, falling back to the other scorers when the
    chosen one is missing (``-1`` / blank), else ``-1`` (unrated).

    ``candidates`` maps candidate columns (``quality_<id>``) to scores; a
    candidate model falls back to legacy, then SigLIP."""
    s, l = _num(q_siglip), _num(q_legacy)
    model = resolve(model)
    col = column_for(model)
    order = (s, l) if model == "siglip" else (l, s)
    if col:
        order = (_num((candidates or {}).get(col)),) + order
    for v in order:
        if v is not None:
            return float(v)
    return -1.0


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


def settings_quality_model() -> str:
    return resolve(_persisted_settings().get("quality_model"))


def settings_choice(settings: dict) -> Tuple[str, Tuple[str, str]]:
    """``(model, (head, occlusion))`` from a settings dict."""
    return resolve(settings.get("quality_model")), quality_adjust.levels_from_settings(settings)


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


def folder_quality_model(kestrel_dir: str) -> Optional[str]:
    v = _folder_metadata(kestrel_dir).get(METADATA_KEY)
    return resolve(v) if v else None


def _adjust_metadata(levels: Tuple[str, str]) -> Optional[dict]:
    try:
        version = quality_adjust.shared_probes().version
    except (OSError, ValueError, KeyError):
        return None
    return quality_adjust.metadata_value(levels[0], levels[1], version)


def needs_apply(kestrel_dir: str, model: str, levels: Optional[Tuple[str, str]] = None) -> bool:
    """True when the folder holds both scorers' columns and its effective
    scores were written for another model or other influence settings, or
    some crops have not had the influence applied yet (rows merged in after
    the last rewrite, e.g. Cloud Compute results)."""
    from .config import DATABASE_NAME
    db = os.path.join(kestrel_dir, DATABASE_NAME)
    if not os.path.isfile(db):
        return False
    try:
        from .database import read_database_text
        text = read_database_text(db)
    except Exception:  # unreadable CSV: leave it for the normal read path to report
        return False
    if "quality_siglip" not in text.split("\n", 1)[0]:
        # Pre-3.0 folder: its `quality` IS the legacy score, and it has no
        # embeddings for the influence probes either.
        return False
    meta = _folder_metadata(kestrel_dir)
    cur = resolve(meta.get(METADATA_KEY)) if meta.get(METADATA_KEY) else "legacy"
    if cur != resolve(model):
        return True
    want = _adjust_metadata(levels or settings_adjust_levels())
    if want is None:
        return False
    if meta.get(quality_adjust.METADATA_KEY) != want:
        return True
    # Every crop with a stored scorer output gets a head_visible key (null when
    # it has no embedding); the header names quality_siglip once.
    return text.count(quality_adjust.HEAD_KEY) < text.count("quality_siglip") - 1


def _rewrite_crops(crops_json, model: str, thresholds, filename: str = "",
                   probs: Optional[dict] = None, levels: Tuple[str, str] = ("none", "none")) -> str:
    """Per-crop ``quality``/``rating`` from each crop's stored scorer outputs,
    with the influence ``levels`` applied (``probs`` from
    :func:`quality_adjust.folder_probabilities`)."""
    from .ratings import quality_to_rating
    try:
        crops = json.loads(crops_json) if isinstance(crops_json, str) and crops_json else []
    except ValueError:
        return crops_json
    if not isinstance(crops, list) or not crops:
        return crops_json
    changed = False
    for i, c in enumerate(crops):
        if not isinstance(c, dict):
            continue
        cand = {k: c.get(k) for k in CANDIDATE_COLUMNS if k in c}
        if (_num(c.get("quality_siglip")) is None and _num(c.get("quality_legacy")) is None
                and not any(_num(v) is not None for v in cand.values())):
            continue
        base = effective(c.get("quality_siglip"), c.get("quality_legacy"), model, cand)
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


def apply_quality_model(kestrel_dir: str, model: str, thresholds=None, log_path: Optional[str] = None,
                        levels: Optional[Tuple[str, str]] = None) -> bool:
    """Rewrite the folder's effective ``quality`` for ``model`` and the influence
    ``levels`` (``(head, occlusion)``, default: the settings). Returns True if written.

    Idempotent; writes the CSV atomically through ``save_database`` (which
    re-merges the UI's ``culled`` columns) and records ``quality_model`` in
    the metadata. Never touches ``kestrel_scenedata.json`` (manual ratings,
    tags, scene names live there).
    """
    from .config import DATABASE_NAME, METADATA_FILENAME
    from .database import read_database_csv, save_database, write_json_atomic

    model = resolve(model)
    db_path = os.path.join(kestrel_dir, DATABASE_NAME)
    if not os.path.isfile(db_path):
        return False
    df = read_database_csv(db_path)
    if df.empty or not any(c in df.columns for c in ("quality_siglip",) + CANDIDATE_COLUMNS):
        return False
    if "quality_siglip" not in df.columns:
        df["quality_siglip"] = -1.0
    if thresholds is None:
        from .ratings import resolve_thresholds
        sett = _persisted_settings()
        thresholds = resolve_thresholds(sett.get("rating_profile", "balanced"),
                                        sett.get("rating_thresholds_custom"))
    # The primary crop is NOT re-pointed: the user may have promoted a crop by
    # hand (the CSV does not record that), so only the scores change. The
    # row's effective quality follows its own stored scorer columns.
    levels = levels or settings_adjust_levels()
    try:
        probs = quality_adjust.folder_probabilities(kestrel_dir)
    except (OSError, ValueError, KeyError) as e:
        probs = {}
        if log_path:
            from .logging_utils import log_warning
            log_warning(log_path, f"quality influence probes unavailable: {e}", stage="quality_model")
    n = len(df)
    legacy_col = df["quality_legacy"].tolist() if "quality_legacy" in df.columns else [None] * n
    old_q = df["quality"].tolist() if "quality" in df.columns else [-1.0] * n
    names = df["filename"].astype(str).tolist() if "filename" in df.columns else [""] * n
    prim = df["primary_crop_index"].tolist() if "primary_crop_index" in df.columns else [0] * n
    cand_cols = [c for c in CANDIDATE_COLUMNS if c in df.columns]
    cand_rows = df[cand_cols].to_dict("records") if cand_cols else [{}] * n
    new_q = []
    for qs, ql, qo, fn, pi, cand in zip(df["quality_siglip"].tolist(), legacy_col, old_q, names, prim, cand_rows):
        if _num(qs) is None and _num(ql) is None and not any(_num(v) is not None for v in cand.values()):
            new_q.append(qo)
        else:
            ph, po = probs.get((fn, _primary_index(pi)), (None, None))
            new_q.append(quality_adjust.adjust(effective(qs, ql, model, cand), ph, po, *levels))
    df["quality"] = new_q
    if "crops_json" in df.columns:
        df["crops_json"] = [_rewrite_crops(cj, model, thresholds, fn, probs, levels)
                            for cj, fn in zip(df["crops_json"].tolist(), names)]
    save_database(df, db_path)
    meta_path = os.path.join(kestrel_dir, METADATA_FILENAME)
    try:
        meta = {}
        if os.path.isfile(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
        meta[METADATA_KEY] = model
        adj = _adjust_metadata(levels)
        if adj is not None:
            meta[quality_adjust.METADATA_KEY] = adj
        write_json_atomic(meta_path, meta, indent=2)
    except Exception as e:
        if log_path:
            from .logging_utils import log_warning
            log_warning(log_path, f"quality_model metadata write failed: {e}", stage="quality_model")
    return True
