"""The database CSV reader (csv_parser.js), run through Node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
PARSER = ANALYZER / "csv_parser.js"

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("node") is None, reason="node not installed"),
]


def _run(body: str, parser: Path = PARSER):
    script = f"""
const vm = require('vm');
const ctx = {{ window: {{}} }};
vm.createContext(ctx);
vm.runInContext(require('fs').readFileSync({json.dumps(str(parser))}, 'utf8'), ctx);
const parse = ctx.window.KestrelCsv.parse;
{body}
"""
    res = subprocess.run(["node", "--expose-gc", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def _parse(text: str, **opts):
    return _run(f"process.stdout.write(JSON.stringify(parse({json.dumps(text)}, {json.dumps(opts)})));")


def test_quoted_fields_escaped_quotes_and_line_breaks():
    text = '\ufeffname,note\r\n"a, b","say ""hi""\nthere"\r\nplain,\n'
    out = _parse(text, header=True, skipEmptyLines=True)
    assert out["meta"]["fields"] == ["name", "note"]
    assert out["data"] == [
        {"name": "a, b", "note": 'say "hi"\nthere'},
        {"name": "plain", "note": ""},
    ]


def test_without_header_keeps_rows_and_trailing_empty_field():
    assert _parse('x,"y"z,\n1', skipEmptyLines=False)["data"] == [["x", "yz", ""], ["1"]]
    assert _parse("a,b,")["data"] == [["a", "b", ""]]


def test_short_rows_fill_missing_columns_with_empty_strings():
    assert _parse("a,b,c\n1\n", header=True, skipEmptyLines=True)["data"] == [{"a": "1", "b": "", "c": ""}]


def test_large_quoted_fields_do_not_blow_up_memory():
    # crops_json cells are long quoted JSON with many escaped quotes. Built one
    # character at a time they cost ~30x their size in heap; 70k rows took 2 GB.
    body = """
const cell = '"' + Array.from({ length: 60 }, (_, i) => '{""crop_index"": ' + i + '}').join(', ') + '"';
const lines = ['filename,crops_json'];
for (let i = 0; i < 5000; i++) lines.push('IMG_' + i + '.CR3,' + cell);
const text = lines.join('\\n');
global.gc(); const before = process.memoryUsage().heapUsed;
const out = parse(text, { header: true, skipEmptyLines: true });
global.gc(); const grown = process.memoryUsage().heapUsed - before;
process.stdout.write(JSON.stringify({ rows: out.data.length, ratio: grown / text.length }));
"""
    out = _run(body)
    assert out["rows"] == 5000
    assert out["ratio"] < 4, out
