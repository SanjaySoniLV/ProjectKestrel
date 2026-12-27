"""Scenes must not depend on the order in which photos reached the folder."""

import json
import random
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import scene_grouping  # noqa: E402
from kestrel_analyzer.scene_grouping import (  # noqa: E402
    Frame, SceneRules, SceneTracker, drop_replaced_rows, mark_unsettled, read_unsettled, settle_scenes)

pytestmark = pytest.mark.unit

RULES = SceneRules(1.0, 0.0)
COLUMNS = ["filename", "species", "scene_count", "feature_similarity", "feature_confidence",
           "color_similarity", "color_confidence", "similar"]


def photo(i):
    return f"IMG_{i:04d}.CR3"


class Folder:
    """Analyses numbered photos. ``subject[i]`` is what photo i shows; equal neighbours share a scene."""

    def __init__(self, subject, tmp_path, monkeypatch):
        self.subject = {photo(i): s for i, s in subject.items()}
        self.database = pd.DataFrame(columns=COLUMNS)
        self.dir, self.scenedata, self.decoded = str(tmp_path), {}, []
        (tmp_path / "kestrel_metadata.json").write_text("{}")

        def compare(previous, current, rules):
            same = previous is not None and self.subject[previous.name] == self.subject[current.name]
            return {"feature_similarity": 0.5 if previous else -1.0, "feature_confidence": 1.0,
                    "color_similarity": 0.5, "color_confidence": 1.0, "similar": same}
        monkeypatch.setattr(scene_grouping, "compare", compare)

    def frame(self, name):
        return Frame(name, name, None, "landscape")

    def frames(self, names):
        self.decoded += names
        return [self.frame(n) for n in names]

    def analyze(self, *photos, settle=True):
        names = [photo(i) for i in photos]
        on_disk = [*self.database["filename"], *names]
        tracker = SceneTracker.resume(RULES, self.dir, self.database, on_disk, names[0] if names else None, self.frame)
        for n in names:
            row = {"filename": n, "species": "Bird", **tracker.place(self.frame(n))}
            tracker.analysed.add(n)
            self.database = pd.concat([self.database, pd.DataFrame([row])], ignore_index=True)
        if settle:
            self.database, self.moved = settle_scenes(
                self.database, tracker, on_disk, self.scenedata, self.frames, read_unsettled(self.dir))
        return self

    def scenes(self):
        """{photo number: scene number}"""
        return {int(n[4:8]): int(s) for n, s in zip(self.database["filename"], self.database["scene_count"])}

    def groups(self):
        out = {}
        for i, s in sorted(self.scenes().items()):
            out.setdefault(s, []).append(i)
        return sorted(out.values())


@pytest.fixture
def folder(tmp_path, monkeypatch):
    return lambda subject: Folder(subject, tmp_path, monkeypatch)


def test_an_ordered_run_decodes_nothing_twice(folder):
    f = folder({i: i // 4 for i in range(12)}).analyze(*range(12))
    assert f.groups() == [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]]
    assert f.decoded == [] and f.moved == set() and not read_unsettled(f.dir)


@pytest.mark.parametrize("seed", range(25))
def test_any_arrival_order_gives_the_rows_of_an_ordered_run(folder, seed):
    rng = random.Random(seed)
    subject = {i: rng.randrange(3) for i in range(20)}
    ordered = folder(subject).analyze(*range(20))
    order = list(range(20))
    rng.shuffle(order)
    shuffled = folder(subject).analyze(*order)
    pd.testing.assert_frame_equal(shuffled.database, ordered.database, check_dtype=False)


def test_photos_that_fill_gaps_in_a_later_run(folder):
    """1-5 and 10-15 are analyzed, then 6-9 and 16-20 are added. 4-7 and 9-11 and 15-17 are bursts."""
    subject = {i: s for s, (a, b) in enumerate([(1, 3), (4, 7), (8, 8), (9, 11), (12, 14), (15, 17), (18, 20)])
               for i in range(a, b + 1)}
    f = folder(subject).analyze(*range(1, 6), *range(10, 16))
    assert f.groups() == [[1, 2, 3], [4, 5], [10, 11], [12, 13, 14], [15]]
    before = f.scenes()
    f.analyze(*range(6, 10), *range(16, 21))
    assert f.groups() == [[1, 2, 3], [4, 5, 6, 7], [8], [9, 10, 11], [12, 13, 14], [15, 16, 17], [18, 19, 20]]
    after = f.scenes()
    assert {i: after[i] for i in before} == before, "analyzed photos keep their scene numbers"


def test_new_photos_split_a_scene_they_land_in(folder):
    f = folder({1: "a", 2: "a", 3: "b", 4: "a", 5: "a"}).analyze(1, 2, 4, 5)
    assert f.groups() == [[1, 2, 4, 5]]
    f.analyze(3)
    assert f.groups() == [[1, 2], [3], [4, 5]]
    assert f.scenes()[1] == 1 and f.moved >= {photo(4), photo(5)}


def test_new_photos_join_two_scenes(folder, monkeypatch):
    f = folder({1: "a", 2: "x", 3: "b"})
    monkeypatch.setattr(scene_grouping, "compare", lambda p, c, r: {
        "feature_similarity": 0.5, "feature_confidence": 1.0, "color_similarity": 0.5, "color_confidence": 1.0,
        "similar": p is not None and "2" in (p.name[7], c.name[7])})
    f.analyze(1, 3)
    assert f.groups() == [[1], [3]]
    f.analyze(2)
    assert f.groups() == [[1, 2, 3]]


@pytest.mark.parametrize("touched", [
    {"name": "Heron catching a fish"}, {"status": "accepted"}, {"user_tags": {"finalized": True}},
    {"user_tags": {"species": ["Great Egret"]}}])
def test_a_scene_the_user_worked_on_is_not_split(folder, touched):
    f = folder({1: "a", 2: "a", 3: "b", 4: "a", 5: "a"}).analyze(1, 2, 4, 5)
    f.scenedata = {"scenes": {"1": touched}}
    f.analyze(3)
    scenes = f.scenes()
    assert {scenes[i] for i in (1, 2, 4, 5)} == {1} and scenes[3] != 1


def test_scenes_the_user_worked_on_are_not_merged(folder, monkeypatch):
    f = folder({1: "a", 2: "x", 3: "b"})
    f.analyze(1, 3)
    f.scenedata = {"scenes": {"1": {"name": "Left"}, "2": {"name": "Right"}}}
    f.subject.update({photo(i): "a" for i in (1, 2, 3)})
    f.analyze(2)
    assert (f.scenes()[1], f.scenes()[3]) == (1, 2)


def test_scenes_merged_by_the_user_stay_merged(folder):
    f = folder({1: "a", 2: "b", 5: "c", 6: "c", 3: "b"}).analyze(1, 2, 5, 6)
    f.database.loc[f.database["filename"] == photo(2), "scene_count"] = 1
    f.analyze(3)
    assert f.groups() == [[1, 2, 3], [5, 6]]


@pytest.mark.parametrize("cut", range(1, 12))
def test_a_run_that_was_cut_short_is_put_right_by_the_next(folder, cut):
    subject = {i: i // 3 for i in range(12)}
    order = [6, 7, 0, 1, 2, 8, 9, 3, 4, 11, 5, 10]
    f = folder(subject).analyze(*order[:cut], settle=False)
    f.analyze(*order[cut:])
    assert f.groups() == [[0, 1, 2], [3, 4, 5], [6, 7, 8], [9, 10, 11]]


def test_out_of_order_photos_are_noted_before_the_run_ends(folder):
    f = folder({i: 0 for i in range(4)})
    f.analyze(0, 1, settle=False)
    assert not read_unsettled(f.dir)
    f.analyze(3, 2, settle=False)
    assert read_unsettled(f.dir)


def test_the_note_keeps_the_rest_of_the_metadata(tmp_path):
    path = tmp_path / "kestrel_metadata.json"
    path.write_text(json.dumps({"pipeline_version": "4.0.0"}))
    mark_unsettled(str(tmp_path))
    assert json.loads(path.read_text()) == {"pipeline_version": "4.0.0", "scenes_unsettled": True}


class _Store:
    def __init__(self):
        self.removed = set()

    def remove(self, names):
        self.removed |= set(names)


def test_a_raw_takes_the_place_of_its_jpeg_from_the_same_run():
    tracker, store = SceneTracker(RULES), _Store()
    database = pd.DataFrame({"filename": ["a.JPG", "b.JPG", "old.JPG"]})
    tracker.analysed = {"a.JPG", "b.JPG"}
    database = drop_replaced_rows(database, "a.CR3", tracker, [store])
    assert list(database["filename"]) == ["b.JPG", "old.JPG"]
    assert store.removed == {"a.JPG"} and tracker.analysed == {"a.CR3", "b.JPG"}
    # A row from an earlier run belongs to the normal clean-up, not to this run.
    assert list(drop_replaced_rows(database, "old.CR3", tracker, [store])["filename"]) == ["b.JPG", "old.JPG"]


def test_a_photo_read_twice_keeps_one_row():
    tracker, store = SceneTracker(RULES), _Store()
    tracker.analysed = {"a.CR3"}
    database = drop_replaced_rows(pd.DataFrame({"filename": ["a.CR3", "b.CR3"]}), "a.CR3", tracker, [store])
    assert list(database["filename"]) == ["b.CR3"]
    assert store.removed == {"a.CR3"} and "a.CR3" in tracker.analysed
