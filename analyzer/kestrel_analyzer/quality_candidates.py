"""Experimental quality v4 candidates, scored beside the legacy CNN for side-by-side testing.

Each candidate whose files are present in ``models/quality_candidates/<id>/`` (``model.onnx`` +
``quality_normalization_data.csv``) is run on every crop during analysis, and its 0-1 score is
stored in its own column (``quality_<id>``) in the CSV and in each ``crops_json`` entry, the
same way ``quality_legacy`` / ``quality_siglip`` are. The ``quality_model`` setting can then
select a candidate (see quality_model.py), and switching needs no re-analysis.

The weights are not tracked in git: a build without the folder simply has no candidates.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .config import MODELS_DIR

CANDIDATES_DIR = Path(MODELS_DIR) / "quality_candidates"


@dataclass(frozen=True)
class Candidate:
    id: str
    size: int  # model input side in pixels
    label: str

    @property
    def column(self) -> str:
        return f"quality_{self.id}"

    @property
    def model_path(self) -> Path:
        return CANDIDATES_DIR / self.id / "model.onnx"

    @property
    def curve_path(self) -> Path:
        return CANDIDATES_DIR / self.id / "quality_normalization_data.csv"

    def present(self) -> bool:
        return self.model_path.is_file() and self.curve_path.is_file()


CANDIDATES: Dict[str, Candidate] = {c.id: c for c in (
    Candidate("exp07_last", 1024, "v4 exp07 (epoch 7)"),
    Candidate("exp07_best", 1024, "v4 exp07 (epoch 1)"),
    Candidate("exp08_best", 512, "v4 exp08 (512 px)"),
    # Occlusion-resilient retrains (synthetic foliage in front of the bird).
    Candidate("exp13_ep3", 1024, "v5 exp13 (epoch 3)"),
    Candidate("exp13_best", 1024, "v5 exp13 (epoch 4)"),
    Candidate("exp14_best", 512, "v5 exp14 (512 px)"),
)}
COLUMNS = tuple(c.column for c in CANDIDATES.values())


def column_for(model: str) -> Optional[str]:
    c = CANDIDATES.get(str(model or ""))
    return c.column if c else None


def available() -> List[Candidate]:
    return [c for c in CANDIDATES.values() if c.present()]


def load(coord) -> Dict[str, object]:
    """``{column: QualityV4Classifier}`` for every candidate on disk (empty if none)."""
    from .logging_utils import warn
    from .ml.quality_v4 import QualityV4Classifier
    out = {}
    for c in available():
        try:
            out[c.column] = QualityV4Classifier(str(c.model_path), str(c.curve_path), c.size, coord=coord)
        except Exception as e:  # one broken candidate must not stop the analysis
            warn(f"[quality-candidates] {c.id} not loaded: {type(e).__name__}: {e}")
    return out


def score(classifiers: Dict[str, object], item: dict) -> Dict[str, float]:
    """Score one crop with every loaded candidate; stores and returns ``{column: score}``."""
    scores = {}
    for col, clf in classifiers.items():
        q = float(clf.classify(item["quality_crop"], item["quality_mask"]))
        scores[col] = round(q, 6) if q >= 0 else -1.0
    item.update(scores)
    return scores


def fields(src: dict) -> Dict[str, float]:
    """The candidate score fields present in a crop dict (for CSV rows and crop records)."""
    return {col: float(src[col]) for col in COLUMNS if col in src}
