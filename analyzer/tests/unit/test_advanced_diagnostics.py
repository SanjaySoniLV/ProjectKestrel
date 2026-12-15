"""Advanced diagnostics: the comparison, the run plan, the report, and the bundled reference."""
import json
import time

import pytest

import advanced_diagnostics as diag
import analysis_options
import diagnostics_bridge
from kestrel_analyzer.config import PIPELINE_VERSION

pytestmark = pytest.mark.unit


def _result(**over):
    base = {
        "rows": 1, "species": "Yellow-headed Blackbird", "species_confidence": 0.995,
        "detections": [{"score": 0.907, "box": [0.58, 0.61, 0.74, 0.85]}],
        "animal_score": 0.995, "quality_base": 0.108, "head_visible": 0.43, "occluded": 0.08,
        "exposure_subject_stops": -0.17,
        "embeddings": {"bioclip": [1.0, 0.0, 0.0], "siglip": [0.0, 1.0, 0.0], "siglip_frame": [0.0, 0.0, 1.0]},
    }
    base.update(over)
    return base


def _statuses(checks):
    return {c["step"]: c["status"] for c in checks}


def test_identical_results_pass_every_step():
    checks = diag.compare({"result": _result(), "error_count": 0}, _result(), threshold=0.15)
    assert set(_statuses(checks).values()) == {"ok"}
    assert {"Find subjects", "Name the species", "Outline the subject", "Score sharpness",
            "Head and occlusion", "Smart search", "Is it an animal?", "Read the photo"} == set(_statuses(checks))


def test_detector_finding_nothing_fails_and_says_what_the_reference_finds():
    run = {"result": _result(detections=[]), "error_count": 0}
    checks = diag.compare(run, _result(), threshold=0.15)
    found = [c for c in checks if c["step"] == "Find subjects"][0]
    assert found["status"] == "failed"
    assert "found no subjects" in found["detail"] and "0.907" in found["detail"]
    # Later models had nothing to work on, so they are not graded.
    assert "Name the species" not in _statuses(checks)


def test_small_drift_differs_and_a_wrong_species_fails():
    run = {"result": _result(quality_base=0.2, species="Red-winged Blackbird",
                             embeddings={"bioclip": [0.95, 0.31, 0.0], "siglip": [0.0, 1.0, 0.0]}),
           "error_count": 0}
    got = _statuses(diag.compare(run, _result(), threshold=0.15))
    assert got["Score sharpness"] == "differs"
    assert got["Name the species"] == "failed"


def test_reference_detections_below_the_users_threshold_are_not_expected():
    ref = _result(detections=[{"score": 0.12, "box": [0.1, 0.1, 0.2, 0.2]}])
    run = {"result": _result(detections=[]), "error_count": 0}
    assert _statuses(diag.compare(run, ref, threshold=0.5))["Find subjects"] == "ok"


def test_a_run_that_wrote_nothing_fails_with_its_error():
    checks = diag.compare({"result": {"rows": 0}, "fatal": "RuntimeError: model load"}, _result(), 0.15)
    assert checks == [{"step": "Analyse the photo", "model": "pipeline", "status": "failed",
                       "detail": "RuntimeError: model load"}]


def test_run_plans_cpu_only_without_a_gpu_provider_and_scrubs_the_temp_folder(monkeypatch, tmp_path):
    seen = []

    def fake_analyse(work_root, *, use_gpu, detector, settings, cancel_event=None):
        seen.append((use_gpu, detector))
        return {"device": "cpu", "detector": detector, "result": _result(),
                "error_count": 0, "log": [{"folder": str(work_root / "cpu")}]}

    photo = tmp_path / "reference.CR3"
    photo.write_bytes(b"raw")
    ref = {"photo_sha256": diag._sha256(photo),
           "results": {diag.reference_key(d, False): _result() for d in analysis_options.DETECTORS}}
    (tmp_path / "reference.json").write_text(json.dumps(ref))
    monkeypatch.setattr(diag, "REFERENCE_DIR", tmp_path)
    monkeypatch.setattr(diag, "analyse_reference", fake_analyse)
    monkeypatch.setattr(diag, "_available_providers", lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(diag, "_gpu_hardware", lambda: {})

    report = diag.run_diagnostics({"bird_regions": ["EU"]}, "7.4.0")

    assert seen == [(False, d) for d in analysis_options.DETECTORS]
    assert report["verdict"] == "ok"
    assert report["reference"]["photo_intact"] is True
    assert report["checks"][-1]["status"] == "skipped"
    assert report["settings"]["bird_regions"] == ["EU"]
    assert "kestrel_diagnostics_" not in json.dumps(report)
    assert "<diagnostics>" in json.dumps(report)
    text = diag.report_text(report)
    assert text.startswith("=== Kestrel advanced diagnostics (ok) ===")
    assert len(text) <= diag.MAX_REPORT_TEXT_CHARS + 100


def test_options_from_settings_matches_the_analysis_defaults_and_clamps():
    assert analysis_options.options_from_settings({}) == {
        "detection_threshold": 0.15, "scene_time_threshold": 1.0, "scene_break_gap_seconds": 0.0,
        "mask_threshold": 0.5, "max_bird_crops": 10, "parallel_prefetch": 3, "detector_name": "mdv5a"}
    opts = analysis_options.options_from_settings(
        {"detection_threshold": 5, "wildlife_model_mode": "fast", "max_bird_crops": "x", "parallel_prefetch": 9})
    assert opts["detection_threshold"] == 0.99 and opts["detector_name"] == "mdv1000-cedar"
    assert opts["max_bird_crops"] == 10 and opts["parallel_prefetch"] == 5


def test_only_a_recent_report_is_attached_to_a_bug_report(monkeypatch):
    report = {"verdict": "failed", "checks": [{"step": "Find subjects", "status": "failed"}]}
    monkeypatch.setitem(diagnostics_bridge._state, "report", report)
    monkeypatch.setitem(diagnostics_bridge._state, "finished_monotonic", time.monotonic())
    assert "advanced diagnostics (failed)" in diagnostics_bridge.latest_report_text()
    monkeypatch.setitem(diagnostics_bridge._state, "finished_monotonic",
                        time.monotonic() - diagnostics_bridge.REPORT_MAX_AGE_SEC - 1)
    assert diagnostics_bridge.latest_report_text() == ""


def test_bundled_reference_matches_the_photo_and_the_pipeline_version():
    photo = diag.REFERENCE_DIR / diag.REFERENCE_PHOTO
    if photo.stat().st_size < 1_000_000:
        pytest.skip("reference photo is a Git LFS pointer")
    ref = diag.load_reference()
    assert ref["photo_sha256"] == diag._sha256(photo)
    assert ref["built_with"]["pipeline_version"] == PIPELINE_VERSION, (
        "rebuild it: python tools/build_diagnostics_reference.py")
    for det in analysis_options.DETECTORS:
        for preview in (False, True):
            assert ref["results"][diag.reference_key(det, preview)]["detections"]


def test_a_cancelled_run_is_not_graded_and_a_damaged_photo_fails(monkeypatch, tmp_path):
    def fake_analyse(work_root, *, use_gpu, detector, settings, cancel_event=None):
        return {"device": "cpu", "detector": detector, "cancelled": True, "result": {"rows": 0}}

    (tmp_path / "reference.CR3").write_bytes(b"stub")
    (tmp_path / "reference.json").write_text(json.dumps({"photo_sha256": "0" * 64, "results": {}}))
    monkeypatch.setattr(diag, "REFERENCE_DIR", tmp_path)
    monkeypatch.setattr(diag, "analyse_reference", fake_analyse)
    monkeypatch.setattr(diag, "_available_providers", lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(diag, "_gpu_hardware", lambda: {})

    report = diag.run_diagnostics({}, "7.4.0")

    assert report["cancelled"] is True
    assert [c["step"] for c in report["checks"]] == ["Reference files"]
    assert report["runs"] == []
    report["finished_monotonic"] = None
    monkeypatch.setitem(diagnostics_bridge._state, "report", report)
    monkeypatch.setitem(diagnostics_bridge._state, "finished_monotonic", time.monotonic())
    assert diagnostics_bridge.latest_report_text() == ""


# ── Settings card: offer to turn off the GPU (js/diagnostics.js, under node) ──

def _gpu_only_failure(checks):
    import os
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node runtime available")
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "js", "diagnostics.js")
    script = (
        "const fs = require('fs'); global.window = global; global.T = (s) => s;"
        "global.document = { getElementById: () => null, createElement: () => ({}) };"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "console.log(JSON.stringify(window.KestrelDiagnostics.gpuOnlyFailure(JSON.parse(process.argv[2]))));"
    )
    res = subprocess.run([node, "-e", script, js, json.dumps(checks)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _c(device, status):
    return {"step": "Find subjects", "model": "MegaDetector", "device": device, "status": status}


def test_gpu_off_is_offered_when_only_the_gpu_fails():
    assert _gpu_only_failure([_c("CPU", "ok"), _c("CPU", "differs"), _c("GPU", "failed"), _c("GPU", "ok")]) is True


@pytest.mark.parametrize("checks", [
    [_c("CPU", "ok"), _c("GPU", "ok")],
    [_c("CPU", "ok"), _c("GPU", "differs")],
    [_c("CPU", "failed"), _c("GPU", "failed")],
    [_c("GPU", "failed")],
    [{"step": "GPU analysis", "model": "DmlExecutionProvider", "status": "skipped"}, _c("CPU", "ok")],
])
def test_gpu_off_is_not_offered_otherwise(checks):
    assert _gpu_only_failure(checks) is False
