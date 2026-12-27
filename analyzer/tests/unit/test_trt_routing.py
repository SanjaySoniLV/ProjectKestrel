"""TensorRT routing on Linux (Cloud Compute): only the detector gets the
TensorRT EP. The image pre-builds an engine for exactly that, so any other model
routed to TensorRT would build an engine at run time on every cold start.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import ml  # noqa: E402
from kestrel_analyzer.config import DETECTOR_ONNX_PATHS  # noqa: E402
from kestrel_analyzer.ml import quality  # noqa: E402
from kestrel_analyzer.ml.providers import half_precision_path, wants_half_precision  # noqa: E402

pytestmark = pytest.mark.unit

MODELS = Path(__file__).parent.parent.parent / "models"


def _first(providers):
    p = providers[0]
    return p[0] if isinstance(p, tuple) else p


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(ml.sys, "platform", "linux")


@pytest.mark.parametrize("name", sorted(DETECTOR_ONNX_PATHS))
def test_every_detector_uses_tensorrt(linux, name):
    providers = ml.gpu_providers_for("detector", DETECTOR_ONNX_PATHS[name])
    assert _first(providers) == "TensorrtExecutionProvider"
    assert not wants_half_precision(providers, half_precision_path(DETECTOR_ONNX_PATHS[name]))


def test_quality_model_stays_on_plain_gpu_ep(linux):
    assert ml.gpu_providers_for(quality.SESSION_KIND, quality.MODEL_PATH) == ml.gpu_providers()


def test_every_tensorrt_basename_is_unique_under_models():
    for name in ml._TRT_ENGINE_CACHE_BY_BASENAME:
        assert len(list(MODELS.rglob(name))) == 1, name
