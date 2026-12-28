"""Shared test fixtures for the Kestrel test suite."""

import json
import os
from pathlib import Path
import pytest
import pandas as pd
import sys

# Add analyzer to path so we can import kestrel_analyzer modules
sys.path.insert(0, str(Path(__file__).parent.parent))

from kestrel_analyzer.database import BASE_COLUMNS

# Frontend modules call the global T() from js/i18n.js. Tests that run them
# under Node get it from this prelude (vm contexts pass globalThis.T in).
# Forward slashes: Node reads backslashes in a quoted NODE_OPTIONS value as
# escapes, which mangles a Windows path (D:\a\... -> D:a...).
_NODE_PRELUDE = (Path(__file__).parent / "node_i18n_prelude.js").as_posix()
os.environ["NODE_OPTIONS"] = (os.environ.get("NODE_OPTIONS", "") + f' --require "{_NODE_PRELUDE}"').strip()

# Test runs must never send telemetry to the production analytics worker: each
# CI job starts with an empty settings file, so every run would add a new
# machine to the daily active user count. Tests that exercise the HTTP path
# clear this with monkeypatch.delenv and stub urlopen.
os.environ["KESTREL_TELEMETRY_DISABLED"] = "1"


@pytest.fixture(autouse=True)
def _overlap_state_in_tmp(tmp_path_factory, monkeypatch):
    """A simulated GPU failure must not switch photo overlap off for the person running the tests."""
    from kestrel_analyzer import overlap_guard
    path = tmp_path_factory.mktemp("overlap") / "photo_overlap.json"
    monkeypatch.setattr(overlap_guard, "_state_path", lambda: path)


# ============================================================================
# Fixtures for real image test sets
# ============================================================================

@pytest.fixture
def fixtures_dir():
    """Return path to the fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def set_a_path(fixtures_dir):
    """Path to set_a_fresh/ (4 CR3 images, 2 scenes, no analysis)."""
    return fixtures_dir / "test_sets" / "set_a_fresh"


@pytest.fixture
def set_b_paths(fixtures_dir):
    """Dict of {ext: path} for diverse RAW formats in set_b_formats/.

    Picks up any RAW sample that's actually checked in (or dropped in
    locally for manual testing). Extensions that don't appear in
    set_b_formats/ are silently skipped, so adding new format coverage
    doesn't require a fixture commit."""
    test_sets_dir = fixtures_dir / "test_sets" / "set_b_formats"
    result = {}
    extensions = [
        ".cr2", ".cr3",
        ".nef", ".nrw",
        ".arw", ".srw",
        ".dng",
        ".orf", ".rw2", ".pef", ".sr2",
        ".raf", ".x3f",
        ".3fr", ".fff",
        ".iiq", ".mos",
        ".rwl", ".erf",
        ".dcr", ".kdc",
        ".mef", ".mrw",
    ]
    if test_sets_dir.exists():
        for ext in extensions:
            for file in test_sets_dir.glob(f"*{ext}"):
                result[ext] = file
                break
            else:
                # Case-insensitive: some samples ship with upper-case extensions
                for file in test_sets_dir.glob(f"*{ext.upper()}"):
                    result[ext] = file
                    break
    return result


@pytest.fixture
def set_c_path(fixtures_dir):
    """Path to set_c_preanalyzed/ (4 CR3s with .kestrel/ dir)."""
    return fixtures_dir / "test_sets" / "set_c_preanalyzed"


@pytest.fixture
def set_c_kestrel_dir(set_c_path):
    """Path to set_c_preanalyzed/.kestrel/"""
    return set_c_path / ".kestrel"


@pytest.fixture
def set_d_path(fixtures_dir):
    """Path to set_d_jpeg_only/ (4 JPEG-only images)."""
    return fixtures_dir / "test_sets" / "set_d_jpeg_only"


@pytest.fixture
def set_e_path(fixtures_dir):
    """Path to set_e_raw_jpg_mix/ (RAW+JPG pairs)."""
    return fixtures_dir / "test_sets" / "set_e_raw_jpg_mix"


# ============================================================================
# Fixtures for synthetic test data
# ============================================================================

@pytest.fixture
def temp_kestrel_dir(tmp_path):
    """Create a temporary .kestrel directory with minimal CSV and JSON."""
    kestrel_dir = tmp_path / ".kestrel"
    kestrel_dir.mkdir()

    # Create empty CSV with just headers
    csv_path = kestrel_dir / "kestrel_database.csv"
    headers = ",".join(BASE_COLUMNS)
    csv_path.write_text(headers + "\n")

    # Create empty scenedata JSON
    scenedata_path = kestrel_dir / "kestrel_scenedata.json"
    scenedata_path.write_text(json.dumps({}, indent=2))

    # Create minimal metadata JSON
    metadata_path = kestrel_dir / "kestrel_metadata.json"
    metadata_path.write_text(json.dumps({
        "kestrel_version": "2.0.1",
        "analyzer_name": "test_analyzer",
        "analyzed_utc": "2026-01-01T00:00:00Z"
    }, indent=2))

    return kestrel_dir


@pytest.fixture
def sample_database():
    """Create a minimal Pandas DataFrame matching BASE_COLUMNS."""
    data = {col: [] for col in BASE_COLUMNS}
    return pd.DataFrame(data)


@pytest.fixture
def temp_output_dir(tmp_path):
    """Create a temporary directory for test output."""
    return tmp_path / "output"


@pytest.fixture(autouse=True)
def _isolate_photo_stats(tmp_path_factory, monkeypatch):
    """Opening a folder through the bridge records lifetime stats in app data;
    keep tests from writing to the real one."""
    try:
        import photo_stats
    except ImportError:  # a lane without the app modules on sys.path
        return
    d = tmp_path_factory.mktemp('photo-stats')
    monkeypatch.setattr(photo_stats, 'stats_dir', lambda: str(d))


@pytest.fixture(autouse=True)
def _isolate_enhanced_gpu(tmp_path_factory, monkeypatch):
    """A vendor session that fails in a test records the failure in the
    enhanced-GPU state file, and enough of them switch the mode off; keep
    tests away from the real file."""
    from kestrel_analyzer.ml import enhanced_gpu
    d = tmp_path_factory.mktemp('enhanced-gpu')
    monkeypatch.setattr(enhanced_gpu, '_user_dir', lambda: d)
    enhanced_gpu.reset_cache()
    yield
    enhanced_gpu.reset_cache()
