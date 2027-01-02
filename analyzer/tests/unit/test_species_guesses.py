"""Species-picker guesses from stored crop embeddings (no image tower, no re-analysis).

Uses the real BioCLIP text assets with embeddings we store ourselves, as
test_folder_settings.py does, so the ranking is deterministic.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import api_bridge
from kestrel_analyzer import embedding_store
from kestrel_analyzer import species_guesses as sg
from kestrel_analyzer.bird_catalog import get_catalog
from kestrel_analyzer.config import BIOCLIP_MODELS_DIR, METADATA_FILENAME
from kestrel_analyzer.ml import bioclip_species as bs

pytestmark = pytest.mark.unit

_HAVE_ASSETS = (
    (Path(BIOCLIP_MODELS_DIR) / bs.TEXT_EMB_FILENAME).is_file()
    and (Path(BIOCLIP_MODELS_DIR) / bs.TEXT_EMB_FILENAME).stat().st_size > 1_000_000
)

# Common Blackbird breeds in PAL/OR/AU, so a North America folder can't name it.
EURASIAN = "Common Blackbird"
NORTH_AMERICAN = "American Robin"


@pytest.fixture(scope="module")
def clf():
    if not _HAVE_ASSETS:
        pytest.skip("BioCLIP text assets missing")
    return bs.BioClipSpeciesClassifier(str(BIOCLIP_MODELS_DIR), None, load_image_tower=False)


def _vec(clf, name):
    if name.startswith("wildlife:"):
        common = name.split(":", 1)[1]
        return clf.wildlife_emb[[w["common_name"] for w in clf.wildlife_labels].index(common)].copy()
    rec = get_catalog().lookup(name)
    return clf.text_emb[clf.scientific_names.index(rec.scientific_name)].copy()


def _folder(tmp_path, clf, crops, regions=("NA",)):
    """crops: {(filename, crop_index): species name the embedding should look like}."""
    kdir = tmp_path / "photos" / ".kestrel"
    kdir.mkdir(parents=True)
    store = embedding_store.EmbeddingStore(str(kdir), model=bs.MODEL_ID)
    by_file = {}
    for (fn, ci), name in crops.items():
        by_file.setdefault(fn, {})[ci] = _vec(clf, name)
    for fn, vecs in by_file.items():
        store.put(fn, vecs)
    (kdir / METADATA_FILENAME).write_text(json.dumps({"species_regions": list(regions)}), encoding="utf-8")
    return str(kdir)


class TestGuesses:
    def test_in_region_guesses_then_out_of_region_visitor(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): EURASIAN})
        res = sg.guesses_for_crops(kdir, [("a.jpg", 0)], clf)
        assert res["found"] == 1 and res["regions"] == ["NA"]
        assert res["guesses"] and EURASIAN not in [g["species"] for g in res["guesses"]]
        assert all(0 <= g["prob"] <= 1 for g in res["guesses"])
        out = res["outside"]
        assert out and out[0]["species"] == EURASIAN and out[0]["prob"] >= sg.OUTSIDE_MIN
        assert "PAL" in [r["code"] for r in out[0]["regions"]]
        # The classifier is left on the folder's regions for the next caller.
        assert clf.regions == ["NA"]

    def test_species_already_in_region_is_not_repeated_outside(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): NORTH_AMERICAN})
        res = sg.guesses_for_crops(kdir, [("a.jpg", 0)], clf)
        assert res["guesses"][0]["species"] == NORTH_AMERICAN
        assert NORTH_AMERICAN not in [o["species"] for o in res["outside"]]

    def test_global_folder_has_no_outside_list(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): EURASIAN}, regions=["global"])
        res = sg.guesses_for_crops(kdir, [("a.jpg", 0)], clf)
        assert res["guesses"][0]["species"] == EURASIAN and res["outside"] == []

    def test_several_crops_are_averaged(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): NORTH_AMERICAN, ("b.jpg", 0): NORTH_AMERICAN,
                                        ("b.jpg", 1): EURASIAN})
        res = sg.guesses_for_crops(kdir, [("a.jpg", 0), ("b.jpg", 0)], clf)
        assert res["found"] == 2 and res["guesses"][0]["species"] == NORTH_AMERICAN

    def test_no_stored_embeddings(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): EURASIAN})
        res = sg.guesses_for_crops(kdir, [("other.jpg", 0)], clf)
        assert res == {"guesses": [], "outside": [], "regions": ["NA"], "found": 0, "kind": "bird"}


TURTLE = "wildlife:western pond turtle"


class TestWildlife:
    def test_wildlife_crop_gets_wildlife_guesses(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("t.jpg", 0): TURTLE})
        res = sg.guesses_for_crops(kdir, [("t.jpg", 0)], clf)
        assert res["kind"] == "wildlife" and res["outside"] == []
        top = res["guesses"][0]
        assert top["species"] == "Western Pond Turtle" and top["wildlife"] is True
        assert top["family"] and 0 < top["prob"] <= 1
        assert all("turtle" in g["species"].lower() or g["prob"] < top["prob"] for g in res["guesses"])

    def test_mostly_bird_crops_stay_birds(self, tmp_path, clf):
        kdir = _folder(tmp_path, clf, {("a.jpg", 0): NORTH_AMERICAN, ("b.jpg", 0): NORTH_AMERICAN,
                                        ("t.jpg", 0): TURTLE})
        res = sg.guesses_for_crops(kdir, [("a.jpg", 0), ("b.jpg", 0), ("t.jpg", 0)], clf)
        assert res["kind"] == "bird" and res["guesses"][0]["species"] == NORTH_AMERICAN

    def test_search_wildlife_prefers_word_prefix_matches(self, clf):
        res = sg.search_wildlife(clf, "turtle", limit=5)
        assert res and all("turtle" in r["species"].lower() for r in res)
        assert len({r["species"] for r in res}) == len(res) <= 5
        assert sg.search_wildlife(clf, "  ") == []

    @pytest.mark.parametrize("animal", ["Sea Otter", "Harbor Seal", "Humpback Whale", "Common Bottlenose Dolphin",
                                        "West Indian Manatee", "Polar Bear", "American Bullfrog"])
    def test_coastal_and_other_untrapped_wildlife_is_named(self, clf, animal):
        clf.set_regions(["NA"])
        r = clf.route(_vec(clf, f"wildlife:{animal}"))
        assert r["route"] == "wildlife"
        assert r["wildlife_label"] == animal
        assert sg.search_wildlife(clf, animal, limit=1)[0]["species"] == animal

    def test_seabirds_still_route_to_birds(self, clf):
        # Penguins are outside a North America folder's regions.
        clf.set_regions(["NA"])
        for bird in ("Tufted Puffin", "Common Murre", "Brandt's Cormorant", "Common Loon", "Gentoo Penguin"):
            assert clf.route(_vec(clf, bird))["route"] == "bird", bird

    def test_wildlife_labels_are_unique(self, clf):
        names = [w["common_name"].lower() for w in clf.wildlife_labels]
        assert len(names) == len(set(names)) == len(clf.wildlife_emb)

    def test_bridge_search_wildlife(self, clf):
        res = api_bridge.Api().search_wildlife("western pond", 3)
        assert res["success"] and res["results"][0]["species"] == "Western Pond Turtle"


class TestBridge:
    def test_bridge_returns_guesses(self, tmp_path, clf):
        _folder(tmp_path, clf, {("a.jpg", 0): EURASIAN})
        res = api_bridge.Api().get_species_guesses(str(tmp_path / "photos"),
                                                   [{"filename": "a.jpg", "crop_index": 0}, "junk", {"filename": 3}])
        assert res["success"], res
        assert res["found"] == 1 and res["outside"][0]["species"] == EURASIAN

    def test_bridge_rejects_missing_folder(self, tmp_path):
        res = api_bridge.Api().get_species_guesses(str(tmp_path / "nope"), [])
        assert not res["success"]


def test_load_rows_reads_only_the_wanted_rows(tmp_path):
    kdir = tmp_path / ".kestrel"
    kdir.mkdir()
    store = embedding_store.EmbeddingStore(str(kdir), model="m", dim=4)
    store.put("a.jpg", {0: np.array([1, 0, 0, 0], np.float32), 1: np.array([0, 1, 0, 0], np.float32)})
    store.put("b.jpg", {0: np.array([0, 0, 1, 0], np.float32)})
    rows = embedding_store.load_rows(str(kdir), [("a.jpg", 1), ("b.jpg", 0), ("c.jpg", 0)], model="m")
    assert set(rows) == {("a.jpg", 1), ("b.jpg", 0)}
    assert rows[("a.jpg", 1)].argmax() == 1 and rows[("b.jpg", 0)].dtype == np.float32
    assert embedding_store.load_rows(str(kdir), [("a.jpg", 0)], model="other") == {}
    assert embedding_store.load_rows(str(tmp_path / "none"), [("a.jpg", 0)]) == {}
