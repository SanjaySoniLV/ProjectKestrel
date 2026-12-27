"""Unit tests for the post-exclusion projection that builds the `expected`
body for POST /v1/perches. Server-side per-image / user-wide quota gating
relies on this body being accurate after the user de-selects scenes from
the upload dialog."""

import time

import pytest

from perch_uploader import (
    PerchKestrelUploader,
    PerchPreflight,
    PerchPreflightScene,
    project_expected_after_exclusion,
)


def _scene(sid: str, exports: int, crops: int, total_bytes: int) -> PerchPreflightScene:
    return PerchPreflightScene(
        scene_id=sid,
        title=f"scene {sid}",
        capture_time_ms=None,
        image_count=exports if exports else crops,
        export_count=exports,
        crop_count=crops,
        total_bytes=total_bytes,
        top_quality=None,
    )


def _preflight(*scenes: PerchPreflightScene) -> PerchPreflight:
    return PerchPreflight(
        scene_count=len(scenes),
        image_count=sum(s.image_count for s in scenes),
        export_count=sum(s.export_count for s in scenes),
        crop_count=sum(s.crop_count for s in scenes),
        total_bytes=sum(s.total_bytes for s in scenes),
        file_count=sum(s.export_count + s.crop_count for s in scenes),
        scenes=list(scenes),
    )


class TestProjectExpectedAfterExclusion:
    def test_no_preflight_returns_zeros(self):
        # Old code paths or unusual flows may not have a cached preflight; the
        # server then falls back to legacy count-only check.
        got = project_expected_after_exclusion(None, ())
        assert got == {
            "totalBytes": 0,
            "exportCount": 0,
            "cropCount": 0,
            "fileCount": 0,
        }

    def test_no_exclusions_sums_full_preflight(self):
        pf = _preflight(
            _scene("1", exports=2, crops=3, total_bytes=1_000_000),
            _scene("2", exports=4, crops=0, total_bytes=2_500_000),
        )
        got = project_expected_after_exclusion(pf, ())
        assert got["totalBytes"] == 3_500_000
        assert got["exportCount"] == 6
        assert got["cropCount"] == 3
        assert got["fileCount"] == 9  # exports + crops

    def test_excluding_a_scene_subtracts_its_totals(self):
        pf = _preflight(
            _scene("1", exports=2, crops=3, total_bytes=1_000_000),
            _scene("2", exports=4, crops=0, total_bytes=2_500_000),
        )
        got = project_expected_after_exclusion(pf, ["2"])
        assert got["totalBytes"] == 1_000_000
        assert got["exportCount"] == 2
        assert got["cropCount"] == 3
        assert got["fileCount"] == 5

    def test_excluding_every_scene_yields_zeros(self):
        pf = _preflight(
            _scene("1", exports=2, crops=3, total_bytes=1_000_000),
            _scene("2", exports=4, crops=0, total_bytes=2_500_000),
        )
        got = project_expected_after_exclusion(pf, ["1", "2"])
        assert got == {
            "totalBytes": 0,
            "exportCount": 0,
            "cropCount": 0,
            "fileCount": 0,
        }

    def test_excluded_id_normalised_to_string(self):
        # The uploader stores excluded scene ids as strings but a caller
        # (or older JS bridge build) might pass ints; helper must coerce.
        pf = _preflight(_scene("42", exports=1, crops=0, total_bytes=500))
        got = project_expected_after_exclusion(pf, [42])  # type: ignore[list-item]
        assert got["totalBytes"] == 0
        assert got["exportCount"] == 0


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs a settable local time zone")
@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Kolkata"])
def test_upload_sends_the_cameras_own_clock(tmp_path, monkeypatch, zone):
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        kestrel = tmp_path / ".kestrel"
        (kestrel / "export").mkdir(parents=True)
        # The third is the numeric form of older databases, a real moment.
        written = ["2026-05-02T07:31:05", "2026-05-02T07:30:00+09:00", str(int(time.mktime((2026, 5, 2, 7, 45, 0, 0, 0, -1)) * 1000))]
        lines = ["filename,scene_count,export_path,quality,capture_time,crops_json"]
        for i, text in enumerate(written):
            (kestrel / "export" / f"{i}.jpg").write_bytes(b"jpg")
            lines.append(f"{i}.jpg,1,.kestrel/export/{i}.jpg,0.5,{text},[]")
        (kestrel / "kestrel_database.csv").write_text("\n".join(lines), encoding="utf-8")

        uploader = PerchKestrelUploader("https://perch.invalid", "token")
        sent = {}

        class Stop(Exception):
            pass

        def post(url, **kwargs):
            sent.update(kwargs["json"])
            raise Stop

        monkeypatch.setattr(uploader.s, "post", post)
        with pytest.raises(Stop):
            uploader.run(tmp_path)
        assert sent["captureClock"] == "camera"

        payload, _ = uploader._build_presign_payload(uploader._cached_rows, uploader._cached_scenedata, tmp_path)
    finally:
        monkeypatch.undo()
        time.tzset()
    scene = payload["scenes"][0]
    # 07:30, 07:31:05 and 07:45 on May 2, 2026, read as UTC in every zone.
    assert scene["captureTimeMs"] == 1777707000000
    assert sorted(e["captureTimeMs"] for e in scene["exports"]) == [1777707000000, 1777707065000, 1777707900000]
