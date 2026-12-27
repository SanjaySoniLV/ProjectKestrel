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


def _widow_scene(species):
    return {'scenes': {'1': {'user_tags': {'finalized': True, 'species': species}}}}


def test_finalized_tag_crop_ignores_the_model_species():
    t = '2025-06-01T21:00:00'
    rows = [_row(f'w{i}.CR3', 'Eastern Whip-poor-will', 0.97, 1, t, quality=0.5) for i in range(3)]
    rows.append(_row('fav.CR3', 'Eastern Whip-poor-will', 0.1, 1, t, quality=0.55, fav='1'))
    rows.append(_row('rej.CR3', 'Eastern Whip-poor-will', 0.99, 1, t, quality=0.99, culled='reject'))
    name = "Chuck-will's-widow"
    s = photo_stats.summarize_rows(rows, _widow_scene([name]))
    assert s['species_scenes'][name] == 1
    crop = s['_crops'][name]
    assert 'fav.CR3' in crop['crop']
    assert not crop.get('fallback')


def test_multi_species_finalized_scene_matches_a_row_or_skips():
    t = '2025-06-01T21:00:00'
    whip = _row('whip.CR3', 'Eastern Whip-poor-will', 0.95, 1, t, quality=0.8)
    chuck = _row('chuck.CR3', 'Eastern Whip-poor-will', 0.95, 1, t, quality=0.6)
    chuck['crops_json'] = json.dumps([_crop("Chuck-will's-widow", 0.2)])
    both = ["Chuck-will's-widow", 'Eastern Whip-poor-will']
    s = photo_stats.summarize_rows([whip, chuck], _widow_scene(both))
    assert 'chuck.CR3' in s['_crops']["Chuck-will's-widow"]['crop']
    assert 'whip.CR3' in s['_crops']['Eastern Whip-poor-will']['crop']
    only = _row('only.CR3', 'Eastern Whip-poor-will', 0.95, 1, t, quality=0.9)
    missed = photo_stats.summarize_rows([only], _widow_scene(["Chuck-will's-widow", 'Common Poorwill']))
    assert "Chuck-will's-widow" not in missed['_crops']
    assert 'Common Poorwill' not in missed['_crops']
    assert missed['species_scenes']["Chuck-will's-widow"] == 1


def test_soft_user_tagged_scene_keeps_a_fallback_a_sharp_crop_replaces():
    name = "Chuck-will's-widow"
    soft = _row('soft.CR3', 'Eastern Whip-poor-will', 0.99, 1, '2025-06-01T21:00:00', quality=0.1, fav='1')
    s = photo_stats.summarize_rows([soft], _widow_scene([name]))
    assert s['_crops'][name]['fallback'] is True
    assert 'soft.CR3' in s['_crops'][name]['crop']
    sharp = _row('sharp.CR3', name, 0.96, 2, '2025-07-01T21:00:00', quality=0.7)
    replaced = photo_stats.summarize_rows([soft, sharp], _widow_scene([name]))
    assert 'sharp.CR3' in replaced['_crops'][name]['crop']
    assert not replaced['_crops'][name].get('fallback')
    kept = photo_stats.summarize_rows([sharp, soft], _widow_scene([name]))
    assert 'sharp.CR3' in kept['_crops'][name]['crop']
    assert not kept['_crops'][name].get('fallback')


def test_rejected_photos_are_not_a_user_tag_thumbnail():
    name = "Chuck-will's-widow"
    row = _row('rej.CR3', 'Eastern Whip-poor-will', 0.99, 1, '2025-06-01T21:00:00', quality=0.9, culled='reject')
    s = photo_stats.summarize_rows([row], _widow_scene([name]))
    assert name not in s['_crops']
    assert s['species_scenes'][name] == 1


def test_low_quality_crops_are_not_kept_as_thumbnails():
    rows = [_row('a.CR3', 'Song Sparrow', 0.95, 1, '2025-05-01T07:00:00', quality=0.2)]
    assert photo_stats.summarize_rows(rows, {})['_crops'] == {}


def test_species_thumbnail_prefers_favorites_then_accepts_then_quality():
    def crop(rows):
        return photo_stats.summarize_rows(rows, {})['_crops']['Song Sparrow']['crop']
    t = '2025-05-01T07:00:00'
    sharp = _row('sharp.CR3', 'Song Sparrow', 0.95, 1, t, quality=0.9)
    kept = _row('kept.CR3', 'Song Sparrow', 0.95, 2, t, quality=0.6, culled='accept')
    fav = _row('fav.CR3', 'Song Sparrow', 0.95, 3, t, quality=0.5, fav='1')
    rejected = _row('rej.CR3', 'Song Sparrow', 0.95, 4, t, quality=0.99, culled='reject')
    assert 'sharp' in crop([sharp, _row('soft.CR3', 'Song Sparrow', 0.95, 1, t, quality=0.5)])
    assert 'kept' in crop([sharp, kept, rejected])
    assert 'fav' in crop([sharp, kept, fav, rejected])


def test_families_add_up_from_species(tmp_path):
    t = '2025-05-01T07:00:00'
    rows = [_row('a.CR3', 'Song Sparrow', 0.9, 1, t), _row('b.CR3', 'Chipping Sparrow', 0.9, 2, t),
            _row('c.CR3', 'Mallard', 0.9, 3, t, family='Ducks'), _row('d.CR3', 'Mallard', 0.9, 4, t, family='Ducks'),
            _row('e.CR3', 'Mallard', 0.9, 5, t, family='Ducks')]
    s = photo_stats.summarize_rows(rows, {})
    assert s['families'] == {'Song Sparrow': 'Sparrows', 'Chipping Sparrow': 'Sparrows', 'Mallard': 'Ducks'}
    photo_stats.collect_folder(*_folder(tmp_path / 'a', rows, crops=False))
    total = photo_stats.aggregate(photo_stats.load_store())
    assert total['family_count'] == 2
    assert total['top_families_by_photos'] == [{'name': 'Ducks', 'count': 3}, {'name': 'Sparrows', 'count': 2}]
    import rewind
    r = rewind.summary(photo_stats.load_store(), '2025')
    assert r['family_count'] == 2 and r['top_families_by_scenes'][0] == {'name': 'Ducks', 'count': 3}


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


def _refuse_to_open(monkeypatch, name):
    """Another program holds the file: open() fails as it does on Windows."""
    import builtins
    real = builtins.open

    def _open(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and os.path.basename(os.fspath(file)) == name:
            raise PermissionError(13, 'Permission denied')
        return real(file, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', _open)
    monkeypatch.setattr('time.sleep', lambda _s: None)


def test_a_locked_stats_file_is_never_replaced_by_an_empty_one(tmp_path, monkeypatch):
    photo_stats.collect_folder(*_folder(tmp_path / 'first', ROWS, crops=False))
    second = _folder(tmp_path / 'second', ROWS, crops=False)
    with monkeypatch.context() as m:
        _refuse_to_open(m, 'photo_stats.json')
        with pytest.raises(OSError):
            photo_stats.collect_folder(*second)
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 5
    photo_stats.collect_folder(*second)
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 10


def test_a_damaged_stats_file_is_restored_from_its_backup(tmp_path):
    photo_stats.collect_folder(*_folder(tmp_path / 'first', ROWS, crops=False))
    photo_stats.count_editor_opens(1)   # the save that writes the backup
    store_file = Path(photo_stats.stats_dir(), 'photo_stats.json')
    store_file.write_text('{"folders": {', encoding='utf-8')
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 5
    photo_stats.collect_folder(*_folder(tmp_path / 'second', ROWS, crops=False))
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 10
    assert store_file.with_name('photo_stats.json.damaged').read_text(encoding='utf-8') == '{"folders": {'


def test_unreadable_folder_metadata_is_left_alone(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS, crops=False)
    meta = Path(k, 'kestrel_metadata.json')
    meta.write_text('{"pipeline_version": "4.0.0"', encoding='utf-8')
    photo_stats.collect_folder(root, k)
    assert meta.read_text(encoding='utf-8') == '{"pipeline_version": "4.0.0"'
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 5


def test_a_crop_path_on_another_drive_does_not_lose_the_folder(tmp_path, monkeypatch):
    def _different_drives(_paths):
        raise ValueError("Paths don't have the same drive")
    root, k = _folder(tmp_path / 'outing', ROWS)
    with monkeypatch.context() as m:
        m.setattr(os.path, 'commonpath', _different_drives)
        photo_stats.collect_folder(root, k)
    store = photo_stats.load_store()
    assert photo_stats.aggregate(store)['bird_photos'] == 5 and store['crops'] == {}


def test_a_new_stats_version_keeps_old_totals_until_each_folder_is_reopened(tmp_path, monkeypatch):
    a, b = (_folder(tmp_path / n, ROWS, crops=False) for n in ('a', 'b'))
    photo_stats.collect_folder(*a)
    photo_stats.collect_folder(*b)
    old = photo_stats.STATS_VERSION
    monkeypatch.setattr(photo_stats, 'STATS_VERSION', old + 1)
    assert photo_stats.aggregate(photo_stats.load_store())['bird_photos'] == 10
    assert photo_stats.needs_refresh(*a)
    photo_stats.collect_folder(*a)
    store = photo_stats.load_store()
    assert sorted(e['version'] for e in store['folders'].values()) == [old, old + 1]
    assert photo_stats.aggregate(store)['bird_photos'] == 10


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
    res = subprocess.run([node, '-e', script, str(_JS)], capture_output=True, text=True, encoding='utf-8', timeout=30)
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
    tiles = _js(f"S.overviewTiles({BASE}, rejected: 6500, favorites: 120, accepted: 0, days_out: 70}})")
    assert [t['label'] for t in tiles] == ['Species', 'Birds detected', 'Days out', 'Photos per burst']
    assert [t['value'] for t in tiles[:3]] == ['~40', '9,100', '70']
    no_days = _js(f"S.overviewTiles({BASE}, days_out: 0}})")
    assert [t['label'] for t in no_days] == ['Species', 'Birds detected', 'Photos per burst']


def test_lifetime_days_out_counts_each_day_once_across_folders():
    store = {'folders': {
        'a': {'years': {'2025': {'days': {'2025-06-01': 4, '2025-06-02': 9}}}},
        'b': {'years': {'2025': {'days': {'2025-06-02': 3}}, '2026': {'days': {'2026-01-05': 1}}}},
        'c': {'excluded': True, 'years': {'2025': {'days': {'2025-07-01': 2}}}},
    }}
    assert photo_stats.aggregate(store)['days_out'] == 3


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


def test_species_grid_names_wrap_at_hyphens_and_spaces():
    # Width is a fixed fraction of the font size, so the choice is stable
    # without a canvas. 285 is the name column on the species share card.
    out = _js(r"""(() => {
      const pxOf = (font) => Number(/(\d+(?:\.\d+)?)px/.exec(font)[1]);
      const ctx = () => ({
        font: '700 34px sans-serif',
        measureText(t) { return { width: String(t).length * pxOf(this.font) * 0.55 }; },
      });
      const wrap = (name, maxW) => {
        const c = ctx();
        return { lines: S.card.wrapName(c, name, maxW), px: pxOf(c.font) };
      };
      return {
        widow: wrap("Chuck-will's-widow", 285),
        warbler: wrap('Black-throated Green Warbler', 285),
        spaced: wrap('Eastern Whip-poor-will', 285),
        wide: wrap('abcdefghijklmnop', 285),
        overflow: wrap('Abcdefghij Klmnopqrst Uvwxyzabcd', 285),
      };
    })()""")
    assert out['widow']['lines'] == ['Chuck-', "will's-widow"]
    assert out['widow']['px'] == 34
    assert out['warbler']['lines'] == ['Black-throated', 'Green Warbler']
    assert out['spaced']['lines'] == ['Eastern', 'Whip-poor-will']
    assert out['wide']['px'] == 32
    assert out['wide']['lines'] == ['abcdefghijklmnop']
    assert out['overflow']['lines'][0] == 'Abcdefghij'
    assert ' ' in out['overflow']['lines'][1]
    assert out['overflow']['lines'][1].endswith('…')
    assert len(out['overflow']['lines']) == 2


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


def test_bridge_skips_stats_for_a_folder_being_upgraded(tmp_path, monkeypatch):
    import queue_manager
    import stats_bridge
    root, k = _folder(tmp_path / 'outing', ROWS, crops=False)
    upgrading = {os.path.join(os.path.realpath(root), '.kestrel')}
    monkeypatch.setattr(queue_manager._queue_manager, 'has_running_writer', lambda _root: False)
    started, skips = [], []
    monkeypatch.setattr(photo_stats, 'collect_folder_async', lambda *a, **kw: started.append(a) or True)
    monkeypatch.setattr(photo_stats, 'refresh_stale_async', lambda skip=None, done=None: skips.append(skip) or True)

    class Bridge(stats_bridge.StatsBridgeMixin):
        def _running_upgrade_job(self, kestrel_dir):
            return 'job' if kestrel_dir in upgrading else None

    br = Bridge()
    br._queue_stats_backfill(os.path.realpath(root), os.path.join(os.path.realpath(root), '.kestrel'))
    assert started == []
    br._stats_refresh_stale()
    assert skips[0](os.path.realpath(root)) is True
    upgrading.clear()
    assert skips[0](os.path.realpath(root)) is False
    br._queue_stats_backfill(os.path.realpath(root), os.path.join(os.path.realpath(root), '.kestrel'))
    assert len(started) == 1


def test_stats_sync_keys_counters_by_its_own_id_never_the_telemetry_id(monkeypatch):
    import stats_bridge
    import stats_sync
    saved = {'machine_id': 'telemetry-0000-1111-2222', 'kestrel_impact_total_files': 5}
    monkeypatch.setattr(stats_bridge, 'load_persisted_settings', lambda: dict(saved))
    monkeypatch.setattr(stats_bridge, 'save_persisted_settings', saved.update)
    monkeypatch.setattr(photo_stats, 'load_store', lambda: {'sync': {'enabled': True}, 'folders': {}})
    sent = []
    monkeypatch.setattr(stats_bridge.stats_sync, 'run_async',
                        lambda make_client, load, machine_id, version: sent.append(machine_id))

    stats_bridge.StatsBridgeMixin()._stats_sync_soon()
    stats_bridge.StatsBridgeMixin()._stats_sync_soon()

    assert sent[0] == sent[1] == saved['stats_device_id']
    assert sent[0] != saved['machine_id']
    assert stats_sync.counters_payload({}, saved, sent[0])['machine_id'] == sent[0]


# ── Several birds in one photo, per-year data and Kestrel Rewind ─────────────

def _crop(species, conf, subject='bird'):
    return {'species': species, 'species_confidence': conf, 'subject': subject}


def test_every_confident_bird_in_a_photo_counts_toward_its_species():
    crops = json.dumps([_crop('Song Sparrow', 0.9), _crop('Great Blue Heron', 0.8),
                        _crop('Mallard', 0.3), _crop('White-tailed Deer', 0.99, 'wildlife')])
    row = {**_row('x.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00'), 'crops_json': crops}
    second = {**row, 'filename': 'y.CR3'}
    s = photo_stats.summarize_rows([row, second], {})
    assert s['species_photos'] == {'Song Sparrow': 2, 'Great Blue Heron': 2}
    assert s['species_scenes'] == {'Song Sparrow': 1, 'Great Blue Heron': 1}
    assert s['bird_photos'] == 2 and s['birds_detected'] == 6
    assert s['months']['2025-05']['species'] == {'Song Sparrow': 2, 'Great Blue Heron': 2}


def test_a_stray_identification_in_a_burst_does_not_add_a_species():
    burst = [_row(f'b{i}.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00') for i in range(8)]
    burst[3] = _row('b3.CR3', 'Lincoln\'s Sparrow', 0.95, 1, '2025-05-01T07:00:00')
    burst[5] = {**burst[5], 'crops_json': json.dumps([_crop('Song Sparrow', 0.9), _crop('Mallard', 0.9)])}
    s = photo_stats.summarize_rows(burst, {})
    assert s['species_scenes'] == {'Song Sparrow': 1}
    assert s['species_photos'] == {'Song Sparrow': 8}  # the whole scene is one species
    lone = photo_stats.summarize_rows([{**_row('z.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00'),
                                         'crops_json': json.dumps([_crop('Song Sparrow', 0.9), _crop('Mallard', 0.9)])}], {})
    assert lone['species_scenes'] == {'Song Sparrow': 1}


def test_years_hold_every_species_days_and_culling():
    rows = ROWS + [_row('h.CR3', 'Mallard', 0.9, 6, '2026-01-02T08:00:00', culled='accept')]
    y = photo_stats.summarize_rows(rows, {})['years']
    assert list(y) == ['2025', '2026']
    assert y['2025']['photos'] == 7 and y['2025']['bird_photos'] == 5
    assert y['2025']['species_photos'] == {'Song Sparrow': 3, 'Great Blue Heron': 1}
    assert y['2025']['days'] == {'2025-05-01': 3, '2025-06-01': 1, '2025-06-02': 1}
    assert (y['2025']['favorites'], y['2025']['accepted'], y['2025']['rejected']) == (1, 1, 1)
    assert y['2026']['species_photos'] == {'Mallard': 1} and y['2026']['accepted'] == 1


def test_rewind_summary_for_one_year(tmp_path):
    import rewind
    rows = ROWS + [_row('h.CR3', 'Song Sparrow', 0.9, 6, '2025-05-02T08:00:00'),
                   _row('i.CR3', 'Mallard', 0.9, 7, '2024-12-31T08:00:00')]
    photo_stats.collect_folder(*_folder(tmp_path / 'a', rows, crops=False))
    store = photo_stats.load_store()
    assert rewind.years_available(store) == ['2025', '2024']
    r = rewind.summary(store, '2025')
    assert r['bird_photos'] == 6 and r['species_count'] == 2 and r['folders'] == 1
    assert r['top_by_photos'][0] == {'name': 'Song Sparrow', 'count': 4}
    assert r['top_by_scenes'][0] == {'name': 'Song Sparrow', 'count': 2}
    assert r['top_month'] == 5 and r['months'][4] == 4 and r['months'][5] == 2
    assert r['days_out'] == 4 and r['longest_streak'] == 2
    assert r['biggest_day'] == {'date': '2025-05-01', 'bird_photos': 3}


def test_rewind_folder_count_is_folders_with_images_that_year(tmp_path):
    import rewind
    photo_stats.collect_folder(*_folder(tmp_path / 'a', [_row('a.CR3', 'Song Sparrow', 0.9, 1, '2025-05-01T07:00:00')], crops=False))
    photo_stats.collect_folder(*_folder(tmp_path / 'b', [_row('b.CR3', 'Song Sparrow', 0.9, 1, '2024-05-01T07:00:00')], crops=False))
    photo_stats.collect_folder(*_folder(tmp_path / 'c', [_row('c.CR3', 'Song Sparrow', 0.9, 1, '2025-06-01T07:00:00')], crops=False))
    photo_stats.collect_folder(*_folder(
        tmp_path / 'd', [_row('d.CR3', 'White-tailed Deer', 0.9, 1, '2025-09-01T07:00:00', family='N/A')], crops=False))
    photo_stats.collect_folder(*_folder(tmp_path / 'e', [_row('e.CR3', 'Song Sparrow', 0.9, 1, '')], crops=False))
    store = photo_stats.load_store()
    excluded = next(fid for fid, e in store['folders'].items() if e.get('name') == 'c')
    photo_stats.set_folder_excluded(excluded, True)
    r = rewind.summary(photo_stats.load_store(), '2025')
    # a and d have a 2025 timestamp; c is excluded; b is 2024; e has no capture time.
    assert r['folders'] == 2
    assert r['top_by_scenes'][0] == {'name': 'Song Sparrow', 'count': 1}


def test_fallback_crop_does_not_block_a_later_sharp_one(tmp_path):
    name = "Chuck-will's-widow"
    soft = [_row('soft.CR3', 'Eastern Whip-poor-will', 0.99, 1, '2025-06-01T21:00:00', quality=0.2)]
    photo_stats.collect_folder(*_folder(tmp_path / 'soft', soft, _widow_scene([name])))
    assert photo_stats.load_store()['crops'][name]['fallback'] is True
    sharp = [_row('sharp.CR3', name, 0.96, 1, '2025-07-01T21:00:00', quality=0.8)]
    photo_stats.collect_folder(*_folder(tmp_path / 'sharp', sharp))
    kept = photo_stats.load_store()['crops'][name]
    assert kept.get('fallback') is not True
    assert kept['quality'] == 0.8


def test_stats_version_bump_refreshes_every_folder(tmp_path):
    assert photo_stats.STATS_VERSION == 4
    name = "Chuck-will's-widow"
    rows = [_row('a.CR3', 'Eastern Whip-poor-will', 0.97, 1, '2025-06-01T21:00:00', quality=0.6)]
    root, _k = _folder(tmp_path / 'outing', rows, _widow_scene([name]))
    photo_stats.collect_folder(root, _k)
    store = photo_stats.load_store()
    fid = next(iter(store['folders']))
    store['folders'][fid]['version'] = 3
    store['crops'].pop(name, None)
    photo_stats._save_store(store)
    assert photo_stats.needs_refresh(root, _k)
    assert _refresh() == 1
    store = photo_stats.load_store()
    assert store['folders'][fid]['version'] == 4
    assert photo_stats.crop_bytes(store, name).startswith(b'\xff\xd8')
    assert photo_stats.stale_folders(store) == []


def test_build_your_rewind_counts_every_analysed_folder_under_a_root(tmp_path):
    import threading
    import rewind
    lib = tmp_path / 'Photos'
    _folder(lib / '2025' / 'May', ROWS[:3], crops=False)
    _folder(lib / '2025' / 'June' / 'Lake', ROWS[3:5], crops=False)
    (lib / 'not analysed').mkdir()
    assert [os.path.basename(p) for p in rewind.find_analyzed_folders(str(lib))] == ['Lake', 'May']
    finished = threading.Event()
    assert rewind.build_from_folder(str(lib), done=finished.set)
    assert finished.wait(10)
    st = rewind.build_status()
    assert (st['found'], st['done'], st['counted']) == (2, 2, 2)
    assert rewind.summary(photo_stats.load_store(), '2025')['bird_photos'] == 5


_REWIND_JS = Path(__file__).resolve().parent.parent.parent / 'js' / 'rewind.js'


def _rjs(expr: str):
    import shutil
    import subprocess
    node = shutil.which('node')
    if node is None:
        pytest.skip('no node runtime')
    script = (
        "const fs = require('fs'); global.window = global; global.T = globalThis.T;"
        "global.setTimeout = () => 0;"
        "eval(fs.readFileSync(process.argv[1], 'utf8')); const R = window.KestrelRewind;"
        f"console.log(JSON.stringify({expr}));"
    )
    res = subprocess.run([node, '-e', script, str(_REWIND_JS)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_rewind_leaves_out_cards_with_nothing_to_say():
    full = ("{bird_photos: 10, species_count: 3, top_by_photos: [{name: 'A', count: 4}], top_month: 4,"
            " days_out: 2, accepted: 1, rejected: 0, favorites: 0}")
    assert _rjs(f"R.panels({full})") == ['intro', 'species', 'months', 'days', 'culling', 'summary']
    bare = "{bird_photos: 3, species_count: 0, top_by_photos: [], top_month: 0, days_out: 0, accepted: 0, rejected: 0, favorites: 0}"
    assert _rjs(f"R.panels({bare})") == ['intro', 'summary']
    assert _rjs("R.panels({bird_photos: 0})") == []
    scenes = ("{bird_photos: 10, species_count: 3, top_by_photos: [{name: 'A', count: 4}],"
              " top_by_scenes: [{name: 'B', count: 2}], top_month: 0, days_out: 0,"
              " accepted: 0, rejected: 0, favorites: 0}")
    assert _rjs(f"R.panels({scenes})") == ['intro', 'species', 'scenes', 'summary']


def test_rewind_notice_returns_until_dismissed_or_opened():
    assert _rjs("R.noticeDue('2026', '', '')") is True
    assert _rjs("R.noticeDue('2026', '2026', '')") is False
    assert _rjs("R.noticeDue('2026', '', '2026')") is False
    assert _rjs("R.noticeDue('', '', '')") is False
    assert _rjs("R.noticeDue('2026', '2025', '2025')") is True


def test_rewind_notice_years_are_sanitized():
    import settings_utils
    out = settings_utils._sanitize_settings_payload({
        'rewind_prompt_dismissed_year': ' 2026 ',
        'rewind_opened_year': '2025-extra',
    })
    assert out['rewind_prompt_dismissed_year'] == '2026'
    assert out['rewind_opened_year'] == '2025'


def test_rewind_prompt_only_in_december_and_early_january():
    assert _rjs("R.promptYear(new Date(2026, 11, 4))") == '2026'
    assert _rjs("R.promptYear(new Date(2027, 0, 10))") == '2026'
    assert _rjs("R.promptYear(new Date(2027, 0, 20))") == ''
    assert _rjs("R.promptYear(new Date(2026, 6, 1))") == ''
    assert _rjs("R.monthName(4)") == 'April'


def test_rewind_cards_save_only_pngs_into_the_picked_folder(tmp_path, monkeypatch):
    import base64 as b64
    import stats_bridge
    png = 'data:image/png;base64,' + b64.b64encode(b'\x89PNG\r\n\x1a\nxx').decode()

    class Bridge(stats_bridge.StatsBridgeMixin):
        def _pywebview_folder_dialog(self, allow_multiple):
            return [str(tmp_path)]

    br = Bridge()
    assert br.save_rewind_cards([png, png], '2026') == {'success': True, 'count': 2}
    assert sorted(os.listdir(tmp_path)) == ['kestrel-rewind-2026-1.png', 'kestrel-rewind-2026-2.png']
    assert br.save_rewind_cards(['data:text/html;base64,PGI+'], '2026')['success'] is False
    assert br.save_rewind_cards([png], '../x')['success'] is False
