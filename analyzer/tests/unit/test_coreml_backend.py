from pathlib import Path
from unittest import mock

import numpy as np

from kestrel_analyzer.ml import coreml_backend


def test_find_mlpackage_resolves_aliases(tmp_path, monkeypatch):
    cm_dir = tmp_path / "coreml"
    cm_dir.mkdir()
    (cm_dir / "bioclip2.mlpackage").mkdir()
    (cm_dir / "sam_enc.mlpackage").mkdir()
    monkeypatch.setenv("KESTREL_COREML_DIR", str(cm_dir))

    assert coreml_backend.find_mlpackage(tmp_path / "bioclip" / "bioclip2_image_int8.onnx", "bird_species") == cm_dir / "bioclip2.mlpackage"
    assert coreml_backend.find_mlpackage(tmp_path / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx", "sam_enc") == cm_dir / "sam_enc.mlpackage"
    assert coreml_backend.find_mlpackage(tmp_path / "speciesnet" / "sam_hq_vit_tiny_decoder.onnx", "sam_dec") is None


def test_siglip_opt_in_and_sam_dec_excluded(monkeypatch):
    monkeypatch.setattr(coreml_backend, "is_available", lambda: True)
    monkeypatch.delenv("KESTREL_COREML_SIGLIP", raising=False)
    assert coreml_backend.try_build_session("/tmp/siglip2_b16_image_int8.onnx", kind="siglip_image") is None
    assert coreml_backend.try_build_session("/tmp/sam_hq_vit_tiny_decoder.onnx", kind="sam_dec") is None


def test_disable_env_flag(monkeypatch):
    monkeypatch.setenv("KESTREL_COREML_NATIVE", "0")
    assert coreml_backend.is_enabled() is False
