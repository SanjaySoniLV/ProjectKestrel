"""Integration tests for RAW image decoding via image_utils.py.

Uses fixtures in set_a_fresh/ (CR3), set_b_formats/ (diverse RAW), and set_d_jpeg_only/ (JPEG).
"""

import pytest
import numpy as np
import rawpy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import bundled_raw, raw_develop
from kestrel_analyzer.image_utils import read_image, read_image_for_pipeline
from kestrel_analyzer.exposure_compensation import (
    build_metered_detection_image,
    linear_u16_to_float,
)


pytestmark = pytest.mark.integration


class TestReadImage:
    """Tests for read_image() across RAW and JPEG formats."""

    def test_cr3_decodes_to_rgb_array(self, set_a_path):
        """CR3 from set_a → returns RGB array (H, W, 3)."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        img = read_image(str(cr3_files[0]))
        assert img is not None
        assert img.ndim == 3
        assert img.shape[2] == 3  # RGB
        assert img.dtype == np.uint8

    def test_cr3_dimensions_plausible(self, set_a_path):
        """Decoded CR3 has reasonable resolution (not tiny, not absurdly large)."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        img = read_image(str(cr3_files[0]))
        H, W = img.shape[:2]
        # Camera RAW images should be at least a few MP
        assert H > 1000 and W > 1000
        # And not absurdly huge
        assert H < 20000 and W < 20000

    def test_jpeg_decodes(self, set_d_path):
        """JPEG file → returns RGB array."""
        if not set_d_path.exists():
            pytest.skip(f"Fixture {set_d_path} not present")

        jpg_files = list(set_d_path.glob("*.JPG"))
        if not jpg_files:
            pytest.skip("No JPG files in set_d")

        img = read_image(str(jpg_files[0]))
        assert img is not None
        assert img.ndim == 3
        assert img.shape[2] == 3

    def test_invalid_file_returns_none(self, tmp_path):
        """Garbage file → returns None (no crash)."""
        bad_file = tmp_path / "garbage.cr3"
        bad_file.write_bytes(b"\x00" * 1000)

        result = read_image(str(bad_file))
        assert result is None

    def test_nonexistent_file_returns_none(self, tmp_path):
        """Nonexistent file → returns None."""
        result = read_image(str(tmp_path / "nonexistent.cr3"))
        assert result is None


class TestReadImageForPipeline:
    """Tests for read_image_for_pipeline() — keeps RawPy open for re-use."""

    def test_cr3_returns_none_and_raw_obj(self, set_a_path):
        """CR3 → returns (None, RawPy object)."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        rgb, raw_obj = read_image_for_pipeline(str(cr3_files[0]))
        try:
            assert rgb is None  # First element is None for RAW
            assert raw_obj is not None
        finally:
            if raw_obj is not None:
                raw_obj.close()

    @pytest.mark.parametrize("ext", [".cr2", ".cr3"])
    def test_bundled_library_reads_the_same_data_as_rawpy(self, set_b_paths, ext, monkeypatch):
        """Canon files are read by the bundled library, and match rawpy exactly."""
        if ext not in set_b_paths:
            pytest.skip(f"No {ext} fixture")
        if not bundled_raw.available():
            pytest.skip("native libraries not built (python tools/build_native.py)")
        monkeypatch.setattr(bundled_raw, "_verdicts", {})
        path = str(set_b_paths[ext])

        _, ours = read_image_for_pipeline(path)
        assert isinstance(ours, bundled_raw.BundledRaw)
        with ours, rawpy.imread(path) as theirs:
            assert bundled_raw.same_decode(ours, theirs)
            np.testing.assert_array_equal(
                raw_develop.develop_linear(ours, path), raw_develop.develop_linear(theirs, path)
            )

    def test_damaged_file_raises_what_rawpy_raises(self, set_b_paths, tmp_path):
        if ".cr2" not in set_b_paths:
            pytest.skip("No .cr2 fixture")
        cut = tmp_path / "cut.CR2"
        cut.write_bytes(set_b_paths[".cr2"].read_bytes()[:-2_000_000])
        with pytest.raises(rawpy.LibRawError):
            _, raw = read_image_for_pipeline(str(cut))
            raw.raw_image_visible  # noqa: B018  (rawpy unpacks on first access)

    def test_jpeg_returns_array_and_none(self, set_d_path):
        """JPEG → returns (array, None)."""
        if not set_d_path.exists():
            pytest.skip(f"Fixture {set_d_path} not present")

        jpg_files = list(set_d_path.glob("*.JPG"))
        if not jpg_files:
            pytest.skip("No JPG files in set_d")

        rgb, raw_obj = read_image_for_pipeline(str(jpg_files[0]))
        assert rgb is not None
        assert raw_obj is None
        assert rgb.ndim == 3
        assert rgb.shape[2] == 3

    def test_invalid_file_raises_unsupported(self, tmp_path):
        """Invalid RAW → raises LibRaw's own "unsupported" error.

        This used to assert ``(None, None)``. The contract changed so that
        the pipeline can report *why* a decode failed; the invalid-RAW case
        is still covered, now by the exception it produces.
        """
        bad_file = tmp_path / "garbage.cr3"
        bad_file.write_bytes(b"\x00" * 1000)

        with pytest.raises(rawpy.LibRawFileUnsupportedError):
            read_image_for_pipeline(str(bad_file))


class TestDiverseRAWFormats:
    """Tests across all RAW formats in set_b_formats/."""

    def test_all_formats_decode(self, set_b_paths):
        """Every fixture in set_b_formats successfully decodes."""
        if not set_b_paths:
            pytest.skip("No set_b_formats fixtures")

        for ext, path in set_b_paths.items():
            img = read_image(str(path))
            assert img is not None, f"Failed to decode {ext}: {path}"
            assert img.ndim == 3, f"{ext}: wrong shape"
            assert img.shape[2] == 3, f"{ext}: not RGB"


class TestBuildMeteredDetectionImage:
    """Tests for build_metered_detection_image() — pipeline-level RAW decode."""

    def test_cr3_returns_expected_tuple(self, set_a_path):
        """CR3 → (metered8, meter_scale, debug_dict, noauto_linear) 4-tuple."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        _, raw_obj = read_image_for_pipeline(str(cr3_files[0]))
        if raw_obj is None:
            pytest.skip("Could not open RAW file")

        try:
            metered8, meter_scale, debug, noauto_linear = build_metered_detection_image(raw_obj)
            assert metered8 is not None
            assert metered8.dtype == np.uint8
            assert metered8.shape[2] == 3  # RGB
            assert isinstance(meter_scale, float)
            assert isinstance(debug, dict)
            assert noauto_linear is not None
            assert noauto_linear.dtype == np.uint16
        finally:
            raw_obj.close()

    def test_native_develop_matches_libraw(self, set_a_path):
        """The native develop gives LibRaw's image, and is the one the pipeline uses."""
        cr3_files = sorted(set_a_path.glob("*.CR3")) if set_a_path.exists() else []
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")
        if not raw_develop.available():
            pytest.skip("native library not built (python tools/build_native.py)")

        with rawpy.imread(str(cr3_files[0])) as raw_obj:
            native = raw_develop.develop_linear(raw_obj, cr3_files[0])
            _, scale, _, used = build_metered_detection_image(raw_obj, str(cr3_files[0]))
            _, libraw_scale, _, libraw = build_metered_detection_image(raw_obj)
        assert native is not None
        np.testing.assert_array_equal(used, native)
        assert native.shape == libraw.shape
        # A few pixels differ where a floating-point tie in AHD breaks the other way.
        assert np.count_nonzero((native != libraw).any(axis=2)) < native.shape[0] * native.shape[1] * 1e-4
        assert scale == pytest.approx(libraw_scale, rel=1e-5)

    def test_meter_scale_in_valid_range(self, set_a_path):
        """meter_scale is clamped to [0.25, 8.0]."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        _, raw_obj = read_image_for_pipeline(str(cr3_files[0]))
        if raw_obj is None:
            pytest.skip("Could not open RAW file")

        try:
            _, meter_scale, _, _ = build_metered_detection_image(raw_obj)
            assert 0.25 <= meter_scale <= 8.0
        finally:
            raw_obj.close()

    def test_noauto_linear_in_zero_one_range(self, set_a_path):
        """noauto_linear converts to float32 in the [0, 1] range."""
        if not set_a_path.exists():
            pytest.skip(f"Fixture {set_a_path} not present")

        cr3_files = list(set_a_path.glob("*.CR3"))
        if not cr3_files:
            pytest.skip("No CR3 files in set_a_fresh")

        _, raw_obj = read_image_for_pipeline(str(cr3_files[0]))
        if raw_obj is None:
            pytest.skip("Could not open RAW file")

        try:
            _, _, _, noauto_linear = build_metered_detection_image(raw_obj)
            as_float = linear_u16_to_float(noauto_linear)
            assert as_float.dtype == np.float32
            assert as_float.min() >= 0.0
            assert as_float.max() <= 1.0
        finally:
            raw_obj.close()
