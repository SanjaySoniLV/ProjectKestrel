"""RGB + mask quality models (v5): preprocessing, logit normalization, and model switching."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import settings_utils as su  # noqa: E402
from kestrel_analyzer import quality_candidates as qc  # noqa: E402
from kestrel_analyzer import quality_model as qm  # noqa: E402
from kestrel_analyzer.ml import quality_v4  # noqa: E402

pytestmark = pytest.mark.unit


def test_preprocess_shape_mask_channel_and_resize():
    rgb = np.full((1024, 1024, 3), 255, dtype=np.uint8)
    mask = np.zeros((1024, 1024), dtype=np.uint8)
    mask[:512] = 255
    x = quality_v4.preprocess(rgb, mask, 512)
    assert x.shape == (1, 4, 512, 512) and x.dtype == np.float32
    assert np.allclose(x[0, 0], (1.0 - 0.485) / 0.229)
    assert x[0, 3, 0, 0] == pytest.approx(0.5) and x[0, 3, -1, -1] == pytest.approx(-0.5)
    # {0, 1} masks are treated the same as {0, 255}.
    x01 = quality_v4.preprocess(rgb, (mask > 0).astype(np.uint8), 512)
    assert np.allclose(x01[0, 3], x[0, 3])


def test_negative_logits_are_normalized(tmp_path):
    csv = tmp_path / "n.csv"
    csv.write_text("percentile,quality\n0,-20\n50,-2\n100,10\n", encoding="utf-8")
    curve = quality_v4.load_percentile_curve(str(csv))
    assert quality_v4.logit_to_percentile(-11.0, curve) == pytest.approx(0.25)
    assert quality_v4.logit_to_percentile(-50.0, curve) == 0.0
    assert quality_v4.logit_to_percentile(4.0, curve) == pytest.approx(0.75)
    assert quality_v4.logit_to_percentile(float("nan"), curve) == -1.0


def test_candidates_are_selectable_and_fall_back_to_legacy():
    for cid in qc.CANDIDATES:
        assert qm.resolve(cid) == cid
        assert su._sanitize_settings_payload({"quality_model": cid})["quality_model"] == cid
    assert qm.effective(0.8, 0.3, "v5", {"quality_v5": 0.9}) == 0.9
    assert qm.effective(0.8, 0.3, "v5", {"quality_v5": -1.0}) == 0.3
    assert qm.effective(0.8, 0.3, "v5") == 0.3
    assert qm.effective(0.8, 0.3, "legacy", {"quality_v5": 0.9}) == 0.3


def test_apply_switches_row_and_crop_scores(tmp_path):
    from kestrel_analyzer.database import save_database
    kdir = tmp_path / ".kestrel"
    kdir.mkdir()
    crops = [{"crop_index": 0, "quality": 0.3, "quality_siglip": 0.8, "quality_legacy": 0.3,
              "quality_v5": 0.95, "rating": 2}]
    df = pd.DataFrame([{"filename": "a.jpg", "quality": 0.3, "quality_siglip": 0.8, "quality_legacy": 0.3,
                        "quality_v5": 0.95, "crops_json": json.dumps(crops)}])
    save_database(df, str(kdir / "kestrel_database.csv"))
    (kdir / "kestrel_metadata.json").write_text(json.dumps({"quality_model": "legacy"}), encoding="utf-8")

    assert qm.needs_apply(str(kdir), "v5")
    assert qm.apply_quality_model(str(kdir), "v5", thresholds=None)
    out = pd.read_csv(kdir / "kestrel_database.csv")
    assert out.loc[0, "quality"] == pytest.approx(0.95)
    assert json.loads(out.loc[0, "crops_json"])[0]["quality"] == pytest.approx(0.95)
    assert qm.folder_quality_model(str(kdir)) == "v5"

    assert qm.needs_apply(str(kdir), "legacy")
    qm.apply_quality_model(str(kdir), "legacy", thresholds=None)
    assert pd.read_csv(kdir / "kestrel_database.csv").loc[0, "quality"] == pytest.approx(0.3)


def test_score_stores_one_column_per_candidate():
    class Fake:
        def __init__(self, v):
            self.v = v

        def classify(self, _img, _mask):
            return self.v

    item = {"quality_crop": None, "quality_mask": None}
    out = qc.score({"quality_v5": Fake(0.4)}, item)
    assert out == {"quality_v5": 0.4}
    assert qc.fields(item) == out


def test_v5_ships_with_the_app():
    """The default scorer's files are bundled (models/ ships wholesale)."""
    v5 = qc.CANDIDATES["v5"]
    assert qm.DEFAULT_QUALITY_MODEL == "v5" and su.DEFAULT_QUALITY_MODEL == "v5"
    assert v5.curve_path.is_file()
    assert v5.model_path.is_file()
    curve = quality_v4.load_percentile_curve(str(v5.curve_path))
    assert len(curve[0]) > 10 and np.all(np.diff(curve[1]) >= 0)
