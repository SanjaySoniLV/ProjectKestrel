"""Apple Silicon session policy, tested without loading hardware or model weights."""
from types import SimpleNamespace

import pytest

from kestrel_analyzer.ml import providers as p

pytestmark = pytest.mark.unit
CORE = "CoreMLExecutionProvider"
CPU = "CPUExecutionProvider"
MAC = [CORE, CPU]


@pytest.fixture
def calls(monkeypatch):
    ort = pytest.importorskip("onnxruntime")
    monkeypatch.setattr(p, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(p.platform, "machine", lambda: "arm64")
    for key in ("ORT_PLACEMENT_DIAG", "COREML_CPU_QUALITY", "COREML_CACHE_DIR"):
        monkeypatch.delenv("KESTREL_" + key, raising=False)
    captured = []

    def create(path, sess_options, providers):
        captured.append(providers)
        return SimpleNamespace(get_providers=lambda: [p._ep_name(ep) for ep in providers])

    monkeypatch.setattr(ort, "InferenceSession", create)
    p.clear()
    yield captured
    p.clear()


def test_default_coreml_builds_once_and_records_providers(calls):
    p.build_session("test.onnx", MAC, kind="quality_v5")
    assert calls == [MAC]
    assert p.placement_summary()[0]["actual"] == MAC
    assert p.placement_summary()[0]["nodes"] == {}


def test_explicit_probe_still_records_counts(calls, monkeypatch):
    monkeypatch.setenv("KESTREL_ORT_PLACEMENT_DIAG", "1")
    monkeypatch.setattr(p, "_probe_placement", lambda *a: {CORE: 3})
    p.build_session("test.onnx", MAC, kind="detector")
    assert p.placement_summary()[0]["nodes"] == {CORE: 3}


def test_other_platforms_keep_existing_probes(calls, monkeypatch):
    assert p._needs_probe(["DmlExecutionProvider", CPU])
    monkeypatch.setattr(p.platform, "machine", lambda: "x86_64")
    assert p._needs_probe(MAC)
    monkeypatch.setenv("KESTREL_COREML_CPU_QUALITY", "1")
    monkeypatch.setattr(p, "_probe_placement", lambda *a: {CORE: 1})
    p.build_session("test.onnx", MAC, kind="quality_v5")
    assert calls == [MAC]


def test_quality_override_only_changes_quality(calls, monkeypatch):
    monkeypatch.setenv("KESTREL_COREML_CPU_QUALITY", "1")
    for kind in ("quality_v5", "detector"):
        p.build_session("test.onnx", MAC, kind=kind)
    p.build_session("test.onnx", [CPU], kind="detector")
    assert calls == [[CPU], MAC, [CPU]]


def test_cache_keys_follow_model_and_external_data(calls, monkeypatch, tmp_path):
    model = tmp_path / "mdv5a.onnx"
    model.write_bytes(b"first")
    monkeypatch.setenv("KESTREL_COREML_CACHE_DIR", str(tmp_path / "cache"))

    def folder():
        p.build_session(str(model), MAC, kind="detector")
        return calls[-1][0][1]["ModelCacheDirectory"]

    first = folder()
    assert first == folder()
    weights = tmp_path / "mdv5a.onnx.data"
    weights.write_bytes(b"1")
    second = folder()
    weights.write_bytes(b"2")
    third = folder()
    model.write_bytes(b"other")
    assert len({first, second, third, folder()}) == 4
    assert p.placement_summary()[-1]["requested"] == MAC


def test_retry_uncached_on_cache_failure(calls, monkeypatch, tmp_path):
    model = tmp_path / "test.onnx"
    model.write_bytes(b"test")
    monkeypatch.setenv("KESTREL_COREML_CACHE_DIR", str(tmp_path))
    real = p._build_ort_session

    def fail_cache(ort, path, providers, *args):
        if providers != MAC:
            raise RuntimeError("cache error")
        return real(ort, path, providers, *args)

    monkeypatch.setattr(p, "_build_ort_session", fail_cache)
    p.build_session(str(model), MAC, kind="detector")
    assert calls == [MAC]


def test_default_cache_follows_home_and_can_be_disabled(calls, monkeypatch, tmp_path):
    monkeypatch.setattr(p.Path, "home", lambda: tmp_path)
    model = tmp_path / "test.onnx"
    model.write_bytes(b"test")
    p.build_session(str(model), MAC, kind="detector")
    cache = p.Path(calls[-1][0][1]["ModelCacheDirectory"])
    assert cache.is_dir()
    assert cache.parent == tmp_path / "Library" / "Caches" / "org.ProjectKestrel" / "CoreML"
    monkeypatch.setenv("KESTREL_COREML_CACHE_DIR", "")
    p.build_session(str(model), MAC, kind="detector")
    assert calls[-1] == MAC


@pytest.mark.parametrize("kind,stock,alternate", [
    ("sam_enc", "sam_hq_vit_tiny_encoder.onnx", "sam-encoder.onnx"),
    ("bird_species", "bioclip2_image_int8.onnx", "fp16.onnx"),
])
def test_optional_apple_models(calls, tmp_path, monkeypatch, kind, stock, alternate):
    from kestrel_analyzer.ml.resilient_session import ResilientOnnxSession

    monkeypatch.setenv("KESTREL_TOWER_DEVICE", "auto")
    monkeypatch.setenv("KESTREL_APPLE_MODELS", "1")
    monkeypatch.setenv("KESTREL_COREML_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / "stock" / stock
    graph = tmp_path / "apple" / alternate
    graph.parent.mkdir()
    graph.write_bytes(b"LFS pointer")
    assert p.apple_graph(kind, path) is None
    graph.write_bytes(bytes(100001))
    assert p.apple_graph(kind, path) == graph
    assert p.apple_graph("sam_dec", path) is None
    assert p.apple_graph(kind, path.with_name("custom.onnx")) is None
    coord = SimpleNamespace(effective_use_gpu=False, providers_for=lambda k: [CPU],
                            vendor_for=lambda *args: None, _register_session=lambda s: None)
    session = ResilientOnnxSession(kind, path, coord)
    assert session.get_providers() == [CPU]
    coord.effective_use_gpu = True
    session._rebuild()
    assert session.model_path_used == str(graph.resolve())
    assert session.get_providers() == MAC
    assert calls[-1][0][1]["MLComputeUnits"] == "CPUAndGPU"
    assert "ModelCacheDirectory" in calls[-1][0][1]
    session.fall_back_to_cpu()
    assert session.get_providers() == [CPU]
    assert session.model_path_used == str(path.resolve())
    monkeypatch.setenv("KESTREL_TOWER_DEVICE", "cpu")
    if kind == "bird_species":
        assert p.apple_graph(kind, path) is None
    monkeypatch.setenv("KESTREL_APPLE_MODELS", "0")
    assert p.apple_graph(kind, path) is None


@pytest.mark.parametrize("failure", ["load", "missing_provider", "run"])
def test_apple_model_failure_retries_stock_once(calls, tmp_path, monkeypatch, failure):
    from kestrel_analyzer.ml.resilient_session import ResilientOnnxSession

    monkeypatch.setenv("KESTREL_APPLE_MODELS", "1")
    graph = tmp_path / "apple" / "sam-encoder.onnx"
    graph.parent.mkdir()
    graph.write_bytes(bytes(100001))
    stock = tmp_path / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx"
    coord = SimpleNamespace(effective_use_gpu=True, providers_for=lambda k: [CPU],
                            vendor_for=lambda *args: None, _register_session=lambda s: None)

    def fail(*args):
        raise RuntimeError("Core ML failed")

    def build(path, providers, kind):
        calls.append(path)
        if path == str(stock.resolve()):
            assert providers == [CPU]
            return SimpleNamespace(run=lambda *args: "original")
        if failure == "load":
            fail()
        return SimpleNamespace(get_providers=lambda: [CPU] if failure == "missing_provider" else MAC, run=fail)

    monkeypatch.setattr(p, "build_session", build)
    session = ResilientOnnxSession("sam_enc", stock, coord)
    assert session.run(None, {}) == "original"
    assert session.run(None, {}) == "original"
    assert calls == [str(graph.resolve()), str(stock.resolve())]


@pytest.mark.parametrize("kind,stock,graph", [
    ("quality_v5", "model.onnx", "quality.onnx"),
    ("siglip_image", "siglip2_b16_image_int8.onnx", "siglip.onnx"),
])
def test_phase4_model_routing(calls, tmp_path, monkeypatch, kind, stock, graph):
    from kestrel_analyzer.ml.resilient_session import ResilientOnnxSession

    monkeypatch.setenv("KESTREL_APPLE_MODELS", "1")
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "1")
    monkeypatch.setenv("KESTREL_TOWER_DEVICE", "auto")
    monkeypatch.setenv("KESTREL_COREML_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / "stock" / stock
    alt = tmp_path / "apple" / graph
    alt.parent.mkdir()
    assert p.apple_graph(kind, path) is None
    alt.write_bytes(bytes(100001))
    coord = SimpleNamespace(effective_use_gpu=True, providers_for=lambda k: [CPU],
                            vendor_for=lambda *args: None, _register_session=lambda s: None)
    session = ResilientOnnxSession(kind, path, coord)
    assert session.model_path_used == str(alt.resolve())
    assert session.get_providers() == MAC
    assert "ModelCacheDirectory" in calls[-1][0][1]
    coord.effective_use_gpu = False
    session._rebuild()
    assert session.get_providers() == [CPU]
    assert session.model_path_used == str(path.resolve())
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "0")
    assert p.apple_graph(kind, path) is None
    (alt.parent / "sam-encoder.onnx").write_bytes(bytes(100001))
    assert p.apple_graph("sam_enc", path.with_name("sam_hq_vit_tiny_encoder.onnx"))
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "1")
    monkeypatch.setenv("KESTREL_TOWER_DEVICE", "cpu")
    monkeypatch.setenv("KESTREL_COREML_CPU_QUALITY", "1")
    assert p.apple_graph(kind, path) is None


def test_phase4_decoder_is_opt_in(calls, monkeypatch, tmp_path):
    from kestrel_analyzer.ml.resilient_session import ResilientOnnxSession
    import onnxruntime as ort

    monkeypatch.setenv("KESTREL_APPLE_MODELS", "1")
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "1")
    path = tmp_path / "speciesnet" / "sam_hq_vit_tiny_decoder.onnx"
    marker = tmp_path / "apple" / "parallel-sam.enabled"
    coord = SimpleNamespace(effective_use_gpu=True, providers_for=lambda k: [CPU],
                            vendor_for=lambda *args: None, _register_session=lambda s: None)
    session = ResilientOnnxSession("sam_dec", path, coord)
    assert not session.parallel_prompts
    marker.parent.mkdir()
    marker.touch()
    session._rebuild()
    assert session.parallel_prompts
    assert session.get_providers() == [CPU]
    cfg = p.placement_summary()[-1]["config"]
    assert p._session_options(ort, cfg).intra_op_num_threads == 6
    monkeypatch.setenv("KESTREL_APPLE_PHASE5", "0")
    session._rebuild()
    assert p.placement_summary()[-1]["config"]["kestrel.sam_threads"] == "3"
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "0")
    session._rebuild()
    assert not session.parallel_prompts
    monkeypatch.setenv("KESTREL_APPLE_PHASE4", "1")
    session.fall_back_to_cpu()
    assert not session.parallel_prompts
