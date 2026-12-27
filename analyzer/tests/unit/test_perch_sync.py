"""Changes sent to a linked perch after publishing (perch_sync.py, js/perch-sync.js)."""

from __future__ import annotations

import csv
import json

import perch_sync
import pytest
from perch_sync import PerchSync, PerchSyncError, favorite_changes, read_link, read_local_photos, tag_changes

pytestmark = pytest.mark.unit


def scene(species=(), families=(), finalized=True, name=""):
    return {"name": name, "user_tags": {"species": list(species), "families": list(families), "finalized": finalized}}


def remote(ksid, files, species=None, families=None, finalized=True):
    return {"kestrelSceneId": ksid, "speciesList": species, "familyList": families, "userTagsFinalized": finalized,
            "exports": [{"assetId": f"id-{f}", "filename": f"{f}_export.jpg"} for f in files]}


@pytest.fixture
def folder(tmp_path):
    (tmp_path / ".kestrel").mkdir()

    def write(rows, scenes=None, link=None):
        k = tmp_path / ".kestrel"
        with open(k / "kestrel_database.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["filename", "scene_count", "export_path", "favorite"])
            w.writerows([f"{n}.CR3", sc, f".kestrel\\export\\{n}_export.jpg", fav] for n, sc, fav in rows)
        (k / "kestrel_scenedata.json").write_text(json.dumps({"version": "2.0", "scenes": scenes or {}}))
        (k / "perch_link.json").write_text(json.dumps({"perch_id": "p1", **(link or {})}))
        return str(tmp_path)

    return write


def diff(folder, rows, scenes, remotes):
    return tag_changes(remotes, read_local_photos(folder(rows)), scenes)


class TestTagChanges:
    def test_changed_name(self, folder):
        (c,) = diff(folder, [("a", 1, "")], {"1": scene(["American Robin"], name="Morning")}, [remote("1", ["a"], ["Robin"])])
        assert (c["kestrelSceneId"], c["title"], c["remoteSpecies"], c["species"]) == (
            "1", "Morning", ["Robin"], ["American Robin"])

    def test_same_names_are_no_change(self, folder):
        assert diff(folder, [("a", 1, "")], {"1": scene([" Robin ", ""])}, [remote("1", ["a"], ["Robin"])]) == []

    def test_confirming_the_suggested_name_is_a_change(self, folder):
        assert len(diff(folder, [("a", 1, "")], {"1": scene(["Robin"])},
                        [remote("1", ["a"], ["Robin"], finalized=False)])) == 1

    def test_unconfirmed_scene_keeps_what_perch_shows(self, folder):
        assert diff(folder, [("a", 1, "")], {"1": scene(finalized=False)},
                    [remote("1", ["a"], ["Robin"], finalized=False)]) == []

    def test_regrouped_scenes_follow_their_photos(self, folder):
        # Scenes 1 and 2 swapped numbers; the perch still uses the old ones.
        scenes = {"1": scene(["Jay"]), "2": scene(["Robin", "Wren"])}
        changes = diff(folder, [("a", 2, ""), ("b", 1, "")], scenes, [remote("1", ["a"], ["Robin"]), remote("2", ["b"], ["Jay"])])
        assert [(c["kestrelSceneId"], c["species"]) for c in changes] == [("1", ["Robin", "Wren"])]

    def test_split_scene_waits_until_every_part_is_confirmed(self, folder):
        rows = [("a", 1, ""), ("b", 1, ""), ("c", 9, "")]
        on_perch = [remote("1", ["a", "b", "c"], ["Robin", "Jay"])]
        assert diff(folder, rows, {"1": scene(["Robin"]), "9": scene(finalized=False)}, on_perch) == []
        (c,) = diff(folder, rows, {"1": scene(["Robin"]), "9": scene(["Blue Jay"])}, on_perch)
        assert c["species"] == ["Robin", "Blue Jay"]

    def test_scenes_on_one_side_only_and_malformed_input(self, folder):
        assert diff(folder, [("a", 1, "")], {"1": scene(["Robin"])},
                    [remote("5", ["z"], ["Crow"]), remote(None, ["a"]), "junk", {}]) == []
        assert tag_changes(None, {}, {}) == []


class TestFavoriteChanges:
    ON_PERCH = [remote("1", ["a", "b", "c"])]

    def changes(self, folder, favorites, liked=(), synced=()):
        rows = [(n, 1, "1" if n in favorites else "") for n in "abc"]
        out = favorite_changes(self.ON_PERCH, read_local_photos(folder(rows)),
                               {f"id-{n}" for n in liked}, {f"{n}_export.jpg" for n in synced})
        return sorted(out.add), sorted(out.remove)

    def test_added_and_removed_in_kestrel(self, folder):
        assert self.changes(folder, "b", liked="a", synced="a") == (["id-b"], ["id-a"])

    def test_likes_changed_on_perch_are_left_alone(self, folder):
        # c was liked on Perch, and the synced favorite a was unliked there.
        assert self.changes(folder, "a", liked="c", synced="a") == ([], [])

    def test_link_from_an_older_version_only_adds(self, folder):
        assert self.changes(folder, "ab", liked="bc") == (["id-a"], [])

    def test_photo_no_longer_in_the_folder_keeps_its_like(self, folder):
        on_perch = [remote("1", ["gone"])]
        out = favorite_changes(on_perch, read_local_photos(folder([("a", 1, "")])), {"id-gone"}, {"gone_export.jpg"})
        assert not out.add and not out.remove


class FakePerch:
    """Answers the requests PerchSync makes and keeps the owner's likes."""

    def __init__(self, scenes, likes=(), broken=()):
        self.scenes, self.likes, self.broken = scenes, set(likes), set(broken)

    def __call__(self, method, url, headers=None, timeout=None, json=None):
        path = url.split("/v1/perches/p1", 1)[1]
        body, status = {}, 200
        if method == "GET":
            body = ({"likersByAsset": {**{a: ["me", "x"] for a in self.likes}, "id-other": ["x"]}} if path == "/likers"
                    else {"perch": {"owner": {"userId": "me"}}, "scenes": self.scenes})
        elif method == "PATCH":
            for c in json["scenes"]:
                s = next(s for s in self.scenes if s["kestrelSceneId"] == c["kestrelSceneId"])
                s.update(speciesList=c["species"], familyList=c["family"], userTagsFinalized=True)
            body = {"updated": len(json["scenes"]), "skipped": []}
        else:
            asset = path.split("/")[2]
            if asset in self.broken:
                status = 500
            else:
                (self.likes.add if method == "POST" else self.likes.discard)(asset)
        return type("R", (), {"status_code": status, "json": lambda self: body})()


def compare(folder_path):
    return PerchSync("https://perch.invalid", {}, folder_path, read_link(folder_path)).compare()


def test_sync_sends_names_and_favorites_then_finds_nothing_left(folder, monkeypatch):
    path = folder([("a", 1, "1"), ("b", 1, "")], {"1": scene(["Wren"])}, {"synced_favorites": ["b_export.jpg"], "title": "T"})
    perch = FakePerch([remote("1", ["a", "b"], ["Robin"], finalized=False)], likes={"id-b"})
    monkeypatch.setattr(perch_sync.requests, "request", perch)
    assert compare(path).push() == {"updated": 1, "skipped": [], "favorites": {"added": 1, "removed": 1, "failed": 0}}
    assert perch.likes == {"id-a"}
    again = compare(path)
    assert again.tags == [] and again.favorites.counts() == {"added": 0, "removed": 0}
    assert read_link(path) == {"perch_id": "p1", "synced_favorites": ["a_export.jpg"], "title": "T"}


def test_a_favorite_that_failed_is_offered_again(folder, monkeypatch):
    path = folder([("a", 1, "1"), ("b", 1, ""), ("c", 1, "1")], None, {"synced_favorites": ["b_export.jpg"]})
    perch = FakePerch([remote("1", ["a", "b", "c"])], likes={"id-b"}, broken={"id-a", "id-b"})
    monkeypatch.setattr(perch_sync.requests, "request", perch)
    assert compare(path).push()["favorites"] == {"added": 2, "removed": 1, "failed": 2}
    assert compare(path).favorites.counts() == {"added": 1, "removed": 1}


def test_error_codes(folder, monkeypatch):
    path = folder([("a", 1, "")])

    def offline(*_a, **_k):
        raise perch_sync.requests.ConnectionError

    monkeypatch.setattr(perch_sync.requests, "request", offline)
    with pytest.raises(PerchSyncError, match="unreachable"):
        compare(path)
    monkeypatch.setattr(perch_sync.requests, "request",
                        lambda *a, **k: type("R", (), {"status_code": 404, "json": lambda self: {}})())
    with pytest.raises(PerchSyncError, match="not_found"):
        compare(path)
