"""Kestrel's top species guesses for some bird crops, for the species picker.

Works from the BioCLIP embeddings that analysis already stored for every crop
(``embedding_store``), so nothing is re-analysed and the ``.kestrel/`` schema is
unchanged. Two lists come back:

* ``guesses`` -- the best species inside the folder's regions, scored the way
  analysis scored them (probabilities over the geofenced label space).
* ``outside`` -- species outside those regions that the global label space still
  rates highly, for vagrants and visitors the breeding-range data misses. Only
  shown when the folder has a geofence, at least ``outside_min`` likely, and at
  most ``outside_k`` of them.

Several crops (the same species across a scene's photos) are combined by
averaging their per-crop probabilities.

Crops that analysis routed to non-bird wildlife (a turtle, a deer) get their
guesses from the classifier's wildlife label space instead, the same labels the
bird-vs-wildlife routing used, and no ``outside`` list (wildlife has no regions).
"""

from __future__ import annotations

import json
import os
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .config import METADATA_FILENAME

TOP_K = 5
OUTSIDE_K = 3
OUTSIDE_MIN = 0.10
MAX_CROPS = 64


def folder_regions(kestrel_dir: str) -> List[str]:
    """The species regions the folder was analysed (or last re-scored) with; ``[]`` if unknown."""
    try:
        with open(os.path.join(kestrel_dir, METADATA_FILENAME), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(meta, dict):
        return []
    settings = meta.get("analysis_settings") if isinstance(meta.get("analysis_settings"), dict) else {}
    regs = meta.get("species_regions") or settings.get("species_regions") or []
    return [str(r) for r in regs] if isinstance(regs, list) else []


def _mean_probs(classifier, vecs: Sequence[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """``(label_row_indices, mean_probability)`` over the classifier's current label space."""
    idx, total = None, None
    for v in vecs:
        idx, p = classifier.scores_from_embedding(v)
        total = p if total is None else total + p
    return idx, total / len(vecs)


def _entry(classifier, row: int, prob: float) -> dict:
    return {
        "species": str(classifier.species_labels[row]),
        "scientific": str(classifier.scientific_names[row]),
        "prob": round(float(prob), 4),
    }


def _is_wildlife(classifier, vecs: Sequence[np.ndarray]) -> bool:
    """True when most of ``vecs`` route to non-bird wildlife, as analysis routed them."""
    if not len(getattr(classifier, "wildlife_labels", [])):
        return False
    votes = sum(classifier.route(v)["route"] == "wildlife" for v in vecs)
    return votes * 2 > len(vecs)


def _wildlife_entry(lab: dict, prob: Optional[float]) -> dict:
    from .ml.bioclip_species import format_display_name
    family = lab.get("family") or lab.get("order") or lab.get("class") or ""
    return {
        "species": format_display_name(str(lab.get("common_name") or "animal")),
        "scientific": str(lab.get("scientific_name") or ""),
        "family": format_display_name(str(family)),
        "prob": None if prob is None else round(float(prob), 4),
        "wildlife": True,
    }


def _wildlife_guesses(classifier, vecs: Sequence[np.ndarray], top_k: int) -> List[dict]:
    total = None
    for v in vecs:
        logits = classifier.logit_scale * (classifier.wildlife_emb @ np.asarray(v, dtype=np.float32))
        p = np.exp(logits - logits.max())
        p /= p.sum()
        total = p if total is None else total + p
    total = total / len(vecs)
    order = np.argsort(total)[::-1][:max(1, int(top_k))]
    return [_wildlife_entry(classifier.wildlife_labels[int(i)], total[i]) for i in order]


def search_wildlife(classifier, query: str, limit: int = 8) -> List[dict]:
    """Wildlife labels whose common or scientific name contains ``query``; prefix matches first."""
    q = str(query or "").strip().lower()
    if not q:
        return []
    hits = []
    for lab in getattr(classifier, "wildlife_labels", []):
        common = str(lab.get("common_name") or "").lower()
        sci = str(lab.get("scientific_name") or "").lower()
        if q in common or (sci and q in sci):
            starts = common.startswith(q) or any(w.startswith(q) for w in common.split())
            hits.append((0 if starts else 1, len(common), common, lab))
    hits.sort(key=lambda h: h[:3])
    seen, out = set(), []
    for *_, lab in hits:
        e = _wildlife_entry(lab, None)
        if e["species"] in seen:
            continue
        seen.add(e["species"])
        out.append(e)
        if len(out) >= max(1, int(limit)):
            break
    return out


def guesses_for_crops(
    kestrel_dir: str,
    crops: Iterable[Tuple[str, int]],
    classifier,
    regions: Optional[List[str]] = None,
    catalog=None,
    top_k: int = TOP_K,
    outside_k: int = OUTSIDE_K,
    outside_min: float = OUTSIDE_MIN,
) -> dict:
    """Guesses for ``crops`` (``(filename, crop_index)`` pairs).

    ``classifier`` is a text-only ``BioClipSpeciesClassifier``; its region
    setting is changed here, so callers sharing one must hold a lock. Returns
    ``{guesses, outside, regions, found}``; ``found`` is how many crops had a
    stored embedding (0 means the folder predates stored embeddings).
    """
    from . import embedding_store
    from .bird_catalog import GLOBAL_REGION, REGION_LABELS
    from .ml.bioclip_species import MODEL_ID

    wanted = list(dict.fromkeys((str(f), int(c)) for f, c in crops))[:MAX_CROPS]
    rows = embedding_store.load_rows(kestrel_dir, wanted, model=MODEL_ID)
    vecs = [rows[k] for k in wanted if k in rows]
    regs = list(regions) if regions is not None else folder_regions(kestrel_dir)
    out = {"guesses": [], "outside": [], "regions": regs, "found": len(vecs), "kind": "bird"}
    if not vecs:
        return out
    if _is_wildlife(classifier, vecs):
        out["kind"] = "wildlife"
        out["guesses"] = _wildlife_guesses(classifier, vecs, top_k)
        return out

    classifier.set_regions(regs or None)
    applied = classifier.regions
    out["regions"] = applied
    idx, p = _mean_probs(classifier, vecs)
    order = np.argsort(p)[::-1][:max(1, int(top_k))]
    out["guesses"] = [_entry(classifier, int(idx[i]), p[i]) for i in order]
    if applied == [GLOBAL_REGION] or outside_k <= 0:
        return out

    inside = set(int(i) for i in idx)
    classifier.set_regions(None)
    try:
        gidx, gp = _mean_probs(classifier, vecs)
    finally:
        classifier.set_regions(applied)
    if catalog is None:
        from .bird_catalog import get_catalog
        catalog = get_catalog()
    for i in np.argsort(gp)[::-1]:
        if gp[i] < outside_min or len(out["outside"]) >= outside_k:
            break
        row = int(gidx[i])
        if row in inside:
            continue
        e = _entry(classifier, row, gp[i])
        rec = catalog.lookup(e["species"])
        codes = sorted(rec.regions - {"Worldwide"}) if rec is not None else []
        e["regions"] = [{"code": c, "label": REGION_LABELS.get(c, c)} for c in codes]
        out["outside"].append(e)
    return out
