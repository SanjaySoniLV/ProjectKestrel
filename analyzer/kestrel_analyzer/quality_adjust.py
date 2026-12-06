"""Head-visibility and occlusion influence on the effective quality score.

The quality scorers judge sharpness only. Two optional preferences adjust the
effective score on top of that, each with a user-set influence:

* head visibility: is the bird's head and eye visible?
* occlusion: do leaves, branches or reeds cover a large part of the bird?
  A thin twig across an otherwise clear bird does not count.

Both come from small linear probes on the SigLIP 2 crop embedding that
analysis already stores (``models/siglip/pose_probes.json``), so they cost one
dot product per crop and work on any folder analysed with pipeline 3.0, with no
re-analysis.

The adjustment is applied in logit space::

    z' = logit(q) + I_head * (2 * p_head_visible - 1) - I_occ * p_occluded
    q' = sigmoid(z')

An uncertain probe (p near 0.5 for the head) changes nothing; the shift is
largest for mid-range scores and small near 0 and 1, so a sharp photo with a
hidden head drops a little and a blurry one is never rescued. Occlusion only
penalises, because a clear view is the normal case. With the balanced star
cutoffs (0.15 / 0.40 / 0.60 / 0.85) one star in the middle of the range spans
about 0.8 in logit units, which is what "moderate" is set to.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

INFLUENCE_LEVELS = {"none": 0.0, "slight": 0.3, "moderate": 0.8, "strong": 1.6}
DEFAULT_INFLUENCE = "slight"
HEAD_SETTING = "quality_head_influence"
OCCLUSION_SETTING = "quality_occlusion_influence"
METADATA_KEY = "quality_adjust"
PROBES_FILENAME = "pose_probes.json"

# Keys written into each crops_json entry.
HEAD_KEY = "head_visible"
OCCLUSION_KEY = "occluded"
BASE_KEY = "quality_base"

_EPS = 1e-4


def resolve_level(value) -> str:
    v = str(value or "").strip().lower()
    return v if v in INFLUENCE_LEVELS else DEFAULT_INFLUENCE


def levels_from_settings(settings: Optional[dict]) -> Tuple[str, str]:
    s = settings or {}
    return resolve_level(s.get(HEAD_SETTING)), resolve_level(s.get(OCCLUSION_SETTING))


def adjust(q: float, p_head_visible: Optional[float], p_occluded: Optional[float],
           head_level: str, occlusion_level: str) -> float:
    """Adjusted 0-1 quality; ``q < 0`` (unrated) and missing probabilities pass through."""
    try:
        q = float(q)
    except (TypeError, ValueError):
        return -1.0
    if not math.isfinite(q) or q < 0:
        return q if math.isfinite(q) else -1.0
    shift = 0.0
    if p_head_visible is not None:
        shift += INFLUENCE_LEVELS[resolve_level(head_level)] * (2.0 * float(p_head_visible) - 1.0)
    if p_occluded is not None:
        shift -= INFLUENCE_LEVELS[resolve_level(occlusion_level)] * float(p_occluded)
    if shift == 0.0:
        return q
    qc = min(1.0 - _EPS, max(_EPS, q))
    z = math.log(qc / (1.0 - qc)) + shift
    return 1.0 / (1.0 + math.exp(-z))


class PoseProbes:
    """The two bundled probes: ``probabilities(emb [N,768]) -> (p_head_visible, p_occluded)``."""

    def __init__(self, path: Optional[Path] = None):
        if path is None:
            from .ml.siglip import default_assets_dir
            path = default_assets_dir() / PROBES_FILENAME
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        self.model = cfg.get("model")
        self.version = int(cfg.get("version", 0))
        probes = cfg["probes"]
        self._head = (float(probes["head_visible"]["bias"]),
                      np.asarray(probes["head_visible"]["weights"], np.float32))
        self._occ = (float(probes["occluded"]["bias"]),
                     np.asarray(probes["occluded"]["weights"], np.float32))

    @staticmethod
    def _sigmoid(z):
        return 1.0 / (1.0 + np.exp(-z))

    def probabilities(self, emb: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        e = np.asarray(emb, np.float32)
        ph = self._sigmoid(self._head[0] + e @ self._head[1])
        po = self._sigmoid(self._occ[0] + e @ self._occ[1])
        return ph, po


_PROBES: Optional[PoseProbes] = None


def shared_probes() -> PoseProbes:
    global _PROBES
    if _PROBES is None:
        _PROBES = PoseProbes()
    return _PROBES


def folder_probabilities(kestrel_dir: str, probes: Optional[PoseProbes] = None
                         ) -> Dict[Tuple[str, int], Tuple[float, float]]:
    """``{(filename, crop_index): (p_head_visible, p_occluded)}`` from the folder's
    stored crop embeddings; empty when the folder has none (pre-3.0)."""
    from .ml import siglip
    probes = probes or shared_probes()
    keys, mat, _ = siglip.load_store(kestrel_dir, siglip.MODEL_ID)
    if not keys or (probes.model and probes.model != siglip.MODEL_ID):
        return {}
    ph, po = probes.probabilities(mat)
    return {(fn, int(ci)): (round(float(h), 3), round(float(o), 3))
            for (fn, ci), h, o in zip(keys, ph.tolist(), po.tolist())}


def apply_to_item(item: dict, base: float, levels: Tuple[str, str]) -> float:
    """Score one crop during analysis: record ``quality_base`` and the probe
    probabilities from its SigLIP embedding in ``item``, and return the
    adjusted quality, so the viewer shows the influence while a folder is still
    being analysed. :func:`quality_model.apply_quality_model` writes the same
    values from the stored embeddings when the folder is next opened."""
    item[BASE_KEY] = base
    ph = po = None
    emb = item.get("siglip_embedding")
    if emb is not None:
        try:
            h, o = shared_probes().probabilities(np.asarray(emb, np.float32).reshape(1, -1))
            ph, po = round(float(h[0]), 3), round(float(o[0]), 3)
        except (OSError, ValueError, KeyError):
            pass  # no bundled probes or a malformed embedding: the score stays sharpness-only
    item[HEAD_KEY], item[OCCLUSION_KEY] = ph, po
    return adjust(base, ph, po, *levels)


def fields(item: dict) -> dict:
    """The influence keys present in a crop dict, for its ``crops_json`` entry."""
    return {k: item[k] for k in (BASE_KEY, HEAD_KEY, OCCLUSION_KEY) if k in item}


def metadata_value(head_level: str, occlusion_level: str, probes_version: int) -> dict:
    return {"head": resolve_level(head_level), "occlusion": resolve_level(occlusion_level),
            "probes": int(probes_version)}
