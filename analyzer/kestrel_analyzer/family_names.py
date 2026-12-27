"""Family display names that changed after folders were saved with the old one.

A folder keeps the family names it was analyzed with. The readers below swap in
the current name, so a scene never carries the same family under two names.
Only family fields are touched: an old family name can also be a real species
("Scaly-breasted Munia" is one).
"""

import csv
import io
import json

RENAMED_FAMILIES = {"Scaly-breasted Munia": "Waxbill/Munia sp."}


def current_family(name):
    """Today's display name for a stored family name."""
    return RENAMED_FAMILIES.get(name, name) if isinstance(name, str) else name


def _current_list(names: list) -> list:
    return list(dict.fromkeys(current_family(n) for n in names))


def update_scenedata(scenedata: dict) -> dict:
    """Rename families in the scenes' ``user_tags``, in place. Returns ``scenedata``."""
    scenes = scenedata.get("scenes")
    for scene in scenes.values() if isinstance(scenes, dict) else ():
        tags = scene.get("user_tags") if isinstance(scene, dict) else None
        if isinstance(tags, dict) and isinstance(tags.get("families"), list):
            if any(n in RENAMED_FAMILIES for n in tags["families"] if isinstance(n, str)):
                tags["families"] = _current_list(tags["families"])
    return scenedata


def _update_json(text: str, change) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return json.dumps(change(data)) if isinstance(data, list) else text


def _update_crops(crops: list) -> list:
    for crop in crops:
        if isinstance(crop, dict) and "family" in crop:
            crop["family"] = current_family(crop["family"])
    return crops


def update_database_text(text: str) -> str:
    """Rename families in the text of a kestrel_database.csv."""
    if not any(old in text for old in RENAMED_FAMILIES):
        return text
    old_limit = csv.field_size_limit()
    csv.field_size_limit(max(old_limit, 64 * 1024 * 1024))
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), restval="")
        rows = list(reader)
    finally:
        csv.field_size_limit(old_limit)
    if any(None in row for row in rows):
        return text  # a row with extra fields can't be written back as it was
    for row in rows:
        if "family" in row:
            row["family"] = current_family(row["family"])
        for column, change in (
            # Parallel to the score list, so duplicates must stay.
            ("secondary_family_list", lambda names: [current_family(n) for n in names]),
            ("crops_json", _update_crops),
        ):
            if any(old in (row.get(column) or "") for old in RENAMED_FAMILIES):
                row[column] = _update_json(row[column], change)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, reader.fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()
