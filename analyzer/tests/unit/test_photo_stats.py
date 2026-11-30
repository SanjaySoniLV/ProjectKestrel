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
          'scene_count', 'capture_time', 'culled', 'favorite']


def _row(fn, species, conf, scene, taken, family='Sparrows', crop=None, quality=0.5, culled='', fav=''):
    return {'filename': fn, 'species': species, 'species_confidence': conf, 'family': family,
            'quality': quality, 'crop_path': crop if crop is not None else f'.kestrel\\crop\\{fn}_crop_0.jpg',
            'scene_count': scene, 'capture_time': taken, 'culled': culled, 'favorite': fav}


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


def test_summary_counts_bird_photos_scenes_and_confident_species():
    s = photo_stats.summarize_rows(ROWS, {})
    assert s['photos'] == 7
    assert s['bird_photos'] == 5            # f has no bird, g is not a bird
    assert s['scenes'] == 3
    assert s['species_scenes'] == {'Song Sparrow': 1, 'Great Blue Heron': 1}
    assert (s['favorites'], s['accepted'], s['rejected']) == (1, 1, 1)
    assert (s['first_taken'], s['last_taken']) == ('2025-05-01T07:00:00', '2025-06-02T09:00:00')
    # The crop kept for a species is its best-quality photo in the newest scene.
    assert s['_crops']['Song Sparrow']['crop'].endswith('b.CR3_crop_0.jpg')


def test_finalized_scene_tags_override_the_classifier():
    sd = {'scenes': {'3': {'user_tags': {'finalized': True, 'species': ['Lincoln\'s Sparrow']}}}}
    s = photo_stats.summarize_rows(ROWS, sd)
    assert s['species_scenes']["Lincoln's Sparrow"] == 1


def test_collect_then_backfill_flag_and_totals(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS)
    assert photo_stats.needs_refresh(root, k)
    photo_stats.collect_folder(root, k)
    assert not photo_stats.needs_refresh(root, k)

    # Any change to the database (a favorite, a cull) marks the entry stale.
    with open(os.path.join(k, 'kestrel_database.csv'), 'a', encoding='utf-8') as f:
        f.write('h.CR3,Song Sparrow,0.9,Sparrows,0.5,N/A,9,2025-07-01T00:00:00,,\n')
    os.utime(os.path.join(k, 'kestrel_database.csv'), (1, 1))
    assert photo_stats.needs_refresh(root, k)

    store = photo_stats.load_store()
    total = photo_stats.aggregate(store)
    assert total['bird_photos'] == 5 and total['species_count'] == 2
    assert total['avg_burst'] == round(5 / 3, 1)
    assert total['top_species'][0]['scenes'] == 1
    assert photo_stats.crop_bytes(store, 'Song Sparrow').startswith(b'\xff\xd8')
    # Paths are never stored, only their hash.
    assert str(tmp_path) not in json.dumps(store)


def test_an_older_stats_version_is_backfilled(tmp_path):
    root, k = _folder(tmp_path / 'outing', ROWS, crops=False)
    photo_stats.collect_folder(root, k)
    store = photo_stats.load_store()
    for e in store['folders'].values():
        e['version'] = 0
    photo_stats.write_json_atomic(photo_stats._store_path(), store)
    assert photo_stats.needs_refresh(root, k)


def test_the_same_photos_in_two_places_count_once(tmp_path):
    a = _folder(tmp_path / 'a', ROWS, crops=False)
    b = _folder(tmp_path / 'backup', ROWS, crops=False)
    photo_stats.collect_folder(*a)
    photo_stats.collect_folder(*b)
    total = photo_stats.aggregate(photo_stats.load_store())
    assert total['folders'] == 1 and total['bird_photos'] == 5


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


BASE = "{bird_photos: 1000, scenes: 200, species_count: 40, avg_burst: 5, first_taken: '2019-04-01T00:00:00'"


def test_feature_stat_prefers_favorites_then_culling_then_ratings():
    out = _js(f"""[
        S.featureStat({BASE}, favorites: 30, accepted: 100, rejected: 500, rated: 10}}),
        S.featureStat({BASE}, favorites: 0, accepted: 100, rejected: 500, rated: 10}}),
        S.featureStat({BASE}, favorites: 0, accepted: 1, rejected: 2, rated: 10}}),
        S.featureStat({BASE}, favorites: 0, accepted: 0, rejected: 0, rated: 0}}),
    ]""")
    assert out[0] == {'label': 'Favorited', 'value': '3%'}
    assert out[1] == {'label': 'Kept after culling', 'value': '1 in 6'}
    assert out[2] == {'label': 'Rated', 'value': '1%'}  # too few culls to count as using it
    assert out[3] is None


def test_card_falls_back_to_the_first_year_without_a_feature_stat():
    out = _js(f"S.cardLines({BASE}, favorites: 0, accepted: 0, rejected: 0, rated: 0}})")
    assert [t['label'] for t in out] == ['Species', 'Scenes', 'Photos per burst', 'Photographing since']
    assert out[2]['value'] == '5' and out[3]['value'] == '2019'
