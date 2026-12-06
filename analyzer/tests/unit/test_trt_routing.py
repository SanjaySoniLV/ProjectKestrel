"""TensorRT routing on Linux (Cloud Compute): only the two detectors get the
TensorRT EP. The image pre-builds engines for exactly those, so any other model
routed to TensorRT would build an engine at run time on every cold start.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import ml  # noqa: E402
from kestrel_analyzer.ml import quality  # noqa: E402

pytestmark = pytest.mark.unit

MODELS = Path(__file__).parent.parent.parent / "models"


def _first(providers):
    p = providers[0]
    return p[0] if isinstance(p, tuple) else p


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(ml.sys, "platform", "linux")


@pytest.mark.parametrize("name", ["mdv5a.onnx", "mdv1000-cedar.onnx"])
def test_detectors_use_tensorrt(linux, name):
    assert _first(ml.gpu_providers_for("detector", MODELS / "speciesnet" / name)) == "TensorrtExecutionProvider"


def test_quality_model_stays_on_plain_gpu_ep(linux):
    assert ml.gpu_providers_for(quality.SESSION_KIND, quality.MODEL_PATH) == ml.gpu_providers()


def test_every_tensorrt_basename_is_unique_under_models():
    for name in ml._TRT_ENGINE_CACHE_BY_BASENAME:
        assert len(list(MODELS.rglob(name))) == 1, name
