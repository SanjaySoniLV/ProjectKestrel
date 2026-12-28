"""Decides which photos share a scene, during a run and once more at its end.

A photo is compared with the one before it in name order. During a run it can only be compared with
the one analysed before it, which is the same photo unless files arrived out of order or landed
between photos that were analysed earlier. ``settle_scenes`` then compares the pairs that were
missed, so the scenes come out as if the whole folder had been there from the start.

Scenes the user named, tagged or reviewed are never split or merged.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

import numpy as np
import pandas as pd

from .atomic_io import write_json_atomic
from .config import JPEG_EXTENSIONS, METADATA_FILENAME, RAW_EXTENSIONS, is_supported_image_file, select_camera_images
from .logging_utils import debug
from .similarity import compute_capture_time_gap, compute_image_similarity_akaze, prepare_akaze_features

_NOT_MEASURED = {"feature_similarity": -1.0, "feature_confidence": -1.0,
                 "color_similarity": -1.0, "color_confidence": -1.0}
_SCORES = tuple(_NOT_MEASURED)
# In kestrel_metadata.json while a folder holds photos that were not compared with their neighbour.
UNSETTLED_KEY = "scenes_unsettled"


class SceneRules(NamedTuple):
    same_scene_seconds: float
    break_after_seconds: float   # 0 = a pause alone never starts a new scene


@dataclass
class Frame:
    name: str
    path: str
    image: Optional[np.ndarray]
    orientation: str
    features: Optional[dict] = None


def compare(previous: Optional[Frame], current: Frame, rules: SceneRules) -> dict:
    """The similarity columns of ``current``'s row; ``similar`` says whether it continues the scene."""
    if previous is None:
        return {**_NOT_MEASURED, "similar": False}
    gap = compute_capture_time_gap(previous.path, current.path)
    if "unknown" not in (previous.orientation, current.orientation) and previous.orientation != current.orientation:
        return {**_NOT_MEASURED, "similar": False}
    # A long pause is a break on its own. Otherwise frames that look alike chain on for as long as
    # the background stays the same: an hour at one pond becomes one scene of hundreds of photos.
    if gap is not None and 0 < rules.break_after_seconds < gap:
        return {**_NOT_MEASURED, "similar": False}
    if gap is not None and gap <= rules.same_scene_seconds:
        return {**_NOT_MEASURED, "similar": True}
    if previous.image is not None and current.image is not None and previous.image.shape == current.image.shape:
        previous.features = previous.features or prepare_akaze_features(previous.image)
        current.features = current.features or prepare_akaze_features(current.image)
    result = compute_image_similarity_akaze(previous.image, current.image,
                                            features1=previous.features, features2=current.features)
    return {**{k: result[k] for k in _SCORES}, "similar": result["similar"]}


def _number(value, default: float) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if f == f else default


def _was_compared(row) -> bool:
    return _number(row.get("feature_similarity"), -1.0) >= 0.0 or str(row.get("similar")) == "True"


@dataclass
class SceneTracker:
    """Numbers scenes while photos come in, and remembers what each photo was compared with."""

    rules: SceneRules
    kestrel_dir: str = ""
    previous: Optional[Frame] = None
    scene: int = 0                # scene of the previous photo
    highest: int = 0
    last_name: str = ""           # last analysed photo in name order
    unsettled: bool = False       # a photo was not compared with its neighbour, so settle at the end
    # photo -> (the photo it was compared with, same scene?)
    links: Dict[str, Tuple[Optional[str], bool]] = field(default_factory=dict)
    analysed: Set[str] = field(default_factory=set)   # every photo with a row from this run

    @classmethod
    def resume(cls, rules: SceneRules, kestrel_dir: str, database: pd.DataFrame, on_disk: Iterable[str],
               first_new: Optional[str], load: Callable[[str], Optional[Frame]]) -> "SceneTracker":
        """Carry on from the analysed photo before ``first_new`` in name order."""
        tracker = cls(rules, kestrel_dir)
        if database.empty:
            return tracker
        names = database["filename"].astype(str)
        tracker.scene = tracker.highest = int(database["scene_count"].max())
        tracker.last_name = names.max()
        before = [n for n in _chain(database, set(select_camera_images(on_disk)), {}) if first_new is None or n < first_new]
        if before:
            tracker.scene = int(database.loc[names == before[-1], "scene_count"].iloc[0])
            tracker.previous = load(before[-1])
        return tracker

    def place(self, frame: Frame, earlier_row: Optional[dict] = None) -> dict:
        """The scene columns for ``frame``.

        ``earlier_row`` is the photo's row from a failed attempt. If that got as far as comparing
        it, the comparison still holds, because the photos have not changed.
        """
        if earlier_row is not None and _was_compared(earlier_row):
            self.scene = int(_number(earlier_row.get("scene_count"), self.scene))
            self.highest = max(self.highest, self.scene)
            columns = {k: _number(earlier_row.get(k), -1.0) for k in _SCORES}
            columns["similar"] = str(earlier_row.get("similar")) == "True"
        else:
            columns = compare(self.previous, frame, self.rules)
            if not columns["similar"]:
                self.highest += 1
                self.scene = self.highest
            self.links[frame.name] = (self.previous.name if self.previous else None, bool(columns["similar"]))
        self.previous = frame
        if frame.name < self.last_name and not self.unsettled:
            self.unsettled = True
            mark_unsettled(self.kestrel_dir)
        self.last_name = max(self.last_name, frame.name)
        return {**columns, "scene_count": self.scene}


def drop_replaced_rows(database: pd.DataFrame, name: str, tracker: SceneTracker, stores: Iterable) -> pd.DataFrame:
    """``database`` without the rows this run wrote for the photo that ``name`` now stands for.

    That is the photo itself, read before its copy had finished, or the JPEG of a RAW whose file
    arrived later.
    """
    stem = os.path.splitext(name)[0].lower()
    is_raw = is_supported_image_file(name, RAW_EXTENSIONS)
    replaced = {n for n in tracker.analysed
                if n == name or (is_raw and os.path.splitext(n)[0].lower() == stem
                                 and is_supported_image_file(n, JPEG_EXTENSIONS))}
    tracker.analysed.add(name)
    if not replaced:
        return database
    tracker.analysed -= replaced - {name}
    for n in replaced - {name}:
        tracker.links.pop(n, None)
    for store in stores:
        store.remove(replaced)
    return database.loc[~database["filename"].astype(str).isin(replaced)].copy()


# ---- at the end of a run ----

def protected_scenes(scenedata: dict) -> Set[str]:
    """Ids of the scenes the user has worked on."""
    out = set()
    for sid, scene in (scenedata.get("scenes") or {}).items():
        if not isinstance(scene, dict):
            continue
        tags = scene.get("user_tags") or {}
        if (scene.get("name") or scene.get("status", "pending") != "pending" or tags.get("finalized")
                or tags.get("species") or tags.get("families")):
            out.add(str(sid))
    return out


def _chain(database: pd.DataFrame, on_disk: Set[str], links: dict) -> List[str]:
    """Analysed photos in name order, without the ones that were never comparable."""
    out = []
    for row in database.to_dict("records"):
        name = str(row["filename"])
        if name not in on_disk:
            continue
        if name not in links and str(row.get("species")) == "Error" and not _was_compared(row):
            continue
        out.append(name)
    return sorted(out)


def _missed_pairs(chain: List[str], links: dict, unsettled: Optional[List[str]]) -> List[tuple]:
    """(previous, photo) for every photo that was compared with something else.

    ``unsettled`` is the row order left by a run that stopped before settling: rows are appended as
    photos are analysed, so each was compared with the row above it.
    """
    before = dict(zip(chain[1:], chain))
    compared = {name: prev for name, (prev, _) in links.items()}
    if unsettled:
        kept = [n for n in unsettled if n in set(chain) and n not in links]
        compared.update(zip(kept[1:], kept))
    pairs = []
    for name in chain:
        prev = before.get(name)
        if name in compared:
            if compared[name] != prev:
                pairs.append((prev, name))
        elif prev in links:  # analysed in an earlier run, and a photo has turned up in front of it
            pairs.append((prev, name))
    return pairs


def _compare_missed(pairs: List[tuple], frames: Callable[[List[str]], Iterable[Frame]], rules: SceneRules) -> dict:
    """{photo: similarity columns}. Decodes each photo once, holding two at a time."""
    previous_of = {name: prev for prev, name in pairs}
    needed = sorted({n for pair in pairs for n in pair if n is not None})
    out, held = {}, None
    for frame in frames(needed):
        if frame.name in previous_of:
            prev = previous_of[frame.name]
            out[frame.name] = compare(held if held is not None and held.name == prev else None, frame, rules)
        held = frame
    return out


def assign_scenes(chain: List[str], scene_of: Dict[str, int], same: Dict[str, bool],
                  protected: Set[str], new: Set[str]) -> Dict[str, int]:
    """Scene numbers after settling.

    ``same[name]`` says whether a photo continues the scene of the one before it in ``chain``; a
    photo without an entry keeps the relation its current number expresses, which may be the user's
    own merge or split. Photos in ``new`` have only provisional numbers. Earlier scenes keep theirs,
    and only the rest of a scene that is cut in two moves to a new number.
    """
    movable = {n for n in new if str(scene_of[n]) not in protected}
    out: Dict[str, int] = {}
    fresh: Set[int] = set()
    highest = max(scene_of.values(), default=0)
    prev = last_kept = None

    def open_scene() -> int:
        nonlocal highest
        highest += 1
        fresh.add(highest)
        return highest

    def give_number(old: int, number: int) -> None:
        for n, s in out.items():
            if s == old:
                out[n] = number
        fresh.discard(old)

    for name in chain:
        mine = scene_of[name]
        joined = same.get(name, prev is not None and scene_of[prev] == mine)
        if name in movable:
            out[name] = out[prev] if joined and prev is not None else open_scene()
            prev = name
            continue
        keep = str(mine) in protected
        # Whether this scene began at an earlier photo, so that a new number here cuts it in two.
        continues = last_kept is not None and scene_of[last_kept] == mine
        number = out[last_kept] if continues else mine
        if prev is None:
            out[name] = mine
        elif joined:
            if out[prev] in fresh and (keep or not continues):
                give_number(out[prev], number)
                out[name] = number
            elif out[prev] not in fresh and out[prev] != number and (keep or str(out[prev]) in protected):
                out[name] = number
            else:
                out[name] = out[prev]
        elif name in same and continues and not keep:
            out[name] = open_scene()
        else:
            out[name] = number
        prev = last_kept = name
    if len(movable) == len(chain):  # nothing to preserve: number from 1, as an ordered run would
        order: Dict[int, int] = {}
        for name in chain:
            order.setdefault(out[name], len(order) + 1)
        out = {name: order[s] for name, s in out.items()}
    return out


def settle_scenes(database: pd.DataFrame, tracker: SceneTracker, on_disk: Iterable[str], scenedata: dict,
                  frames: Callable[[List[str]], Iterable[Frame]], unsettled: bool = False) -> Tuple[pd.DataFrame, Set[str]]:
    """(database, names whose scene changed), with every scene decided by the right neighbours.

    ``frames(names)`` yields those photos decoded, in order. Does nothing when every photo was
    compared with the one before it in name order.
    """
    links = tracker.links
    names = database["filename"].astype(str)
    chain = _chain(database, set(select_camera_images(on_disk)), links)
    pairs = _missed_pairs(chain, links, names.tolist() if unsettled else None)
    if not pairs:
        return database, set()
    columns = _compare_missed(pairs, frames, tracker.rules)
    same = {name: link[1] for name, link in links.items() if name in set(chain)}
    same.update((name, bool(c["similar"])) for name, c in columns.items())
    scene_of = {n: int(s) for n, s in zip(names, database["scene_count"])}
    number = assign_scenes(chain, scene_of, same, protected_scenes(scenedata), set(links))

    # A photo that could not be read goes with the scene in front of it, as during a run.
    final, scene = dict(scene_of), 0
    fresh_folder = set(links) >= set(chain)
    for name in sorted(scene_of):
        if name in number:
            scene = number[name]
            final[name] = scene
        elif fresh_folder:
            final[name] = scene

    database = database.copy()
    database["scene_count"] = [final[n] for n in names]
    rows = {n: i for i, n in zip(database.index, names)}
    for name, values in columns.items():
        for key, value in values.items():
            database.at[rows[name], key] = value
    moved = {n for n in final if final[n] != scene_of[n]}
    return database.sort_values("filename", kind="stable", ignore_index=True), moved


def read_unsettled(kestrel_dir: str) -> bool:
    try:
        with open(os.path.join(kestrel_dir, METADATA_FILENAME), encoding="utf-8") as f:
            return bool(json.load(f).get(UNSETTLED_KEY))
    except (OSError, ValueError, AttributeError):
        return False


def mark_unsettled(kestrel_dir: str) -> None:
    """Record that this folder's scenes need settling, in case the run stops before it gets there."""
    path = os.path.join(kestrel_dir, METADATA_FILENAME)
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        meta[UNSETTLED_KEY] = True
        write_json_atomic(path, meta, indent=2)
    except (OSError, ValueError, TypeError) as e:
        debug(f"[scenes] could not note unsettled scenes: {e}")  # only matters if this run is cut short
