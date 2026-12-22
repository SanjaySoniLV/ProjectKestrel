"""Send species names and favorites changed after publishing to a linked perch.

``Api`` in api_bridge.py validates the folder and signs in; the comparison and
the requests live here. Photos are matched by export file name, not by scene
number: regrouping a folder renumbers its scenes, while the perch keeps the
numbers it was published with.

A favorite is a like by the perch's owner, who can also add and remove likes on
Perch. ``synced_favorites`` in perch_link.json holds the favorites Kestrel has
already sent, so only changes made in Kestrel since then are sent. A like added
on Perch stays, and one removed on Perch is not put back.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import requests

from kestrel_analyzer.atomic_io import write_json_atomic
from kestrel_analyzer.family_names import update_scenedata
from perch_uploader import database_path, export_name, is_favorite_value

SYNCED_KEY = "synced_favorites"
_TIMEOUT = 15
_LIKE_WORKERS = 6
_STATUS_ERRORS = {401: "unauthorized", 403: "forbidden", 404: "not_found"}


class PerchSyncError(Exception):
    """``code`` is what the bridge returns to the UI as ``error``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class LocalPhoto:
    scenes: Counter = field(default_factory=Counter)
    favorite: bool = False


@dataclass
class FavoriteChanges:
    add: Dict[str, str] = field(default_factory=dict)      # asset id -> export name
    remove: Dict[str, str] = field(default_factory=dict)
    local: Set[str] = field(default_factory=set)           # local favorites that are on the perch

    def counts(self) -> Dict[str, int]:
        return {"added": len(self.add), "removed": len(self.remove)}


def link_path(folder: str) -> Path:
    return Path(folder) / ".kestrel" / "perch_link.json"


def read_link(folder: str) -> Optional[dict]:
    """perch_link.json of a linked folder, or None."""
    try:
        with open(link_path(folder), "r", encoding="utf-8") as f:
            link = json.load(f)
    except (OSError, ValueError):
        return None
    return link if isinstance(link, dict) and str(link.get("perch_id") or "").strip() else None


def tag_list(value) -> List[str]:
    """Names as the uploader and the Perch server store them, in order."""
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if str(x).strip()]


def _scene_id(value) -> str:
    try:
        return str(int(float(value)))
    except (TypeError, ValueError):
        return str(value or "")


def read_local_photos(folder: str) -> Dict[str, LocalPhoto]:
    """Export file name -> scene and favorite, from the folder's database."""
    photos: Dict[str, LocalPhoto] = {}
    try:
        with open(database_path(Path(folder) / ".kestrel"), "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                name = export_name(row.get("export_path"))
                if not name:
                    continue
                photo = photos.setdefault(name, LocalPhoto())
                photo.scenes[_scene_id(row.get("scene_count"))] += 1
                photo.favorite = photo.favorite or is_favorite_value(row.get("favorite"))
    except (OSError, ValueError, csv.Error) as e:
        raise PerchSyncError("folder_unreadable") from e
    return photos


def read_local_scenes(folder: str) -> dict:
    path = Path(folder) / ".kestrel" / "kestrel_scenedata.json"
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise PerchSyncError("folder_unreadable") from e
    scenes = update_scenedata(data).get("scenes") if isinstance(data, dict) else None
    return scenes if isinstance(scenes, dict) else {}


def _export_names(remote_scene: dict) -> List[str]:
    return [str(e.get("filename")) for e in remote_scene.get("exports") or [] if isinstance(e, dict)]


def _merged_names(scenes: List[dict], key: str) -> List[str]:
    return list(dict.fromkeys(name for s in scenes for name in tag_list(s["user_tags"].get(key))))


def tag_changes(remote_scenes, photos: Dict[str, LocalPhoto], local_scenes: dict) -> List[dict]:
    """Perch scenes whose confirmed names, or confirmed state, differ from Kestrel's.

    A perch scene can cover several local ones after a split or a regroup. It
    then gets all their names, and only once every one of them is confirmed:
    otherwise the perch would lose the name of a bird still waiting for review.
    """
    changes: List[dict] = []
    for remote in remote_scenes if isinstance(remote_scenes, list) else []:
        if not isinstance(remote, dict) or remote.get("kestrelSceneId") is None:
            continue
        found: Counter = Counter()
        for name in _export_names(remote):
            if name in photos:
                found.update(photos[name].scenes)
        ids = [sid for sid, _ in found.most_common()]
        local = [local_scenes.get(sid) for sid in ids]
        if not local or not all(_is_confirmed(s) for s in local):
            continue
        species, family = _merged_names(local, "species"), _merged_names(local, "families")
        remote_species = tag_list(remote.get("speciesList"))
        remote_family = tag_list(remote.get("familyList"))
        confirmed = remote.get("userTagsFinalized") is not False
        if confirmed and species == remote_species and family == remote_family:
            continue
        title = next((s["name"].strip() for s in local if isinstance(s.get("name"), str) and s["name"].strip()), "")
        changes.append({
            "kestrelSceneId": str(remote["kestrelSceneId"]),
            "title": title or f"Scene {ids[0]}",
            "species": species,
            "family": family,
            "remoteSpecies": remote_species,
            "remoteFamily": remote_family,
        })
    return changes


def _is_confirmed(scene) -> bool:
    tags = scene.get("user_tags") if isinstance(scene, dict) else None
    return isinstance(tags, dict) and tags.get("finalized") is True


def favorite_changes(remote_scenes, photos: Dict[str, LocalPhoto], liked: Set[str], synced: Set[str]) -> FavoriteChanges:
    """Likes to add and remove so the perch gets the favorites changed in Kestrel.

    ``liked`` holds the asset ids the owner likes on Perch, ``synced`` the
    export names Kestrel has already sent.
    """
    out = FavoriteChanges()
    for scene in remote_scenes if isinstance(remote_scenes, list) else []:
        for export in (scene.get("exports") or []) if isinstance(scene, dict) else []:
            name, asset = str(export.get("filename")), str(export.get("assetId"))
            photo = photos.get(name)
            if photo is None:
                continue
            if photo.favorite:
                out.local.add(name)
                if name not in synced and asset not in liked:
                    out.add[asset] = name
            elif name in synced and asset in liked:
                out.remove[asset] = name
    return out


class PerchSync:
    """One linked folder compared with its perch."""

    def __init__(self, api_base: str, headers: Dict[str, str], folder: str, link: dict):
        self.folder = folder
        self.link = link
        self.headers = headers
        self.perch_url = f"{api_base}/v1/perches/{str(link['perch_id']).strip()}"
        self.tags: List[dict] = []
        self.favorites = FavoriteChanges()

    def _request(self, method: str, path: str = "", **kwargs) -> dict:
        kwargs.setdefault("timeout", _TIMEOUT)
        try:
            r = requests.request(method, self.perch_url + path, headers=self.headers, **kwargs)
        except requests.RequestException as e:
            raise PerchSyncError("unreachable") from e
        try:
            body = r.json()
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}
        if r.status_code != 200:
            code = _STATUS_ERRORS.get(r.status_code) or str(body.get("error") or f"http_{r.status_code}")
            raise PerchSyncError(code)
        return body

    def compare(self) -> "PerchSync":
        photos = read_local_photos(self.folder)
        detail = self._request("GET")
        scenes = detail.get("scenes")
        if not isinstance(scenes, list):
            raise PerchSyncError("bad_shape")
        self.tags = tag_changes(scenes, photos, read_local_scenes(self.folder))
        synced = set(tag_list(self.link.get(SYNCED_KEY)))
        if synced or any(p.favorite for p in photos.values()):
            owner = str(((detail.get("perch") or {}).get("owner") or {}).get("userId") or "")
            likers = self._request("GET", "/likers").get("likersByAsset") or {}
            liked = {asset for asset, users in likers.items() if owner in users}
            self.favorites = favorite_changes(scenes, photos, liked, synced)
        return self

    def push(self) -> Dict[str, Any]:
        """Send what ``compare`` found. Names go in one request, favorites one by one."""
        reply: dict = {}
        if self.tags:
            scenes = [{k: c[k] for k in ("kestrelSceneId", "species", "family")} for c in self.tags]
            reply = self._request("PATCH", "/scenes", json={"scenes": scenes}, timeout=30)
        failed = self._push_favorites()
        skipped = reply.get("skipped")
        return {
            "updated": int(reply.get("updated") or 0),
            "skipped": skipped if isinstance(skipped, list) else [],
            "favorites": {**self.favorites.counts(), "failed": len(failed)},
        }

    def _push_favorites(self) -> Set[str]:
        fav = self.favorites
        jobs = [("POST", a) for a in fav.add] + [("DELETE", a) for a in fav.remove]

        def send(job) -> Optional[str]:
            method, asset = job
            try:
                self._request(method, f"/assets/{asset}/like")
            except PerchSyncError:
                return asset
            return None

        with ThreadPoolExecutor(max_workers=_LIKE_WORKERS) as pool:
            failed = {asset for asset in pool.map(send, jobs) if asset}
        # A failed change keeps its old state in the list, so the next sync offers it again.
        not_added = {name for asset, name in fav.add.items() if asset in failed}
        not_removed = {name for asset, name in fav.remove.items() if asset in failed}
        self.link[SYNCED_KEY] = sorted((fav.local - not_added) | not_removed)
        write_json_atomic(link_path(self.folder), self.link, indent=2, newline=None)
        return failed
