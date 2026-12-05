"""Opt-in sync of photography stats to the user's Kestrel account.

Off by default. When the user turns it on (Settings > Stats) and is signed in,
folder summaries from ``photo_stats`` are sent to the account service, which
keeps one row per folder ID, so the same folder opened from several computers
counts once. Only counts, dates and English species names are sent: folder
paths, folder names and the species thumbnails stay on this computer.

The store's ``sync`` block records the choice and what was sent
(``{folder_id: updated}``), so each run sends only what changed: new or
re-summarised folders, folders the user removed (or that got a new ID), and
this computer's running counters.
"""
from __future__ import annotations

import threading

import photo_stats
from settings_utils import info, warn

BATCH = 100
_MAX_ROUNDS = 100   # 10,000 folders a run; the rest go next time
_FOLDER_FIELDS = (
    'photos', 'bird_photos', 'birds_detected', 'animal_photos', 'animals_detected', 'scenes',
    'shoots', 'timed_photos', 'favorites', 'accepted', 'rejected', 'rated',
    'first_taken', 'last_taken', 'species_scenes', 'species_photos', 'months',
)


def sync_state(store: dict) -> dict:
    state = store.get('sync')
    if not isinstance(state, dict):
        state = {}
    sent = state.get('sent')
    return {'enabled': bool(state.get('enabled')), 'sent': sent if isinstance(sent, dict) else {}}


def folder_payload(fid: str, entry: dict, app_version: str) -> dict:
    """What the server stores for one folder. Never the path or name."""
    out = {k: entry.get(k) for k in _FOLDER_FIELDS if entry.get(k) not in (None, '')}
    out.update({'folder_id': fid, 'updated': int(entry.get('updated') or 0),
                'stats_version': int(entry.get('version') or 0), 'app_version': app_version})
    return out


def plan(store: dict) -> tuple[list[str], list[str]]:
    """(folder IDs to send, folder IDs to remove from the account)."""
    sent = sync_state(store)['sent']
    folders = store.get('folders', {})
    send, remove = [], []
    for fid, entry in folders.items():
        if isinstance(entry, dict) and not entry.get('excluded') and sent.get(fid) != entry.get('updated'):
            send.append(fid)
    for fid in sent:
        entry = folders.get(fid)
        if not isinstance(entry, dict) or entry.get('excluded'):
            remove.append(fid)
    return send, remove


def counters_payload(store: dict, settings: dict, machine_id: str) -> dict | None:
    if not machine_id or len(machine_id) < 8:
        return None
    return {
        'machine_id': machine_id,
        'processed': int(settings.get('kestrel_impact_total_files') or 0),
        'compute_seconds': int(float(settings.get('kestrel_impact_total_seconds') or 0)),
        'editor_opens': int(store.get('counters', {}).get('editor_opens') or 0),
    }


def run(client, settings: dict, machine_id: str, app_version: str) -> dict:
    """Send everything pending. Raises the client's errors; records progress per batch."""
    folders_sent = removed = 0
    counters = counters_payload(photo_stats.load_store(), settings, machine_id)
    for _ in range(_MAX_ROUNDS):
        store = photo_stats.load_store()
        if not sync_state(store)['enabled']:
            break
        send, remove = plan(store)
        send, remove = send[:BATCH], remove[:BATCH]
        if not send and not remove and counters is None:
            break
        body: dict = {'folders': [folder_payload(f, store['folders'][f], app_version) for f in send],
                      'removed': remove}
        if counters is not None:
            body['counters'] = counters
            counters = None
        client.sync_photo_stats(body)
        photo_stats.update_sync(sent={f: store['folders'][f].get('updated') for f in send}, removed=remove)
        folders_sent += len(send)
        removed += len(remove)
    if folders_sent or removed:
        info(f'[stats] synced {folders_sent} folders, removed {removed}')
    return {'folders': folders_sent, 'removed': removed}


_lock = threading.Lock()
_running = False
_again = False


def run_async(make_client, load_settings, machine_id: str, app_version: str) -> bool:
    """Sync in a background thread. A request while one runs queues one more run."""
    global _running, _again
    with _lock:
        if _running:
            _again = True
            return False
        _running = True

    def _work():
        global _running, _again
        try:
            while True:
                client = make_client()
                if client is None:
                    break
                run(client, load_settings(), machine_id, app_version)
                with _lock:
                    if not _again:
                        break
                    _again = False
        except Exception as e:  # network/auth errors: try again on the next trigger
            warn(f'[stats] sync failed: {e}')
        finally:
            with _lock:
                _running = False
                _again = False

    threading.Thread(target=_work, name='kestrel-stats-sync', daemon=True).start()
    return True
