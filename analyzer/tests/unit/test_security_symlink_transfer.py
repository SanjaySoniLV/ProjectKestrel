"""Copy, move and reject must not follow a symlink out of the photo folder.

``os.symlink`` needs a privilege this process may not have (Windows error
1314). Those tests skip. The jail is still exercised by reporting a basename
as a link, or by making its real path land outside the folder.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import api_bridge
from kestrel_analyzer.path_jail import UNJAILED_REASON, regular_file_in_root


pytestmark = pytest.mark.unit


@pytest.fixture
def api():
    return api_bridge.Api()


def _shoot(tmp_path):
    src = tmp_path / "shoot"
    dest = tmp_path / "picks"
    outside = tmp_path / "outside"
    src.mkdir()
    dest.mkdir()
    outside.mkdir()
    (src / "IMG_001.CR3").write_bytes(b"RAW")
    (src / "IMG_001.JPG").write_bytes(b"JPG")
    (src / "IMG_001.CR3.xmp").write_bytes(b"XMP")
    (outside / "secret.bin").write_bytes(b"SECRET")
    return src, dest, outside


def _as_links(monkeypatch, names):
    import kestrel_analyzer.path_jail as jail

    real = jail.os.path.islink
    wanted = set(names)

    def islink(path):
        if os.path.basename(os.fspath(path)) in wanted:
            return True
        return real(path)

    monkeypatch.setattr(jail.os.path, "islink", islink)


def _as_outside(monkeypatch, names, outside: Path):
    import kestrel_analyzer.path_jail as jail

    real = jail.os.path.realpath
    wanted = set(names)

    def realpath(path):
        base = os.path.basename(os.fspath(path))
        if base in wanted:
            return str(outside / base)
        return real(path)

    monkeypatch.setattr(jail.os.path, "realpath", realpath)


def _try_symlink(target, link):
    try:
        os.symlink(target, link)
    except OSError as exc:
        pytest.skip(f"cannot create symlink: {exc}")


class TestPathJail:
    def test_regular_file_under_root_is_allowed(self, tmp_path):
        src, _dest, _outside = _shoot(tmp_path)
        root = os.path.realpath(str(src))
        assert regular_file_in_root(str(src / "IMG_001.CR3"), root) is True

    def test_reported_link_is_refused(self, tmp_path, monkeypatch):
        src, _dest, _outside = _shoot(tmp_path)
        root = os.path.realpath(str(src))
        _as_links(monkeypatch, {"IMG_001.CR3"})
        assert regular_file_in_root(str(src / "IMG_001.CR3"), root) is False

    def test_realpath_outside_root_is_refused(self, tmp_path, monkeypatch):
        src, _dest, outside = _shoot(tmp_path)
        root = os.path.realpath(str(src))
        _as_outside(monkeypatch, {"IMG_001.CR3"}, outside)
        assert regular_file_in_root(str(src / "IMG_001.CR3"), root) is False

    def test_directory_is_refused(self, tmp_path):
        src, _dest, _outside = _shoot(tmp_path)
        root = os.path.realpath(str(src))
        assert regular_file_in_root(str(src), root) is False

    def test_commonpath_valueerror_is_refused(self, tmp_path, monkeypatch):
        """Different drives make ``commonpath`` raise; that is not inside root."""
        import kestrel_analyzer.path_jail as jail

        src, _dest, _outside = _shoot(tmp_path)
        root = os.path.realpath(str(src))

        def boom(_paths):
            raise ValueError("different drives")

        monkeypatch.setattr(jail.os.path, "commonpath", boom)
        assert regular_file_in_root(str(src / "IMG_001.CR3"), root) is False


class TestFavoritesDoNotFollowLinks:
    def test_copy_and_move_skip_a_source_reported_as_a_symlink(self, api, tmp_path, monkeypatch):
        src, dest, outside = _shoot(tmp_path)
        _as_links(monkeypatch, {"IMG_001.CR3"})
        for move in (False, True):
            res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest), move)
            assert res["success"] is False
            assert any(
                s["filename"] == "IMG_001.CR3" and s["reason"] == UNJAILED_REASON
                for s in res["skipped"]
            )
            assert list(dest.iterdir()) == []
            assert (src / "IMG_001.CR3").read_bytes() == b"RAW"
            assert (src / "IMG_001.JPG").read_bytes() == b"JPG"
            assert (outside / "secret.bin").read_bytes() == b"SECRET"

    def test_companion_reported_as_a_symlink_is_skipped(self, api, tmp_path, monkeypatch):
        src, dest, _outside = _shoot(tmp_path)
        _as_links(monkeypatch, {"IMG_001.JPG", "IMG_001.CR3.xmp"})
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert res["success"] is True
        assert (dest / "IMG_001.CR3").read_bytes() == b"RAW"
        assert not (dest / "IMG_001.JPG").exists()
        assert not (dest / "IMG_001.CR3.xmp").exists()
        assert (src / "IMG_001.JPG").read_bytes() == b"JPG"
        skipped = {s["filename"] for s in res["skipped"] if s["reason"] == UNJAILED_REASON}
        assert skipped == {"IMG_001.JPG", "IMG_001.CR3.xmp"}

    def test_companion_whose_realpath_leaves_root_is_not_copied(self, api, tmp_path, monkeypatch):
        src, dest, outside = _shoot(tmp_path)
        _as_outside(monkeypatch, {"IMG_001.JPG"}, outside)
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert (dest / "IMG_001.CR3").read_bytes() == b"RAW"
        assert not (dest / "IMG_001.JPG").exists()
        assert (src / "IMG_001.JPG").read_bytes() == b"JPG"
        assert (outside / "secret.bin").read_bytes() == b"SECRET"
        assert any(
            s["filename"] == "IMG_001.JPG" and s["reason"] == UNJAILED_REASON
            for s in res["skipped"]
        )

    def test_link_inside_the_rejects_folder_is_not_copied(self, api, tmp_path, monkeypatch):
        src, dest, _outside = _shoot(tmp_path)
        rejects = src / "_KESTREL_Rejects"
        rejects.mkdir()
        (src / "IMG_001.CR3").rename(rejects / "IMG_001.CR3")
        (src / "IMG_001.JPG").rename(rejects / "IMG_001.JPG")
        _as_links(monkeypatch, {"IMG_001.CR3"})
        res = api.copy_favorites_to_folder(str(src), ["IMG_001.CR3"], str(dest))
        assert list(dest.iterdir()) == []
        assert (rejects / "IMG_001.CR3").read_bytes() == b"RAW"
        assert any(s["filename"] == "IMG_001.CR3" and s["reason"] == UNJAILED_REASON for s in res["skipped"])

    def test_real_symlink_to_a_file_outside_root_is_not_copied(self, api, tmp_path):
        src, dest, outside = _shoot(tmp_path)
        secret = outside / "IMG_009.CR3"
        secret.write_bytes(b"SECRET-RAW")
        _try_symlink(secret, src / "IMG_009.CR3")
        res = api.copy_favorites_to_folder(str(src), ["IMG_009.CR3"], str(dest))
        assert res["success"] is False
        assert list(dest.iterdir()) == []
        assert secret.read_bytes() == b"SECRET-RAW"
        assert any(s["reason"] == UNJAILED_REASON for s in res["skipped"])


class TestRejectMoveDoesNotFollowLinks:
    def test_main_file_reported_as_a_symlink_stays_put(self, api, tmp_path, monkeypatch):
        src, _dest, outside = _shoot(tmp_path)
        _as_links(monkeypatch, {"IMG_001.CR3"})
        res = api.move_rejects_to_folder(str(src), ["IMG_001.CR3"])
        assert res["success"] is False
        assert "IMG_001.CR3" not in res["moved_filenames"]
        assert (src / "IMG_001.CR3").read_bytes() == b"RAW"
        assert (src / "IMG_001.JPG").read_bytes() == b"JPG"
        reject = src / "_KESTREL_Rejects"
        assert not (reject / "IMG_001.CR3").exists()
        assert not (reject / "IMG_001.JPG").exists()
        assert (outside / "secret.bin").read_bytes() == b"SECRET"
        assert any(
            s["filename"] == "IMG_001.CR3" and s["reason"] == UNJAILED_REASON
            for s in res["skipped"]
        )

    def test_companion_reported_as_a_symlink_is_left_behind(self, api, tmp_path, monkeypatch):
        src, _dest, _outside = _shoot(tmp_path)
        _as_links(monkeypatch, {"IMG_001.JPG"})
        res = api.move_rejects_to_folder(str(src), ["IMG_001.CR3"])
        assert res["success"] is True
        reject = src / "_KESTREL_Rejects"
        assert (reject / "IMG_001.CR3").read_bytes() == b"RAW"
        assert not (reject / "IMG_001.JPG").exists()
        assert (src / "IMG_001.JPG").read_bytes() == b"JPG"
        assert any(
            s["filename"] == "IMG_001.JPG" and s["reason"] == UNJAILED_REASON
            for s in res["skipped"]
        )

    def test_real_symlink_companion_outside_root_is_not_moved(self, api, tmp_path):
        src, _dest, outside = _shoot(tmp_path)
        secret = outside / "leak.jpg"
        secret.write_bytes(b"SECRET-JPG")
        (src / "IMG_001.JPG").unlink()
        _try_symlink(secret, src / "IMG_001.JPG")
        res = api.move_rejects_to_folder(str(src), ["IMG_001.CR3"])
        assert (src / "_KESTREL_Rejects" / "IMG_001.CR3").read_bytes() == b"RAW"
        assert not (src / "_KESTREL_Rejects" / "IMG_001.JPG").exists()
        assert secret.read_bytes() == b"SECRET-JPG"
        assert os.path.islink(src / "IMG_001.JPG")
        assert any(
            s["filename"] == "IMG_001.JPG" and s["reason"] == UNJAILED_REASON
            for s in res["skipped"]
        )
