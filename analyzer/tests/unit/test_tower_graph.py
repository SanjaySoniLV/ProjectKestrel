"""Tower graph selection: DirectML -> the fp16 wdq16 graph + QDQ folding, everything
else -> the dynamic-int8 graph, and a failed GPU build -> the int8 graph on CPU."""

import pytest

from kestrel_analyzer.ml import providers as P
from kestrel_analyzer.ml.resilient_session import ResilientOnnxSession

DML = ["DmlExecutionProvider", "CPUExecutionProvider"]
COREML = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
CPU = ["CPUExecutionProvider"]


@pytest.fixture
def graphs(tmp_path):
    cpu = tmp_path / "tower_int8.onnx"
    gpu = tmp_path / "tower_wdq16.onnx"
    for p in (cpu, gpu):
        p.write_bytes(b"\0" * (P._MIN_GRAPH_BYTES + 1))
    return cpu, gpu


def test_dml_gets_gpu_graph_and_fold_config(graphs):
    cpu, gpu = graphs
    path, provs, cfg = P.tower_graph(DML, cpu, gpu)
    assert path == str(gpu)
    assert provs == DML
    assert cfg == {"session.disable_quant_qdq": "1"}


def test_dml_provider_with_options_tuple(graphs):
    cpu, gpu = graphs
    provs_in = [("DmlExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"]
    path, provs, cfg = P.tower_graph(provs_in, cpu, gpu)
    assert path == str(gpu) and provs == provs_in and cfg


@pytest.mark.parametrize("provs_in", [CPU, COREML])
def test_cpu_and_coreml_get_int8_graph(graphs, provs_in):
    cpu, gpu = graphs
    path, provs, cfg = P.tower_graph(provs_in, cpu, gpu)
    assert path == str(cpu)
    assert provs == provs_in
    assert cfg == {}


def test_dml_without_gpu_graph_runs_int8_on_cpu(graphs, tmp_path):
    cpu, _ = graphs
    stub = tmp_path / "lfs_stub.onnx"
    stub.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
    for missing in (None, tmp_path / "absent.onnx", stub):
        path, provs, cfg = P.tower_graph(DML, cpu, missing)
        assert (path, provs, cfg) == (str(cpu), CPU, {})


def test_tower_device_policy_defaults():
    assert P.tower_use_gpu("DmlExecutionProvider", "auto") is True
    assert P.tower_use_gpu("CoreMLExecutionProvider", "auto") is False
    assert P.tower_use_gpu("CoreMLExecutionProvider", "gpu") is True
    assert P.tower_use_gpu("DmlExecutionProvider", "cpu") is False


class _Coord:
    def __init__(self, providers):
        self.providers = providers
        self.sessions = []

    def providers_for(self, kind, model_path=None):
        return list(self.providers)

    def _register_session(self, s):
        self.sessions.append(s)


class _FakeSession:
    def __init__(self, path, providers):
        self.path, self.providers = path, providers

    def get_providers(self):
        return list(self.providers)


def _fake_build(calls, fail_on=None):
    def build(model_path, providers, kind="", config=None):
        calls.append((model_path, list(providers), dict(config or {})))
        if fail_on and model_path.endswith(fail_on):
            raise RuntimeError("DML device lost while building")
        return _FakeSession(model_path, providers)
    return build


def test_resilient_session_uses_gpu_graph_on_dml(graphs, monkeypatch):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls))
    s = ResilientOnnxSession("bird_species", cpu, _Coord(DML), gpu_model_path=gpu)
    assert calls == [(str(gpu.resolve()), DML, {"session.disable_quant_qdq": "1"})]
    assert s.model_path_used == str(gpu.resolve())


def test_resilient_session_cpu_uses_int8_graph(graphs, monkeypatch):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls))
    ResilientOnnxSession("siglip_image", cpu, _Coord(CPU), gpu_model_path=gpu)
    assert calls == [(str(cpu.resolve()), CPU, {})]


def test_resilient_session_gpu_failure_falls_back_to_int8_cpu(graphs, monkeypatch):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls, fail_on=gpu.name))
    s = ResilientOnnxSession("bird_species", cpu, _Coord(DML), gpu_model_path=gpu)
    assert [c[0] for c in calls] == [str(gpu.resolve()), str(cpu.resolve())]
    assert calls[1] == (str(cpu.resolve()), CPU, {})
    assert s.get_providers() == CPU
    assert s.model_path_used == str(cpu.resolve())


def test_resilient_session_cpu_failure_propagates(graphs, monkeypatch):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls, fail_on=cpu.name))
    with pytest.raises(RuntimeError):
        ResilientOnnxSession("bird_species", cpu, _Coord(CPU), gpu_model_path=gpu)
    assert len(calls) == 1


@pytest.mark.parametrize("provs_in, used", [(DML, "gpu"), (CPU, "cpu"), (COREML, "cpu")])
def test_half_precision_copy_is_used_on_directml_only(graphs, monkeypatch, provs_in, used):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls))
    ResilientOnnxSession("detector", cpu, _Coord(provs_in), gpu_model_path=gpu, gpu_graph_optional=True)
    assert calls == [(str((gpu if used == "gpu" else cpu).resolve()), provs_in, {})]


def test_rejected_or_missing_half_precision_copy_keeps_the_gpu(graphs, tmp_path, monkeypatch):
    cpu, gpu = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls, fail_on=gpu.name))
    s = ResilientOnnxSession("detector", cpu, _Coord(DML), gpu_model_path=gpu, gpu_graph_optional=True)
    assert calls == [(str(gpu.resolve()), DML, {}), (str(cpu.resolve()), DML, {})]
    assert s.model_path_used == str(cpu.resolve())
    calls.clear()
    ResilientOnnxSession("detector", cpu, _Coord(DML), gpu_model_path=tmp_path / "absent.onnx", gpu_graph_optional=True)
    assert calls == [(str(cpu.resolve()), DML, {})]


def test_half_precision_path():
    assert P.half_precision_path("models/quality/model.onnx").name == "model_fp16.onnx"


def test_non_tower_session_unchanged(graphs, monkeypatch):
    cpu, _ = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls))
    ResilientOnnxSession("detector", cpu, _Coord(DML))
    assert calls == [(str(cpu.resolve()), DML, {})]


def test_both_towers_follow_the_gpu(monkeypatch):
    from kestrel_analyzer.ml import provider_coordinator as pc
    from kestrel_analyzer.ml import providers as prov
    monkeypatch.setattr(prov, "tower_device_setting", lambda: "auto")
    coord = pc.ProviderCoordinator(user_gpu_enabled=True)
    coord._state = pc.ProviderState.GPU
    monkeypatch.setattr("kestrel_analyzer.ml.GPU_EP", "DmlExecutionProvider")
    monkeypatch.setattr(pc, "gpu_providers", lambda: ["DmlExecutionProvider", "CPUExecutionProvider"])
    for kind in ("bird_species", "siglip_image"):
        assert coord.providers_for(kind) == ["DmlExecutionProvider", "CPUExecutionProvider"]


def test_wdq_cpu_graph_has_its_weights_folded_at_load(graphs, tmp_path, monkeypatch):
    _, gpu = graphs
    cpu = tmp_path / "siglip_wdq.onnx"
    cpu.write_bytes(b"x")
    fold = {"session.disable_quant_qdq": "1"}
    assert P.tower_graph(CPU, cpu, gpu) == (str(cpu), CPU, fold)
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build(calls, fail_on=gpu.name))
    ResilientOnnxSession("siglip_image", cpu, _Coord(DML), gpu_model_path=gpu)
    assert calls == [(str(gpu.resolve()), DML, fold), (str(cpu.resolve()), CPU, fold)]


@pytest.mark.parametrize("gpu_ep, sam_on_gpu", [
    ("CoreMLExecutionProvider", False),
    ("DmlExecutionProvider", True),
])
def test_sam_is_pinned_to_cpu_only_on_coreml(monkeypatch, gpu_ep, sam_on_gpu):
    """SAM-HQ splits into many CoreML/CPU partitions and is ~12x slower on CoreML than
    on the CPU, so it runs on CPU on macOS; the detector and quality model keep CoreML.
    DirectML is unaffected."""
    from kestrel_analyzer.ml import provider_coordinator as pc
    from kestrel_analyzer.ml import providers as prov
    monkeypatch.setattr(prov, "tower_device_setting", lambda: "auto")
    coord = pc.ProviderCoordinator(user_gpu_enabled=True)
    coord._state = pc.ProviderState.GPU
    gpu = [gpu_ep, "CPUExecutionProvider"]
    monkeypatch.setattr("kestrel_analyzer.ml.GPU_EP", gpu_ep)
    monkeypatch.setattr(pc, "gpu_providers", lambda: gpu)
    for kind in ("sam_enc", "sam_dec"):
        assert coord.providers_for(kind) == (gpu if sam_on_gpu else ["CPUExecutionProvider"])
    assert coord.providers_for("detector") == gpu
    assert coord.providers_for("quality") == gpu


def test_placement_parses_utf16_ort_log():
    # ORT logs to fd 2 as UTF-16LE on Windows; the captured bytes must still parse.
    line = "[V:onnxruntime:, session_state.cc:1310] All nodes placed on [DmlExecutionProvider]. Number of nodes: 1"
    assert P.parse_placement(P._decode_ort_log(line.encode("utf-16-le"))) == {"DmlExecutionProvider": 1}
    assert P.parse_placement(P._decode_ort_log(line.encode("utf-8"))) == {"DmlExecutionProvider": 1}


def test_cuda_gets_gpu_graph_on_modal(tmp_path):
    # Modal patch: the cloud T4 runs the wdq16 tower graph on CUDA EP.
    from kestrel_analyzer.ml.providers import GPU_GRAPH_SESSION_CONFIG, tower_graph

    cpu = tmp_path / "t_int8.onnx"
    gpu = tmp_path / "t_wdq16.onnx"
    cpu.write_bytes(b"x" * 200_000)
    gpu.write_bytes(b"x" * 200_000)
    path, provs, cfg = tower_graph(["CUDAExecutionProvider", "CPUExecutionProvider"], cpu, gpu)
    assert path == str(gpu)
    assert provs == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    assert cfg == GPU_GRAPH_SESSION_CONFIG


def _fake_build_failing_on(calls, failing_providers):
    def build(model_path, providers, kind="", config=None):
        calls.append((model_path, list(providers), dict(config or {})))
        if list(providers) == list(failing_providers):
            raise RuntimeError("DmlGraphFusionHelper.cpp(614) 80004005 Unspecified error")
        return _FakeSession(model_path, providers)
    return build


class _NotingCoord(_Coord):
    def __init__(self, providers):
        super().__init__(providers)
        self.cpu_notes = []

    def note_cpu_component(self, kind, reason):
        self.cpu_notes.append((kind, reason))


def test_non_tower_gpu_build_failure_falls_back_to_cpu(graphs, monkeypatch):
    # A driver can reject the graph while the session is created, before any run.
    cpu, _ = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build_failing_on(calls, DML))
    coord = _NotingCoord(DML)
    s = ResilientOnnxSession("quality", cpu, coord)
    assert [c[1] for c in calls] == [DML, CPU]
    assert s.get_providers() == CPU
    assert s.model_path_used == str(cpu.resolve())
    assert [k for k, _ in coord.cpu_notes] == ["quality"]


def test_non_tower_cpu_build_failure_propagates(graphs, monkeypatch):
    cpu, _ = graphs
    calls = []
    monkeypatch.setattr(P, "build_session", _fake_build_failing_on(calls, CPU))
    with pytest.raises(RuntimeError):
        ResilientOnnxSession("quality", cpu, _NotingCoord(CPU))
    assert len(calls) == 1

