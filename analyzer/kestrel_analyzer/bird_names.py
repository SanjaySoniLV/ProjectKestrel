"""Translated bird common names (IOC Multiling), for display only.

``tools/build_bird_names_i18n.py`` writes one ``names/<code>.json.gz`` per
language under ``models/birds/``: a flat ``{english_name: translated_name}``
map keyed by every English form the app can show a species under (the
catalog's canonical name plus its aliases, so rows labelled with older AOS
names translate too). ``names/index.json`` lists the shipped languages.

Species are stored in English everywhere (CSV, scene JSON, XMP, search). The
UI swaps the label at render time and falls back to English for any name a
language lacks, so nothing here ever reaches the stored data.
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from .config import MODELS_DIR
from .logging_utils import warn

NAMES_DIR = MODELS_DIR / "birds" / "names"

# The shape the converter emits ("de", "pt-pt", "zh-tw"). Codes are checked
# against it before any file is opened, so a code can never act as a path.
_CODE_RE = re.compile(r"^[a-z]{2}(-[a-z]{2})?$")

_maps: dict[str, dict[str, str]] = {}
_languages: list[dict] | None = None


def is_valid_code(code: object) -> bool:
    """True when ``code`` has the shape of a shipped language code."""
    return isinstance(code, str) and bool(_CODE_RE.match(code))


def load_names(code: str, names_dir: Path | None = None) -> dict[str, str]:
    """Return ``{english_name: translated_name}`` for ``code`` (cached).

    An invalid code or a missing file gives ``{}``, which the UI treats as
    "show English".
    """
    if not is_valid_code(code):
        return {}
    if names_dir is None and code in _maps:
        return _maps[code]
    path = (names_dir or NAMES_DIR) / f"{code}.json.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        raw = {}
    except (OSError, ValueError) as e:
        # A damaged file must not break the UI: fall back to English names.
        warn(f"[bird_names] could not read {path.name}: {e}")
        raw = {}
    out = {str(k): str(v) for k, v in raw.items() if k and v} if isinstance(raw, dict) else {}
    if names_dir is None:
        _maps[code] = out
    return out


def available_languages(names_dir: Path | None = None) -> list[dict]:
    """Return the shipped languages as ``{code, name_native, coverage}`` dicts.

    English is not listed: it is the stored language, so the UI offers it
    itself. A missing manifest gives ``[]``.
    """
    global _languages
    if names_dir is None and _languages is not None:
        return _languages
    path = (names_dir or NAMES_DIR) / "index.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw.get("languages") if isinstance(raw, dict) else None
    except FileNotFoundError:
        entries = None
    except (OSError, ValueError) as e:
        warn(f"[bird_names] could not read {path.name}: {e}")
        entries = None
    out = []
    for item in entries if isinstance(entries, list) else []:
        if isinstance(item, dict) and is_valid_code(item.get("code")):
            out.append({
                "code": item["code"],
                "name_native": str(item.get("name_native") or item["code"]),
                "coverage": float(item.get("coverage") or 0.0),
            })
    if names_dir is None:
        _languages = out
    return out
