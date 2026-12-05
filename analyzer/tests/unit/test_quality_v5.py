"""Quality v5: preprocessing, logit normalization, error handling, and the influence rewrite."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import quality_model as qm  # noqa: E402
from kestrel_analyzer.ml import quality_v5  # noqa: E402

pytestmark = pytest.mark.unit


def test_preprocess_shape_mask_channel_and_resize():
    rgb = np.full((1024, 1024, 3), 255, dtype=np.uint8)
    mask = np.zeros((1024, 1024), dtype=np.uint8)
    mask[:512] = 255
    x = quality_v5.preprocess(rgb, mask, 512)
    assert x.shape == (1, 4, 512, 512) and x.dtype == np.float32
    assert np.allclose(x[0, 0], (1.0 - 0.485) / 0.229)
    assert x[0, 3, 0, 0] == pytest.approx(0.5) and x[0, 3, -1, -1] == pytest.approx(-0.5)
    # {0, 1} masks are treated the same as {0, 255}.
    x01 = quality_v5.preprocess(rgb, (mask > 0).astype(np.uint8), 512)
    assert np.allclose(x01[0, 3], x[0, 3])


def test_negative_logits_are_normalized(tmp_path):
    csv = tmp_path / "n.csv"
    csv.write_text("percentile,quality\n0,-20\n50,-2\n100,10\n", encoding="utf-8")
    curve = quality_v5.load_percentile_curve(str(csv))
    assert quality_v5.logit_to_percentile(-11.0, curve) == pytest.approx(0.25)
    assert quality_v5.logit_to_percentile(-50.0, curve) == 0.0
    assert quality_v5.logit_to_percentile(4.0, curve) == pytest.approx(0.75)
    assert quality_v5.logit_to_percentile(float("nan"), curve) == -1.0


class _Session:
    def __init__(self, out=None, exc=None):
        self.out, self.exc = out, exc

    def run(self, _names, _feed):
        if self.exc:
            raise self.exc
        return self.out


def _clf(session, curve=((-10.0, 0.0), (10.0, 1.0))):
    c = quality_v5.QualityV5Classifier.__new__(quality_v5.QualityV5Classifier)
    c.size, c.session, c._input_name = 64, session, "x"
    c.curve = (np.array([q for q, _ in curve]), np.array([p for _, p in curve]))
    return c


def test_session_error_propagates_so_the_caller_can_fall_back():
    rgb, mask = np.zeros((64, 64, 3), np.uint8), np.ones((64, 64), np.uint8)
    with pytest.raises(RuntimeError):
        _clf(_Session(exc=RuntimeError("device removed"))).classify(rgb, mask)
    assert _clf(_Session(out=[np.array([[0.0]])])).classify(rgb, mask) == pytest.approx(0.5)
    assert _clf(_Session()).classify(None, None) == -1.0


def _folder(tmp_path, rows):
    from kestrel_analyzer.database import save_database
    kdir = tmp_path / ".kestrel"
    kdir.mkdir()
    save_database(pd.DataFrame(rows), str(kdir / "kestrel_database.csv"))
    (kdir / "kestrel_metadata.json").write_text("{}", encoding="utf-8")
    return kdir


def test_apply_influence_rewrites_quality_from_v5(tmp_path):
    crops = [{"crop_index": 0, "quality": 0.1, "quality_v5": 0.8, "rating": 1}]
    kdir = _folder(tmp_path, [{"filename": "a.jpg", "quality": 0.1, "quality_v5": 0.8,
                               "crops_json": json.dumps(crops)}])
    assert qm.apply_influence(str(kdir), thresholds=None, levels=("none", "none"))
    out = pd.read_csv(kdir / "kestrel_database.csv")
    assert out.loc[0, "quality"] == pytest.approx(0.8)
    crop = json.loads(out.loc[0, "crops_json"])[0]
    assert crop["quality"] == pytest.approx(0.8) and crop["rating"] >= 4


def test_folder_without_v5_scores_is_left_alone(tmp_path):
    kdir = _folder(tmp_path, [{"filename": "a.jpg", "quality": 0.3, "quality_legacy": 0.3, "crops_json": "[]"}])
    assert not qm.needs_apply(str(kdir), ("slight", "slight"))
    assert not qm.apply_influence(str(kdir), thresholds=None, levels=("none", "none"))


def test_v5_ships_with_the_app():
    """The scorer's files are bundled (models/ ships wholesale) and the curve is usable."""
    assert Path(quality_v5.CURVE_PATH).is_file()
    assert Path(quality_v5.MODEL_PATH).is_file()
    qs, ps = quality_v5.load_percentile_curve(str(quality_v5.CURVE_PATH))
    assert len(qs) > 10 and np.all(np.diff(ps) >= 0) and ps[0] == 0.0 and ps[-1] == 1.0
