"""Per-folder user description and tags stored beside the analysis output.

``kestrel_folder_notes.json`` holds free-text folder annotations written by
the user from the timeline view (a short description and user tags). Keeping
this separate from ``kestrel_folder_settings.json``, ``kestrel_scenedata.json``,
and the CSV leaves the schema shared with hosted add-ons untouched.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from .atomic_io import write_json_atomic

NOTES_FILENAME = "kestrel_folder_notes.json"
_MAX_DESCRIPTION_CHARS = 500
_MAX_TAGS = 30
_MAX_TAG_CHARS = 64
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _clean_description(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _CTRL_RE.sub(" ", value).strip()
    if len(cleaned) > _MAX_DESCRIPTION_CHARS:
        cleaned = cleaned[:_MAX_DESCRIPTION_CHARS].rstrip()
    return cleaned


def _clean_tags(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in value:
        if not isinstance(raw, str):
            continue
        tag = _CTRL_RE.sub(" ", raw).strip()
        tag = " ".join(tag.split())
        if len(tag) > _MAX_TAG_CHARS:
            tag = tag[:_MAX_TAG_CHARS].rstrip()
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(tag)
        if len(out) >= _MAX_TAGS:
            break
    return out


def read_folder_notes(kestrel_dir: str) -> dict:
    """Return ``{"description": str, "tags": list[str]}``. Missing/corrupt -> empty."""
    out: dict[str, Any] = {"description": "", "tags": []}
    try:
        with open(os.path.join(kestrel_dir, NOTES_FILENAME), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            out["description"] = _clean_description(data.get("description"))
            out["tags"] = _clean_tags(data.get("tags"))
    except (OSError, ValueError):
        pass
    return out


def write_folder_notes(kestrel_dir: str, description: Any = None, tags: Any = None) -> dict:
    """Update description and/or tags in ``kestrel_folder_notes.json`` atomically."""
    cur = read_folder_notes(kestrel_dir)
    if description is not None:
        if not isinstance(description, str):
            raise ValueError("description must be a string")
        cur["description"] = _clean_description(description)
    if tags is not None:
        if not isinstance(tags, (list, tuple)) or any(not isinstance(t, str) for t in tags):
            raise ValueError("tags must be a list of strings")
        cur["tags"] = _clean_tags(tags)
    os.makedirs(kestrel_dir, exist_ok=True)
    write_json_atomic(os.path.join(kestrel_dir, NOTES_FILENAME), cur, indent=2)
    return cur
