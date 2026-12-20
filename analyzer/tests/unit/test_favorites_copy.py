"""Unit tests for Api.copy_favorites_to_folder (favorites_bridge.py)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import api_bridge
import favorites_bridge


pytestmark = pytest.mark.unit


@pytest.fixture
def api():
    return api_bridge.Api()


@pytest.fixture
def shoot(tmp_path):
    """A shoot folder with RAW+JPEG pairs and a sidecar, plus an empty destination."""
    src = tmp_path / "shoot"
    src.mkdir()
    (src / "IMG_001.CR3").write_bytes(b"RAW1")
    (src / "IMG_001.JPG").write_bytes(b"JPG1")
    (src / "IMG_001.CR3.xmp").write_bytes(b"XMP1")
    (src / "IMG_002.CR3").write_bytes(b"RAW2")
    (src / "IMG_002.jpg").write_bytes(b"JPG2")
    (src / "IMG_003.CR3").write_bytes(b"RAW3")
    dest = tmp_path / "picks"
    dest.mkdir()
    return src, dest


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


class TestCopyFavorites:
    def test_copies_main_and_companions_and_keeps_sources(self, api, shoot):
        src, dest = shoot
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert res["success"] is True
        assert res["transferred"] == ["IMG_001.CR3"]
        assert res["files"] == 3
        assert _names(dest) == ["IMG_001.CR3", "IMG_001.CR3.xmp", "IMG_001.JPG"]
        assert (dest / "IMG_001.JPG").read_bytes() == b"JPG1"
        # Copy is the default: the originals stay put.
        assert (src / "IMG_001.CR3").exists() and (src / "IMG_001.JPG").exists()

    def test_only_requested_photos_are_copied(self, api, shoot):
        src, dest = shoot
        api.copy_favorites_to_folder(str(src), ["IMG_002.CR3"], str(dest))
        assert _names(dest) == ["IMG_002.CR3", "IMG_002.jpg"]

    def test_move_removes_sources(self, api, shoot):
        src, dest = shoot
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest), True)
        assert res["success"] is True and res["move"] is True
        assert _names(dest) == ["IMG_001.CR3", "IMG_001.CR3.xmp", "IMG_001.JPG"]
        assert not (src / "IMG_001.CR3").exists()
        assert not (src / "IMG_001.JPG").exists()
        assert not (src / "IMG_001.CR3.xmp").exists()
        assert (src / "IMG_002.CR3").exists()

    def test_rerun_into_same_folder_is_a_no_op(self, api, shoot):
        src, dest = shoot
        api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert res["success"] is True
        assert res["already"] == ["IMG_001.CR3"]
        assert res["transferred"] == [] and res["files"] == 0
        assert _names(dest) == ["IMG_001.CR3", "IMG_001.CR3.xmp", "IMG_001.JPG"]

    def test_different_file_with_same_name_is_never_overwritten(self, api, shoot):
        src, dest = shoot
        (dest / "IMG_001.CR3").write_bytes(b"SOMEONE ELSE'S PHOTO")
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert res["success"] is True
        assert (dest / "IMG_001.CR3").read_bytes() == b"SOMEONE ELSE'S PHOTO"
        # The whole photo gets one suffix, so RAW, JPEG and sidecar stay a set.
        assert res["renamed"] == [{"filename": "IMG_001.CR3", "to": "IMG_001-2.CR3"}]
        assert (dest / "IMG_001-2.CR3").read_bytes() == b"RAW1"
        assert (dest / "IMG_001-2.JPG").read_bytes() == b"JPG1"
        assert (dest / "IMG_001-2.CR3.xmp").read_bytes() == b"XMP1"
        assert not (dest / "IMG_001.JPG").exists()

    def test_suffix_skips_taken_suffixes(self, api, shoot):
        src, dest = shoot
        (dest / "IMG_003.CR3").write_bytes(b"OTHER")
        (dest / "IMG_003-2.CR3").write_bytes(b"OTHER2")
        res = api.copy_favorites_to_folder(str(src), ["IMG_003.CR3"], str(dest))
        assert res["renamed"] == [{"filename": "IMG_003.CR3", "to": "IMG_003-3.CR3"}]
        assert (dest / "IMG_003.CR3").read_bytes() == b"OTHER"
        assert (dest / "IMG_003-2.CR3").read_bytes() == b"OTHER2"

    def test_move_with_conflict_keeps_destination(self, api, shoot):
        src, dest = shoot
        (dest / "IMG_003.CR3").write_bytes(b"OTHER")
        api.copy_favorites_to_folder(str(src), ["IMG_003.CR3"], str(dest), True)
        assert (dest / "IMG_003.CR3").read_bytes() == b"OTHER"
        assert (dest / "IMG_003-2.CR3").read_bytes() == b"RAW3"
        assert not (src / "IMG_003.CR3").exists()

    def test_race_on_destination_is_skipped_not_overwritten(self, api, shoot, monkeypatch):
        src, dest = shoot

        def appear_then_copy(s, d):
            Path(d).write_bytes(b"RACED")
            raise FileExistsError(d)

        monkeypatch.setattr(favorites_bridge, "copy_no_overwrite", appear_then_copy)
        res = api.copy_favorites_to_folder(str(src), ["IMG_003.CR3"], str(dest))
        assert res["success"] is False
        assert (dest / "IMG_003.CR3").read_bytes() == b"RACED"
        assert res["skipped"][0]["reason"] == favorites_bridge.DEST_EXISTS

    def test_favorite_in_rejects_folder_is_copied_but_not_moved(self, api, shoot):
        src, dest = shoot
        rejects = src / "_KESTREL_Rejects"
        rejects.mkdir()
        (src / "IMG_002.CR3").rename(rejects / "IMG_002.CR3")
        res = api.copy_favorites_to_folder(str(src), ["IMG_002.CR3"], str(dest), True)
        assert res["success"] is False
        assert res["skipped"][0]["reason"] == favorites_bridge.IN_REJECTS_NOT_MOVED
        assert (rejects / "IMG_002.CR3").exists()
        res = api.copy_favorites_to_folder(str(src), ["IMG_002.CR3"], str(dest))
        assert res["transferred"] == ["IMG_002.CR3"]
        assert (dest / "IMG_002.CR3").read_bytes() == b"RAW2"
        assert (rejects / "IMG_002.CR3").exists()

    def test_missing_source_is_reported(self, api, shoot):
        src, dest = shoot
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3", "NOPE.CR3"], str(dest))
        assert res["success"] is True
        assert {"filename": "NOPE.CR3", "reason": favorites_bridge.SOURCE_NOT_FOUND} in res["skipped"]


class TestCopyFavoritesPathChecks:
    @pytest.mark.parametrize("bad", ["../outside.CR3", "sub/IMG_001.CR3", "..", "C:evil.CR3"])
    def test_traversal_filenames_are_rejected(self, api, shoot, bad):
        src, dest = shoot
        (src.parent / "outside.CR3").write_bytes(b"SECRET")
        res = api.copy_favorites_to_folder(str(src), [bad], str(dest))
        assert res["success"] is False
        assert res["skipped"][0]["reason"] == "invalid filename"
        assert _names(dest) == []

    def test_destination_outside_allowed_root_is_rejected(self, api, shoot, monkeypatch):
        src, dest = shoot
        monkeypatch.setattr(api_bridge, "_ALLOWED_ROOT", str(src))
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert res["success"] is False
        assert _names(dest) == []

    def test_source_folder_as_destination_is_rejected(self, api, shoot):
        src, _dest = shoot
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(src))
        assert res["success"] is False

    def test_destination_inside_kestrel_folder_is_rejected(self, api, shoot):
        src, _dest = shoot
        kdir = src / ".kestrel" / "export"
        kdir.mkdir(parents=True)
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(kdir))
        assert res["success"] is False
        assert os.listdir(kdir) == []

    def test_missing_destination_is_rejected(self, api, shoot):
        src, dest = shoot
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest / "nope"))
        assert res["success"] is False
        assert not (dest / "nope").exists()

    def test_symlinked_rejects_folder_outside_root_is_ignored(self, api, shoot, tmp_path):
        src, dest = shoot
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "PRIVATE.CR3").write_bytes(b"PRIVATE")
        try:
            os.symlink(elsewhere, src / "_KESTREL_Rejects")
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        res = api.copy_favorites_to_folder(str(src), ["PRIVATE.CR3"], str(dest))
        assert res["success"] is False
        assert _names(dest) == []


class TestNoOverwriteHelpers:
    def test_copy_no_overwrite_refuses_existing(self, tmp_path):
        from kestrel_analyzer.atomic_io import copy_no_overwrite
        (tmp_path / "a").write_bytes(b"NEW")
        (tmp_path / "b").write_bytes(b"OLD")
        with pytest.raises(FileExistsError):
            copy_no_overwrite(str(tmp_path / "a"), str(tmp_path / "b"))
        assert (tmp_path / "b").read_bytes() == b"OLD"

    def test_copy_no_overwrite_keeps_mtime(self, tmp_path):
        from kestrel_analyzer.atomic_io import copy_no_overwrite
        src = tmp_path / "a"
        src.write_bytes(b"DATA")
        os.utime(src, (1_000_000_000.0, 1_000_000_000.0))
        copy_no_overwrite(str(src), str(tmp_path / "b"))
        assert (tmp_path / "b").stat().st_mtime == pytest.approx(1_000_000_000.0, abs=2)
        assert src.read_bytes() == b"DATA"


# ---------------------------------------------------------------------------
# Frontend: js/favorites-export.js, run in Node with small stubs
# ---------------------------------------------------------------------------

_EXPORT_JS = Path(__file__).resolve().parent.parent.parent / "js" / "favorites-export.js"

_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const [jsPath, rowsJson, casesJson] = process.argv.slice(-3);
const calls = [];
const toasts = [];
const ctx = { T: (s) => s,
  window: { pywebview: { api: {
    copy_favorites_to_folder: (...a) => { calls.push(a); return Promise.resolve({}); },
  } } },
  rows: JSON.parse(rowsJson),
  KestrelFavorites: { isFavorite: (r) => r.favorite === '1', isBest: (r) => r.favorite === '1' && r.best === '1' },
  showToast: (m) => toasts.push(m),
  console,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(jsPath, 'utf8'), ctx);
const X = ctx.window.KestrelFavoritesExport;
const out = {
  summaries: JSON.parse(casesJson).map(([res, total]) => X.summary(res, total)),
  picked: X.favoriteFilenames('/photos/shoot'),
};
X.open('/photos/empty').then(() => { out.emptyToasts = toasts.slice(); out.calls = calls.length;
  console.log(JSON.stringify(out)); });
"""


def _run_node(rows, cases):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    proc = subprocess.run(
        [node, "-e", _HARNESS, "--", str(_EXPORT_JS), json.dumps(rows), json.dumps(cases)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


class TestFavoritesExportJs:
    def test_summary_reports_copied_already_renamed_and_failed(self):
        res = {
            "success": True, "move": False, "dest": "/x/Picks",
            "transferred": ["a", "b", "c"], "already": ["d"],
            "renamed": [{"filename": "c", "to": "c-2"}], "skipped": [{"filename": "e"}],
        }
        out = _run_node([], [[res, 5]])
        assert out["summaries"] == [
            "Copied 3 of 5 favorites to “Picks”. 1 already there. 1 saved with a new name. 1 not copied."
        ]

    def test_summary_for_move_and_for_errors(self):
        moved = {"success": True, "move": True, "dest": "C:\\Picks", "transferred": ["a"], "already": []}
        failed = {"success": False, "error": "Invalid root path"}
        out = _run_node([], [[moved, 1], [failed, 2]])
        assert out["summaries"] == [
            "Moved 1 of 1 favorites to “Picks”.",
            "Favorites were not copied: Invalid root path",
        ]

    def test_folder_without_favorites_does_not_call_the_bridge(self):
        rows = [{"__rootPath": "/photos/empty", "filename": "a.CR3", "favorite": ""},
                {"__rootPath": "/photos/other", "filename": "b.CR3", "favorite": "1"}]
        out = _run_node(rows, [])
        assert out["calls"] == 0
        assert out["emptyToasts"] and "No favorites" in out["emptyToasts"][0]

    def test_best_only_choice_lists_the_best_favorites(self):
        rows = [{"__rootPath": "/photos/shoot", "filename": "a.CR3", "favorite": "1", "best": "1"},
                {"__rootPath": "/photos/shoot", "filename": "b.CR3", "favorite": "1", "best": ""},
                {"__rootPath": "/photos/shoot", "filename": "c.CR3", "favorite": "", "best": "1"},
                {"__rootPath": "/photos/other", "filename": "d.CR3", "favorite": "1", "best": "1"}]
        out = _run_node(rows, [])
        assert out["picked"] == {"names": ["a.CR3", "b.CR3"], "best": ["a.CR3"]}
