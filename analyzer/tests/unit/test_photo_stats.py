"""Lifetime photography stats: folder summaries, backfill flag, totals, crops."""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import photo_stats  # noqa: E402

pytestmark = pytest.mark.unit

FIELDS = ['filename', 'species', 'species_confidence', 'family', 'quality', 'crop_path',
          'scene_count', 'capture_time', 'culled', 'favorite', 'crops_json']


def _row(fn, species, conf, scene, taken, family='Sparrows', crop=None, quality=0.5, culled='', fav=''):
    return {'filename': fn, 'species': species, 'species_confidence': conf, 'family': family,
            'quality': quality, 'crop_path': crop if crop is not None else f'.kestrel\\crop\\{fn}_crop_0.jpg',
            'scene_count': scene, 'capture_time': taken, 'culled': culled, 'favorite': fav, 'crops_json': '[]'}


def _folder(root: Path, rows, scenedata=None, crops=True):
    k = root / '.kestrel'
    (k / 'crop').mkdir(parents=True)
    with open(k / 'kestrel_database.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    if scenedata is not None:
        (k / 'kestrel_scenedata.json').write_text(json.dumps(scenedata), encoding='utf-8')
    if crops:
        from PIL import Image
        for r in rows:
            if r['crop_path'] != 'N/A':
                Image.new('RGB', (800, 600), (90, 120, 60)).save(k / 'crop' / f"{r['filename']}_crop_0.jpg")
    return str(root), str(k)


@pytest.fixture(autouse=True)
def appdata(tmp_path, monkeypatch):
    d = tmp_path / 'appdata'
    monkeypatch.setattr(photo_stats, '_get_user_data_dir', lambda: str(d))
    return d


ROWS = [
    _row('a.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00', quality=0.4),
    _row('b.CR3', 'Song Sparrow', 0.95, 1, '2025-05-01T07:00:01', quality=0.8, fav='1'),
    _row('c.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:02', culled='reject'),
    _row('d.CR3', 'Great Blue Heron', 0.92, 2, '2025-06-01T09:00:00', culled='accept'),
    _row('e.CR3', 'Song Sparrow', 0.4, 3, '2025-06-02T09:00:00'),           # low confidence
    _row('f.CR3', 'Unknown', 0.0, 4, '2025-06-03T09:00:00', crop='N/A'),     # no bird found
    _row('g.CR3', 'White-tailed Deer', 0.9, 5, '2025-06-04T09:00:00', family='N/A'),  # wildlife
]


def test_summary_counts_subjects_scenes_and_species():
    s = photo_stats.summarize_rows(ROWS, {})
    assert s['photos'] == 7
    assert (s['bird_photos'], s['birds_detected']) == (5, 5)
    assert (s['animal_photos'], s['animals_detected']) == (1, 1)
    assert s['scenes'] == 3
    assert s['species_scenes'] == {'Song Sparrow': 1, 'Great Blue Heron': 1}
    assert s['species_photos'] == {'Song Sparrow': 3, 'Great Blue Heron': 1}
    assert (s['favorites'], s['accepted'], s['rejected']) == (1, 1, 1)
    assert (s['shoots'], s['timed_photos']) == (5, 7)
    assert s['months']['2025-05'] == {'bird_photos': 3, 'species': {'Song Sparrow': 3}}
    # The thumbnail is the best photo that is both confident and good enough.
    assert s['_crops']['Song Sparrow']['crop'].endswith('b.CR3_crop_0.jpg')
    assert 'Great Blue Heron' in s['_crops']


def test_several_birds_in_one_photo_count_separately():
    crops = json.dumps([{'subject': 'bird'}, {'subject': 'bird'}, {'subject': 'mammal'}])
    row = {**_row('x.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00'), 'crops_json': crops}
    s = photo_stats.summarize_rows([row], {})
    assert (s['birds_detected'], s['animals_detected']) == (2, 1)


def test_finalized_scene_tags_override_the_classifier():
    sd = {'scenes': {'3': {'user_tags': {'finalized': True, 'species': ["Lincoln's Sparrow"]}}}}
    s = photo_stats.summarize_rows(ROWS, sd)
    assert s['species_scenes']["Lincoln's Sparrow"] == 1
    assert s['species_photos']["Lincoln's Sparrow"] == 1


def test_low_quality_crops_are_not_kept_as_thumbnails():
    rows = [_row('a.CR3', 'Song Sparrow', 0.95, 1, '2025-05-01T07:00:00', quality=0.2)]
    assert photo_stats.summarize_rows(rows, {})['_crops'] == {}


def test_collect_then_backfill_flag_and_totals(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS)
    assert photo_stats.needs_refresh(root, k)
    photo_stats.collect_folder(root, k)
    assert not photo_stats.needs_refresh(root, k)

    # Any change to the database (a favorite, a cull) marks the entry stale.
    os.utime(os.path.join(k, 'kestrel_database.csv'), (1, 1))
    assert photo_stats.needs_refresh(root, k)

    store = photo_stats.load_store()
    total = photo_stats.aggregate(store)
    assert total['bird_photos'] == 5 and total['species_count'] == 2
    assert total['avg_burst'] == round(5 / 3, 1)
    assert total['top_by_photos'][0] == {'name': 'Song Sparrow', 'count': 3}
    assert photo_stats.crop_bytes(store, 'Song Sparrow').startswith(b'\xff\xd8')


def test_folder_id_is_written_once_and_survives_a_metadata_rewrite(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS, crops=False)
    photo_stats.collect_folder(root, k)
    fid = json.loads(Path(k, 'kestrel_metadata.json').read_text())['folder_id']
    # A Cloud Compute merge replaces the metadata file without the ID.
    Path(k, 'kestrel_metadata.json').write_text('{"analyzer": "cloud"}')
    photo_stats.collect_folder(root, k)
    meta = json.loads(Path(k, 'kestrel_metadata.json').read_text())
    assert meta == {'analyzer': 'cloud', 'folder_id': fid}
    store = photo_stats.load_store()
    assert list(store['folders']) == [fid]
    assert len(store['folders'][fid]['history']) == 2


def test_the_same_folder_seen_from_another_path_counts_once(tmp_path):
    a = _folder(tmp_path / 'a', ROWS, crops=False)
    photo_stats.collect_folder(*a)
    copy = tmp_path / 'nas-mount'
    import shutil
    shutil.copytree(tmp_path / 'a', copy)
    photo_stats.collect_folder(str(copy), str(copy / '.kestrel'))
    total = photo_stats.aggregate(photo_stats.load_store())
    assert total['folders'] == 1 and total['bird_photos'] == 5


def test_a_removed_folder_leaves_the_totals_until_added_back(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS, crops=False)
    photo_stats.collect_folder(root, k)
    store = photo_stats.load_store()
    entry_id = next(iter(store['folders']))
    assert photo_stats.set_folder_excluded(entry_id, True)
    photo_stats.collect_folder(root, k)   # re-opening the folder keeps it removed
    store = photo_stats.load_store()
    assert photo_stats.aggregate(store)['bird_photos'] == 0
    assert photo_stats.folder_list(store)[0]['excluded'] is True
    photo_stats.set_folder_excluded(entry_id, False)
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 5


def test_editor_opens_are_counted():
    photo_stats.count_editor_opens(3)
    photo_stats.count_editor_opens(2)
    assert photo_stats.aggregate(photo_stats.load_store())['editor_opens'] == 5


def test_crop_paths_cannot_leave_the_kestrel_folder(tmp_path):
    root, k = _folder(tmp_path / 'x', ROWS, crops=False)
    (tmp_path / 'secret.jpg').write_bytes(b'x')
    assert photo_stats._resolve_crop(k, '..\\..\\secret.jpg') is None
    assert photo_stats._resolve_crop(k, '.kestrel/../../secret.jpg') is None


# ── Frontend: which stats the pane and share card show (js/photo-stats.js) ──

_JS = Path(__file__).resolve().parent.parent.parent / 'js' / 'photo-stats.js'


def _js(expr: str):
    import shutil
    import subprocess
    node = shutil.which('node')
    if node is None:
        pytest.skip('no node runtime')
    script = (
        "const fs = require('fs'); global.window = global; global.T = globalThis.T;"
        "Number.prototype.toLocaleString = function () { return new Intl.NumberFormat('en-US').format(this); };"
        "eval(fs.readFileSync(process.argv[1], 'utf8')); const S = window.KestrelStats;"
        f"console.log(JSON.stringify({expr}));"
    )
    res = subprocess.run([node, '-e', script, str(_JS)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


BASE = ("{photos: 10000, bird_photos: 8000, birds_detected: 9100, animal_photos: 0, animals_detected: 0,"
        " species_count: 40, avg_burst: 5, avg_shoot: 310, compute_hours: 12.5, first_taken: '2019-04-01T00:00:00'")


def test_culling_shows_only_features_in_use_against_all_photos():
    out = _js(f"S.culling({BASE}, accepted: 0, rejected: 6500, favorites: 120, editor_opens: 0}})")
    assert [t['key'] for t in out] == ['rejected', 'favorites']
    assert out[0] == {'key': 'rejected', 'label': 'Rejected', 'value': '6,500', 'sub': '65% of 10,000 photos'}
    assert out[1]['sub'] == '1% of 10,000 photos'   # never rounds a real count down to 0%


def test_editor_opens_say_since_when_they_are_counted():
    out = _js(f"S.culling({BASE}, accepted: 0, rejected: 0, favorites: 0, editor_opens: 40}})")
    assert out == [{'key': 'editor', 'label': 'Opened in your editor', 'value': '40',
                    'sub': 'Since Project Kestrel v7.4.0'}]


def test_wildlife_tiles_appear_once_there_is_wildlife():
    birds_only = _js(f"S.found({BASE}}}).map(t => t.key)")
    assert birds_only == ['bird_photos', 'birds', 'species']
    both = _js(f"S.found({{...{BASE}}}, animal_photos: 12, animals_detected: 14}}).map(t => t.key)")
    assert both == ['bird_photos', 'birds', 'species', 'animal_photos', 'animals']


def test_habits_and_overview_card_tiles():
    assert _js(f"S.habits({BASE}}}).map(t => t.value)") == ['5', '310', '12.5', '2019']
    tiles = _js(f"S.overviewTiles({BASE}, rejected: 6500, favorites: 0, accepted: 0}})")
    # Three tiles leave room for birds detected.
    assert [t['label'] for t in tiles] == ['Species', 'Birds detected', 'Rejected', 'Photos per burst']
    assert tiles[2]['value'] == '65%'


def test_milestone_shows_kept_and_rejected_as_shares_and_favorites_as_a_count():
    out = _js(f"S.milestoneCull({BASE}, accepted: 2000, rejected: 6500, favorites: 120, editor_opens: 40}})")
    assert out == [{'key': 'accepted', 'label': 'Kept', 'value': '20%'},
                   {'key': 'rejected', 'label': 'Rejected', 'value': '65%'},
                   {'key': 'favorites', 'label': 'Favorites', 'value': '120'}]


# ── Account sync (stats_sync.py) ──────────────────────────────────────────────

class _FakeClient:
    def __init__(self):
        self.bodies = []

    def sync_photo_stats(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        return {'ok': True}


def _two_folders(tmp_path):
    a = _folder(tmp_path / 'a', ROWS, crops=False)
    b = _folder(tmp_path / 'b', ROWS[:2], crops=False)
    photo_stats.collect_folder(*a)
    photo_stats.collect_folder(*b)
    return a, b


SETTINGS = {'kestrel_impact_total_files': 1234, 'kestrel_impact_total_seconds': 7200.5}
MACHINE = '11111111-2222-3333-4444-555555555555'


def test_sync_sends_nothing_until_the_user_opts_in(tmp_path):
    import stats_sync
    _two_folders(tmp_path)
    client = _FakeClient()
    assert stats_sync.run(client, SETTINGS, MACHINE, '7.4.0') == {'folders': 0, 'removed': 0}
    assert client.bodies == []


def test_sync_sends_numbers_never_paths_then_only_changes(tmp_path):
    import stats_sync
    a, _b = _two_folders(tmp_path)
    photo_stats.update_sync(enabled=True)
    client = _FakeClient()
    assert stats_sync.run(client, SETTINGS, MACHINE, '7.4.0') == {'folders': 2, 'removed': 0}
    body = client.bodies[0]
    assert body['counters'] == {'machine_id': MACHINE, 'processed': 1234, 'compute_seconds': 7200, 'editor_opens': 0}
    sent = body['folders'][0]
    assert {'folder_id', 'updated', 'stats_version', 'bird_photos', 'species_photos', 'months'} <= set(sent)
    text = json.dumps(body)
    assert str(tmp_path) not in text and 'path' not in sent and 'name' not in sent and 'history' not in sent

    # Nothing changed: only the counters go again.
    client = _FakeClient()
    stats_sync.run(client, SETTINGS, MACHINE, '7.4.0')
    assert [b['folders'] for b in client.bodies] == [[]]

    # A re-summarised folder is sent again; a removed one is deleted remotely.
    os.utime(os.path.join(a[1], 'kestrel_database.csv'), (1, 1))
    store = photo_stats.load_store()
    fid_a = photo_stats.folder_id(a[0], a[1], store)
    store['folders'][fid_a]['updated'] += 5
    photo_stats._save_store(store)
    other = next(f for f in store['folders'] if f != fid_a)
    photo_stats.set_folder_excluded(other, True)
    client = _FakeClient()
    assert stats_sync.run(client, SETTINGS, MACHINE, '7.4.0') == {'folders': 1, 'removed': 1}
    assert client.bodies[0]['removed'] == [other]
    assert stats_sync.plan(photo_stats.load_store()) == ([], [])


def test_sync_batches_and_skips_counters_without_a_machine_id(tmp_path, monkeypatch):
    import stats_sync
    monkeypatch.setattr(stats_sync, 'BATCH', 1)
    _two_folders(tmp_path)
    photo_stats.update_sync(enabled=True)
    client = _FakeClient()
    stats_sync.run(client, SETTINGS, '', '7.4.0')
    assert [len(b['folders']) for b in client.bodies] == [1, 1]
    assert all('counters' not in b for b in client.bodies)


def test_a_failed_send_is_retried_next_time(tmp_path):
    import stats_sync
    _two_folders(tmp_path)
    photo_stats.update_sync(enabled=True)

    class Down:
        def sync_photo_stats(self, body):
            raise OSError('offline')

    with pytest.raises(OSError):
        stats_sync.run(Down(), SETTINGS, MACHINE, '7.4.0')
    assert len(stats_sync.plan(photo_stats.load_store())[0]) == 2


def test_sync_status_line():
    assert _js("S.syncStatus({enabled: true, synced: 12, pending: 0})") == '12 folders synced'
    assert _js("S.syncStatus({enabled: true, synced: 3, pending: 1})") == '1 folder waiting to sync'
    assert _js("S.syncStatus({enabled: false, synced: 3, pending: 0})") == ''


def test_bridge_reports_sync_state_and_only_syncs_when_signed_in(tmp_path, monkeypatch):
    import stats_bridge
    import stats_sync
    started = []
    monkeypatch.setattr(stats_sync, 'run_async', lambda *a, **k: started.append(a) or True)

    class Bridge(stats_bridge.StatsBridgeMixin):
        signed_in = False

        def _check_auth_token(self):
            return (('t', None, None) if self.signed_in
                    else (None, None, {'success': False, 'error': 'not_signed_in'}))

        def _auth_make_client(self):
            return object(), None

    _two_folders(tmp_path)
    br = Bridge()
    res = br.get_photo_stats()
    assert res['sync'] == {'enabled': False, 'signed_in': False, 'synced': 0, 'pending': 2}
    assert started == []
    br.signed_in = True
    res = br.set_stats_sync(True)
    assert res['success'] and res['sync']['enabled'] and res['sync']['signed_in']
    assert len(started) == 1


def _rewrite_csv(kestrel_dir, rows):
    with open(os.path.join(kestrel_dir, 'kestrel_database.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def _refresh(skip=None):
    import threading
    done = threading.Event()
    counted = []
    assert photo_stats.refresh_stale_async(skip=skip, done=lambda n: (counted.append(n), done.set()))
    assert done.wait(10)
    return counted[0]


def test_a_folder_summarised_mid_analysis_is_caught_up_without_reopening(tmp_path):
    # Opened while an analysis (or a Cloud Compute merge) had written 2 photos.
    root, k = _folder(tmp_path / 'outing', ROWS[:2], crops=False)
    photo_stats.collect_folder(root, k)
    assert photo_stats.aggregate(photo_stats.load_store())['photos'] == 2
    # The run finishes later, outside this app's queue.
    _rewrite_csv(k, ROWS)
    assert photo_stats.stale_folders(photo_stats.load_store()) == [(os.path.realpath(root), os.path.join(os.path.realpath(root), '.kestrel'))]
    assert _refresh() == 1
    store = photo_stats.load_store()
    assert photo_stats.aggregate(store)['photos'] == 7
    assert len(store['folders']) == 1 and photo_stats.stale_folders(store) == []


def test_refresh_leaves_folders_being_written_and_removed_or_offline_ones(tmp_path):
    import shutil
    busy = _folder(tmp_path / 'busy', ROWS[:1], crops=False)
    gone = _folder(tmp_path / 'gone', ROWS[:1], crops=False)
    removed = _folder(tmp_path / 'removed', ROWS[:1], crops=False)
    for f in (busy, gone, removed):
        photo_stats.collect_folder(*f)
        _rewrite_csv(f[1], ROWS)
    store = photo_stats.load_store()
    fid = photo_stats.folder_id(removed[0], removed[1], store)
    photo_stats.set_folder_excluded(fid, True)
    shutil.rmtree(gone[0])
    assert [r for r, _ in photo_stats.stale_folders(photo_stats.load_store())] == [os.path.realpath(busy[0])]
    assert _refresh(skip=lambda root: True) == 0
