"""Regression tests for the offline RAW result comparison tool."""
import copy
import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_spec = importlib.util.spec_from_file_location(
    "compare_apple_runs", Path(__file__).resolve().parents[3] / "tools/compare_apple_runs.py"
)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def test_detects_secondary_score_and_asset_changes():
    frame = {"species": "Goose", "crops_json": [{"rating": 2}, {"rating": 3, "quality": 0.5}]}
    baseline = ({"x": "a"}, {"x": frame}, {"export/x.jpg": "b"}, "c")
    assert tool.compare(baseline, baseline)["changed_fields"] == []
    candidate = copy.deepcopy(baseline)
    candidate[1]["x"]["crops_json"][1]["quality"] = 0.51
    candidate[2]["export/x.jpg"] = "changed"
    result = tool.compare(baseline, candidate)
    assert result["changed_assets"] == ["export/x.jpg"]
    assert result["changed_fields"] == [
        dict(filename="x", crop=1, field="quality", baseline=0.5, candidate=0.51)
    ]


def test_rejects_different_inputs():
    with pytest.raises(ValueError, match="Different source"):
        tool.compare(({"x": "a"}, {}, {}, ""), ({"x": "b"}, {}, {}, ""))
