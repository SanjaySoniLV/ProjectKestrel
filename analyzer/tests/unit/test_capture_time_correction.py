"""A capture time correction made in the app reaches Perch exactly as made."""

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from perch_uploader import PerchKestrelUploader

pytestmark = pytest.mark.unit

_JS = Path(__file__).resolve().parents[2] / "js"
_NODE = shutil.which("node")

# Drives the real dialog: type a new time for the earliest photo and press Save.
_HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const [culling, blobZoom, times, typed] = process.argv.slice(2);
const els = {};
const make = () => ({ style: {}, on: {}, addEventListener(t, f) { this.on[t] = f; }, close() {}, showModal() {},
  querySelector: (q) => (els[q] ||= make()) });
const rows = JSON.parse(times).map((t, i) => ({ filename: `${i}.jpg`, capture_time: t, __rootPath: 'root' }));
const T = Object.assign((s) => s, { n: (n, a, b) => b });
const ctx = vm.createContext({ rows, T, console, URL, Map, showToast() {}, markDirty() { ctx.saved = true; }, renderScenes() {},
  escapeHtml: String, folderBaseName: String, getBlobUrlForPath: async () => '',
  _captureMsCache: new Map(), _CAPTURE_MS_CACHE_MAX: 100,
  document: { createElement: make, body: { appendChild() {} } } });
const zoom = fs.readFileSync(blobZoom, 'utf8');
const start = zoom.indexOf('    function parseCaptureTimeMs');
vm.runInContext(zoom.slice(start, zoom.indexOf('\n    }', start) + 6), ctx);
const src = fs.readFileSync(culling, 'utf8');
vm.runInContext(src.slice(0, src.indexOf('    // ---- Write Metadata launcher ----')), ctx);
vm.runInContext("showAdjustCaptureTimeDialog('root')", ctx);
els['#actDateInput'].value = typed;
els['#actApply'].on.click();
process.stdout.write(JSON.stringify({ saved: !!ctx.saved, times: rows.map(r => r.capture_time) }));
"""


def _correct(tmp_path, times, typed, zone):
    if not _NODE:
        pytest.skip("Node.js not installed")
    harness = tmp_path / "harness.js"
    harness.write_text(_HARNESS, encoding="utf-8")
    proc = subprocess.run(
        [_NODE, str(harness), str(_JS / "culling.js"), str(_JS / "blob-zoom.js"), json.dumps(times), typed],
        capture_output=True, text=True, encoding="utf-8", timeout=60, env={"TZ": zone, "PATH": str(Path(_NODE).parent)})
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["saved"]
    return out["times"]


def _sent_to_perch(tmp_path, times):
    kestrel = tmp_path / ".kestrel"
    (kestrel / "export").mkdir(parents=True)
    lines = ["filename,scene_count,export_path,quality,capture_time,crops_json"]
    for i, text in enumerate(times):
        (kestrel / "export" / f"{i}.jpg").write_bytes(b"jpg")
        lines.append(f"{i}.jpg,1,.kestrel/export/{i}.jpg,0.5,{text},[]")
    (kestrel / "kestrel_database.csv").write_text("\n".join(lines), encoding="utf-8")
    uploader = PerchKestrelUploader("https://perch.invalid", "token")
    uploader.preflight(tmp_path)
    payload, _ = uploader._build_presign_payload(uploader._cached_rows, uploader._cached_scenedata, tmp_path)
    ms = sorted(e["captureTimeMs"] for e in payload["scenes"][0]["exports"])
    return [datetime.fromtimestamp(m / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") for m in ms]


@pytest.mark.parametrize("times, typed, expected", [
    (["2026-05-02T07:30:00", "2026-05-02T09:15:20"], "2026-05-02T05:00", ["2026-05-02T05:00:00", "2026-05-02T06:45:20"]),
    # Eight hours ahead, over the night US clocks change: still eight for every photo.
    (["2026-10-31T20:00:00", "2026-11-01T08:00:00"], "2026-11-01T04:00:00", ["2026-11-01T04:00:00", "2026-11-01T16:00:00"]),
])
@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Kolkata"])
def test_a_correction_reaches_perch_unchanged(tmp_path, times, typed, expected, zone):
    corrected = _correct(tmp_path, times, typed, zone)
    assert corrected == expected
    assert _sent_to_perch(tmp_path, corrected) == expected
