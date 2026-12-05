"""RGB + mask quality models, scored beside the legacy CNN and SigLIP.

Each model whose files are present in ``models/quality_<id>/`` (``model.onnx`` +
``quality_normalization_data.csv``) is run on every crop during analysis, and its 0-1 score is
stored in its own column (``quality_<id>``) in the CSV and in each ``crops_json`` entry, the
same way ``quality_legacy`` / ``quality_siglip`` are. The ``quality_model`` setting selects
which one is effective (see quality_model.py), and switching needs no re-analysis.

Only folders analysed with a model installed have its column; elsewhere quality_model.py falls
back to the legacy score, so older folders keep their stars until they are analysed again.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .config import MODELS_DIR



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
        return Path(MODELS_DIR) / f"quality_{self.id}" / "model.onnx"

    @property
    def curve_path(self) -> Path:
        return Path(MODELS_DIR) / f"quality_{self.id}" / "quality_normalization_data.csv"

    def present(self) -> bool:
        return self.model_path.is_file() and self.curve_path.is_file()


CANDIDATES: Dict[str, Candidate] = {c.id: c for c in (
    # ConvNeXt on the crop + SAM-HQ mask, trained with synthetic foliage in front of the bird.
    Candidate("v5", 1024, "Quality v5"),
)}
COLUMNS = tuple(c.column for c in CANDIDATES.values())


def column_for(model: str) -> Optional[str]:
    c = CANDIDATES.get(str(model or ""))
    return c.column if c else None


def available() -> List[Candidate]:
    return [c for c in CANDIDATES.values() if c.present()]


def load(coord) -> Dict[str, object]:
    """``{column: QualityV4Classifier}`` for every model on disk (empty if none)."""
    from .logging_utils import warn
    from .ml.quality_v4 import QualityV4Classifier
    out = {}
    for c in available():
        try:
            out[c.column] = QualityV4Classifier(str(c.model_path), str(c.curve_path), c.size, coord=coord)
        except Exception as e:  # one broken model must not stop the analysis
            warn(f"[quality-candidates] {c.id} not loaded: {type(e).__name__}: {e}")
    return out


def score(classifiers: Dict[str, object], item: dict) -> Dict[str, float]:
    """Score one crop with every loaded model; stores and returns ``{column: score}``."""
    scores = {}
    for col, clf in classifiers.items():
        q = float(clf.classify(item["quality_crop"], item["quality_mask"]))
        scores[col] = round(q, 6) if q >= 0 else -1.0
    item.update(scores)
    return scores


def fields(src: dict) -> Dict[str, float]:
    """The model score fields present in a crop dict (for CSV rows and crop records)."""
    return {col: float(src[col]) for col in COLUMNS if col in src}
