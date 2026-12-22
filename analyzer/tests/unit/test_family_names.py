"""Folders saved with a renamed family show the current name, and only that."""

import csv
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import api_bridge
from kestrel_analyzer.family_names import update_database_text, update_scenedata

pytestmark = pytest.mark.unit

OLD, NEW = "Scaly-breasted Munia", "Waxbill/Munia sp."


def _csv() -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["filename", "species", "family", "secondary_family_list", "secondary_family_scores", "crops_json"])
    crops = [{"species": OLD, "family": OLD}, {"species": "House Finch", "family": "Finch"}]
    w.writerow(["a, b.jpg", OLD, OLD, json.dumps([OLD, "Finch", OLD]), "[0.9, 0.8, 0.7]", json.dumps(crops)])
    w.writerow(["c.jpg", "House Finch", "Finch", "[]", "[]", "[]"])
    return out.getvalue()


def test_only_family_fields_of_the_database_change():
    first, second = csv.DictReader(io.StringIO(update_database_text(_csv())))
    assert (first["filename"], first["species"], first["family"]) == ("a, b.jpg", OLD, NEW)
    assert json.loads(first["secondary_family_list"]) == [NEW, "Finch", NEW]  # parallel to the scores
    assert json.loads(first["crops_json"])[0] == {"species": OLD, "family": NEW}
    assert second["family"] == "Finch"


def test_other_databases_are_returned_as_they_are():
    text = 'filename,family\r\n"a.jpg",Finch\r\n'
    assert update_database_text(text) is text


def test_scene_tags_never_hold_both_names():
    sd = {"scenes": {"1": {"user_tags": {"species": [OLD], "families": [OLD, NEW, "Finch"]}}, "2": {}}}
    assert update_scenedata(sd)["scenes"]["1"]["user_tags"] == {"species": [OLD], "families": [NEW, "Finch"]}


def test_the_app_reads_an_older_folder_with_the_current_name(tmp_path):
    kestrel = tmp_path / ".kestrel"
    kestrel.mkdir()
    (kestrel / "kestrel_database.csv").write_text(_csv(), encoding="utf-8")
    (kestrel / "kestrel_scenedata.json").write_text(
        json.dumps({"scenes": {"1": {"user_tags": {"families": [OLD]}}}}), encoding="utf-8")
    api = api_bridge.Api()
    rows = list(csv.DictReader(io.StringIO(api.read_kestrel_csv(str(tmp_path))["data"])))
    scenes = api.read_kestrel_scenedata(str(tmp_path))["data"]["scenes"]
    assert rows[0]["family"] == NEW and rows[0]["species"] == OLD
    assert scenes["1"]["user_tags"]["families"] == [NEW]
