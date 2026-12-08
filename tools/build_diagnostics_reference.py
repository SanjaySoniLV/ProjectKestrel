"""Write analyzer/models/diagnostics/reference.json for the advanced diagnostics.

Analyses the bundled reference photo on the CPU with every detector, from the
full RAW and from its embedded preview, through the same code the app's
diagnostics run (``advanced_diagnostics.analyse_reference``), and stores each
model's output. Re-run it whenever a model, the decode or the pipeline output
changes (a pipeline version bump is a good cue); the unit tests check that
the reference matches the bundled photo and the current pipeline version.

    python tools/build_diagnostics_reference.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analyzer"))

import advanced_diagnostics as diag  # noqa: E402
from analysis_options import DETECTORS  # noqa: E402
from kestrel_analyzer.config import PIPELINE_VERSION  # noqa: E402

# The reference is built at the lowest detection threshold the app allows, so a
# user's higher threshold can be applied to it when comparing.
_SETTINGS = {"detection_threshold": 0.1}


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="kestrel_reference_"))
    results = {}
    try:
        for det in DETECTORS:
            for preview in (False, True):
                settings = dict(_SETTINGS, raw_use_embedded_preview=preview)
                run = diag.analyse_reference(work / f"{det}-{preview}", use_gpu=False, detector=det,
                                             settings=settings)
                if run.get("fatal") or not (run.get("result") or {}).get("rows"):
                    print(f"error: {det} preview={preview}: {run.get('fatal') or run.get('result')}")
                    return 1
                results[diag.reference_key(det, preview)] = run["result"]
                print(f"{det} preview={preview}: {run['result']['species']}, "
                      f"{len(run['result']['detections'])} detections, {run['seconds']}s")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    photo = diag.REFERENCE_DIR / diag.REFERENCE_PHOTO
    out = {
        "photo": diag.REFERENCE_PHOTO,
        "photo_sha256": diag._sha256(photo),
        "built_with": {"pipeline_version": PIPELINE_VERSION, "device": "cpu",
                       "built_at": datetime.now(timezone.utc).date().isoformat(),
                       "detection_threshold": _SETTINGS["detection_threshold"]},
        "results": results,
    }
    target = diag.REFERENCE_DIR / diag.REFERENCE_JSON
    target.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
