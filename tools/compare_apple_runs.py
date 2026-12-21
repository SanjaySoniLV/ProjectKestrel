"""Compare two fresh Kestrel R6 runs. Pass the folders containing CR3s and .kestrel.

python tools/compare_apple_runs.py BASELINE CANDIDATE > changes.json
The report includes all changed database fields and payloads. Only random
embedding filenames and metadata timestamps are normalized. Crop order matters.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_run(folder):
    inputs = {p.name: digest(p) for p in folder.iterdir() if p.suffix.lower() == ".cr3"}
    root = folder / ".kestrel"
    db = root / "kestrel_database.csv"
    with db.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    by_file = {r["filename"]: r for r in rows}
    if not inputs or inputs.keys() != by_file.keys() or len(rows) != len(inputs):
        raise ValueError(f"{folder}: incomplete analysis or duplicate rows")
    for row in rows:
        if row["species"] == "Error" or row["exposure_pipeline"] != "numpy_linear_v2":
            raise ValueError(f"Expected full RAW analysis for {row['filename']}")
        row["crops_json"] = json.loads(row["crops_json"])
    assets = {}
    for name in ("crop", "export"):
        for p in (root / name).rglob("*"):
            if p.is_file():
                assets[str(p.relative_to(root))] = digest(p)
    for index in (root / "embeddings").rglob("index.jsonl"):
        lines = index.read_text().splitlines()
        header = json.loads(lines[0])
        data = header.pop("data")
        if Path(data).name != data or not data.endswith(".f16"):
            raise ValueError(f"Invalid embedding data filename in {index}")
        key = str(index.relative_to(root))
        assets[key] = [header, *lines[1:]]
        assets[key + ".payload"] = digest(index.with_name(data))
    for file in ("bird_links.json", "kestrel_scenedata.json", "kestrel_metadata.json"):
        doc = json.loads((root / file).read_text())
        if file == "kestrel_metadata.json":
            for key in ("created_utc", "analyzed_utc"):
                doc.pop(key, None)
        assets[file] = doc
    return inputs, by_file, assets, digest(db)


def changes(old, new, name, crop=None):
    for key in sorted(old.keys() | new.keys()):
        if key == "crops_json":
            continue
        if key not in old or key not in new or old[key] != new[key]:
            yield dict(filename=name, crop=crop, field=key, baseline=old.get(key), candidate=new.get(key))


def compare(base, candidate):
    inputs, before, assets, db = base
    other, after, outputs, new_db = candidate
    if inputs != other:
        raise ValueError("Different source files or content")
    differences = []
    for name, old in before.items():
        new = after[name]
        differences.extend(changes(old, new, name))
        left, right = old["crops_json"], new["crops_json"]
        for i in range(max(len(left), len(right))):
            if i >= min(len(left), len(right)):
                differences.append(dict(filename=name, crop=i, field="crop",
                                        baseline=left[i] if i < len(left) else None,
                                        candidate=right[i] if i < len(right) else None))
            else:
                differences.extend(changes(left[i], right[i], name, i))
    changed = [key for key in sorted(assets.keys() | outputs.keys()) if assets.get(key) != outputs.get(key)]
    return dict(images=len(inputs), crops=sum(len(r["crops_json"]) for r in after.values()),
                database_identical=db == new_db, database_sha256=new_db,
                changed_assets=changed, changed_fields=differences)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(read_run(args.baseline), read_run(args.candidate)), indent=2))
