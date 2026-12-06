"""Settings > About (js/settings-about.js), run through Node."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
ROOT = ANALYZER.parent
ABOUT = ANALYZER / "js" / "settings-about.js"

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("node") is None, reason="node not installed"),
]

# Shipped requirements and the credit that covers each. Platform glue with no
# user-facing role is listed as None.
REQUIREMENT_CREDITS = {
    "onnxruntime": "ONNX Runtime",
    "onnxruntime-windowsml": "ONNX Runtime",
    "numpy": "NumPy",
    "opencv-python": "OpenCV",
    "rawpy": "rawpy and LibRaw",
    "pandas": "pandas",
    "pyexiv2": "pyexiv2 and Exiv2",
    "requests": "Requests",
    "pywebview": "pywebview",
    "keyring": "keyring",
    "pyinstaller": "PyInstaller",
    "exifread": "ExifRead",
    "pillow": "Pillow",
    "pyobjc-core": "PyObjC",
    "pyobjc-framework-cocoa": "PyObjC",
    "pyobjc-framework-authenticationservices": "PyObjC",
    "pyobjc-framework-storekit": "PyObjC",
    "certifi": None,
    "msvc-runtime": None,
    "wasdk-microsoft.windows.ai.machinelearning": None,
    "wasdk-microsoft.windows.applicationmodel.dynamicdependency.bootstrap": None,
    "winrt-windows.foundation": None,
    "winrt-windows.foundation.collections": None,
}


def _run(expr: str):
    script = f"""
const vm = require('vm');
const ctx = {{ window: {{}}, document: {{ getElementById: () => null, querySelector: () => null }}, T: globalThis.T }};
vm.createContext(ctx);
vm.runInContext(require('fs').readFileSync({json.dumps(str(ABOUT))}, 'utf8'), ctx);
const A = ctx.window.KestrelAboutSettings;
process.stdout.write(JSON.stringify((function () {{ return {expr}; }})()));
"""
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def test_split_version_separates_release_name_and_number():
    assert _run("A.splitVersion('Arctic Tern (FP 3) 7.3.0.0')") == {"name": "Arctic Tern (FP 3)", "number": "7.3.0"}
    assert _run("A.splitVersion('7.2.1')") == {"name": "", "number": "7.2.1"}
    assert _run("A.splitVersion('dev build')") == {"name": "dev build", "number": ""}
    assert _run("A.splitVersion('')") == {"name": "", "number": ""}


def test_every_credit_has_a_name_maker_and_https_link():
    credits = _run("A.CREDITS")
    for group, items in credits.items():
        for c in items:
            assert c["name"] and c["by"], c
            assert c["url"].startswith("https://"), c
            # Models and data say what they do; libraries don't (that text would drift with the code).
            assert bool(c.get("what")) == (group != "software"), c


def _requirement_names() -> set[str]:
    names = set()
    for f in ROOT.glob("requirements*.txt"):
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                names.add(re.split(r"[=<>;\s\[]", line, maxsplit=1)[0].lower())
    return names


def test_every_shipped_dependency_is_credited():
    credited = {c["name"] for group in _run("A.CREDITS").values() for c in group}
    for req in _requirement_names():
        assert req in REQUIREMENT_CREDITS, f"{req} is new: credit it in js/settings-about.js and map it here"
        want = REQUIREMENT_CREDITS[req]
        assert want is None or want in credited, f"{req} should be credited as {want}"
