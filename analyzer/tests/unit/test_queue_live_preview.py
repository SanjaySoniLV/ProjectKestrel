"""Live Analysis preview: cheap backend writes + change counters, and the UI contracts.

The pipeline hands the queue a full 1200 px overlay and ~1000 px crops for every
image. Writing those as-is cost encode time on the analysis thread and made the
UI refetch (and base64-decode) the same bytes on every poll. The queue now
writes small JPEGs atomically and bumps per-item ``live_*_ver`` counters so the
frontend reloads an image only when it actually changed.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import live_preview
import queue_manager

pytestmark = pytest.mark.unit

_ANALYZER = Path(__file__).resolve().parents[2]


def _rgb(h, w):
    rng = np.random.default_rng(0)
    return rng.integers(0, 255, (h, w, 3), dtype=np.uint8)


def _jpeg_size(path):
    import cv2
    img = cv2.imread(str(path))
    assert img is not None, f"{path} is not a readable JPEG"
    return img.shape[1], img.shape[0]


# ── _write_live_jpeg ─────────────────────────────────────────────────────────

def test_write_live_jpeg_downscales_to_max_dim_and_leaves_no_temp(tmp_path):
    out = tmp_path / '.kestrel' / 'export' / '__live_overlay.jpg'
    assert queue_manager._write_live_jpeg(str(out), _rgb(800, 1200), 720, 80) is True
    assert _jpeg_size(out) == (720, 480)
    assert not (out.parent / (out.name + '.tmp')).exists()


def test_write_live_jpeg_keeps_small_images_at_their_size(tmp_path):
    out = tmp_path / 'c.jpg'
    assert queue_manager._write_live_jpeg(str(out), _rgb(100, 120), 224, 85) is True
    assert _jpeg_size(out) == (120, 100)


def test_write_live_jpeg_replaces_existing_frame(tmp_path):
    out = tmp_path / 'c.jpg'
    queue_manager._write_live_jpeg(str(out), _rgb(300, 300), 224, 85)
    queue_manager._write_live_jpeg(str(out), _rgb(50, 60), 224, 85)
    assert _jpeg_size(out) == (60, 50)


def test_write_live_jpeg_is_best_effort_and_never_raises(tmp_path):
    blocker = tmp_path / 'file'
    blocker.write_text('x')
    # Parent "directory" is a regular file -> cannot be created; must return False.
    assert queue_manager._write_live_jpeg(str(blocker / 'x.jpg'), _rgb(10, 10), 224, 85) is False
    assert queue_manager._write_live_jpeg(str(tmp_path / 'y.jpg'), None, 224, 85) is False


# ── version counters through the real callbacks ──────────────────────────────

class _LivePipeline:
    detector_name = None
    use_gpu = False

    def process_folder(self, path, pause_event=None, cancel_event=None,
                       callbacks=None, **kwargs):
        cb = callbacks or {}
        cb['on_thumbnail']({'filename': 'a.CR3', 'export_path': '.kestrel\\export\\a_export.jpg'})
        cb['on_detection']({'filename': 'a.CR3', 'overlay': _rgb(800, 1200), 'bird_count': 2})
        cb['on_crops']({'filename': 'a.CR3', 'crops': [_rgb(1024, 1024), _rgb(1024, 1024)],
                        'confidences': [0.9, 0.8]})
        self.seen = None  # filled by the test through the manager below


def _run(tmp_path):
    mgr = queue_manager.QueueManager()
    mgr._pipeline = _LivePipeline()
    mgr.enqueue([str(tmp_path)], use_gpu=False)
    assert mgr.join_worker(timeout=30) is True
    return mgr._items[0]


def test_live_callbacks_write_small_files_and_bump_versions(tmp_path):
    item = _run(tmp_path)
    d = item.to_dict()
    assert d['live_frame_ver'] == 1
    assert d['live_overlay_ver'] == 1
    assert d['live_crops_ver'] == 1
    assert d['current_export_path'] == '.kestrel/export/a_export.jpg'
    assert d['current_overlay_rel'] == '.kestrel/export/__live_overlay.jpg'
    assert d['current_crops_rel'] == ['.kestrel/export/__live_crop_0.jpg',
                                      '.kestrel/export/__live_crop_1.jpg']
    export = tmp_path / '.kestrel' / 'export'
    assert _jpeg_size(export / '__live_overlay.jpg') == (live_preview.OVERLAY_MAX_DIM, 480)
    assert _jpeg_size(export / '__live_crop_0.jpg') == (live_preview.CROP_MAX_DIM,) * 2
    assert list(export.glob('*.tmp')) == []


# ── each photo stays long enough to be seen ──────────────────────────────────

class _Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def live(tmp_path):
    """A LivePreview on a fake clock, plus a helper that feeds it one whole photo."""
    import threading
    item, clock, written = queue_manager._QueueItem(str(tmp_path), 'x'), _Clock(), []

    def write(path, *_):
        written.append(Path(path).name)
        return True

    view = live_preview.LivePreview(item, threading.Lock(), write, clock)

    def photo(name, seconds):
        view.on_thumbnail(name, f'.kestrel/export/{name}.jpg')
        clock.now += seconds
        view.on_detection(object())
        view.on_crops([object()], [0.9])
        view.on_quality([{'quality': 0.5}])
        view.on_species([{'species': name}])

    return item, view, clock, written, photo


def _on_screen(item):
    return (item.current_filename, bool(item.current_overlay_rel), len(item.current_crops_rel),
            [r['species'] for r in item.current_species_results])


def test_fast_photos_are_shown_whole_and_held(live):
    item, view, clock, _, photo = live
    seen = []
    for i in range(20):
        photo(f'p{i:02d}', 0.4)
        view.refresh()
        state = _on_screen(item)
        # Never a photo without its own results, once the first one is done.
        assert state == (state[0], True, 1, [state[0]])
        if not seen or seen[-1][0] != state[0]:
            seen.append((state[0], clock.now))
    assert len(seen) >= 5
    gaps = [b[1] - a[1] for a, b in zip(seen, seen[1:])]
    assert min(gaps) >= live_preview.HOLD_SECONDS - 1e-6
    assert max(gaps) <= live_preview.HOLD_SECONDS + 0.81


def test_slow_photos_are_all_shown_step_by_step(live):
    item, view, clock, _, _ = live
    for name in ('a', 'b', 'c'):
        view.on_thumbnail(name, f'{name}.jpg')
        clock.now += live_preview.HOLD_SECONDS + live_preview.UNFINISHED_SECONDS
        view.refresh()
        assert _on_screen(item) == (name, False, 0, [])  # thumbnail first, results when they come
        clock.now += 5
        view.on_detection(object())
        assert item.current_overlay_rel
        view.on_crops([object()], [0.9])
        view.on_quality([{'quality': 0.5}])
        view.on_species([{'species': name}])
        assert _on_screen(item) == (name, True, 1, [name])


def test_preview_files_on_screen_are_not_rewritten_by_the_next_photo(live):
    item, _, _, written, photo = live
    photo('a', 0.1)
    shown = {Path(p).name for p in [item.current_overlay_rel, *item.current_crops_rel]}
    written.clear()
    photo('b', 0.1)
    assert item.current_filename == 'a' and written and not shown & set(written)


def test_photo_without_results_does_not_block_the_next(live):
    item, view, clock, _, photo = live
    view.on_thumbnail('broken', 'broken.jpg')  # it fails: no further callbacks
    clock.now += 0.1
    photo('b', 0.1)
    clock.now += live_preview.HOLD_SECONDS
    view.refresh()
    assert _on_screen(item) == ('b', True, 1, ['b'])


def test_the_waiting_photo_is_shown_when_the_run_ends(live):
    item, view, _, _, photo = live
    photo('a', 0.1)
    photo('b', 0.1)
    view.refresh(final=True)
    assert item.current_filename == 'b'


def test_new_item_starts_with_zero_versions():
    d = queue_manager._QueueItem('/x', 'x').to_dict()
    assert (d['live_frame_ver'], d['live_overlay_ver'], d['live_crops_ver']) == (0, 0, 0)


def test_empty_detection_overlay_does_not_bump_version(tmp_path):
    """A failed/absent overlay write leaves the version alone so the UI keeps the last frame."""
    class _P(_LivePipeline):
        def process_folder(self, path, pause_event=None, cancel_event=None, callbacks=None, **kw):
            callbacks['on_detection']({'filename': 'a.CR3', 'overlay': None, 'bird_count': 0})

    mgr = queue_manager.QueueManager()
    mgr._pipeline = _P()
    mgr.enqueue([str(tmp_path)], use_gpu=False)
    assert mgr.join_worker(timeout=30) is True
    d = mgr._items[0].to_dict()
    assert d['live_overlay_ver'] == 0 and d['current_overlay_rel'] == ''


# ── the view itself, run in Node ─────────────────────────────────────────────

@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_a_new_photo_never_keeps_the_last_photos_crop_next_to_its_labels(queue_js):
    def func(name):
        start = queue_js.index(f'function {name}(')
        return queue_js[start:queue_js.index('\n    }\n', start) + 6]

    script = """
let hasPywebviewApi = true, _liveAnalysisDlgOpen = true;
let _liveLastItemPath = '', _liveLastThumbKey = '', _liveLastOverlayKey = '', _liveLastCropsVer = -1;
const T = (s) => s, _loadImg = () => {}, _updateLiveCropCards = () => {};
const img = (src) => ({ src, getAttribute() { return this.src; }, removeAttribute() { this.src = ''; } });
const crop = img('blob:old'), thumb = img('');
const document = {
  getElementById: (id) => id === 'liveAnalysisDlg' ? { open: true } : id === 'liveDlgThumb' ? thumb : null,
  querySelectorAll: (sel) => sel.includes('.live-dlg-crop-img') ? [crop] : [],
};
""" + func('_releaseOwnedImg') + func('updateLiveAnalysisDlg') + """
const item = { path: '/p', name: 'p', status: 'running', current_export_path: 'a.jpg', live_frame_ver: 1 };
const out = [];
updateLiveAnalysisDlg(item); crop.src = 'blob:a'; out.push(crop.src);
updateLiveAnalysisDlg(item); out.push(crop.src);  // same photo, next poll
updateLiveAnalysisDlg({ ...item, current_export_path: 'b.jpg', live_frame_ver: 2 }); out.push(crop.src);
console.log(JSON.stringify(out));
"""
    run = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == ['blob:a', 'blob:a', '']


# ── frontend contracts (static) ──────────────────────────────────────────────

@pytest.fixture(scope="module")
def queue_js() -> str:
    return (_ANALYZER / 'js' / 'queue.js').read_text(encoding='utf-8')


@pytest.fixture(scope="module")
def html() -> str:
    return (_ANALYZER / 'visualizer.html').read_text(encoding='utf-8')


def test_live_images_reload_only_when_their_version_changes(queue_js):
    assert 'live_overlay_ver' in queue_js and 'live_crops_ver' in queue_js and 'live_frame_ver' in queue_js
    # The old "always reload live files" behaviour must be gone.
    assert 'Date.now()' not in queue_js[queue_js.find('function updateLiveAnalysisDlg'):
                                        queue_js.find('function _formatStars')]


def test_poll_is_adaptive_and_ticks_do_not_overlap(queue_js):
    assert re.search(r'_liveAnalysisDlgOpen \? 250 : 500', queue_js)
    assert '_queuePollBusy' in queue_js


def test_live_blob_urls_are_owned_and_revoked(queue_js):
    assert 'URL.revokeObjectURL' in queue_js
    assert '_releaseOwnedImg' in queue_js


def test_motion_respects_reduced_motion_in_js_and_css(queue_js):
    assert 'prefers-reduced-motion' in queue_js
    for name in ('analyze.css', 'live-analysis.css'):
        css = (_ANALYZER / 'css' / 'dialogs' / name).read_text(encoding='utf-8')
        assert '@media (prefers-reduced-motion: reduce)' in css, name


def test_queue_controls_keep_ids_and_use_a_single_pause_toggle(html):
    for ident in ('queuePauseBtn', 'queueCancelBtn', 'queueLiveBtn'):
        assert f'id="{ident}"' in html
    # Pause/Resume is one button, toggled in JS; there is no separate resume button.
    assert 'queueResumeBtn' not in html
    pause = html[html.find('id="queuePauseBtn"'):][:260]
    assert 'qctl-ico' in pause and 'qctl-lbl' in pause and 'title="Pause analysis"' in pause
    cancel = html[html.find('id="queueCancelBtn"'):][:260]
    assert 'qctl--danger' in cancel and 'title=' in cancel


def test_cancel_still_asks_for_confirmation():
    wiring = (_ANALYZER / 'js' / 'event-wiring.js').read_text(encoding='utf-8')
    start = wiring.find("getElementById('queueCancelBtn')")
    assert start != -1
    assert 'confirm(' in wiring[start:start + 400]


# ── Live dialog loading state / borderless chrome (static) ───────────────────

@pytest.fixture(scope="module")
def live_css() -> str:
    return (_ANALYZER / 'css' / 'dialogs' / 'live-analysis.css').read_text(encoding='utf-8')


def test_live_panes_have_a_fixed_aspect_so_nothing_shifts(live_css):
    stage = live_css[live_css.find('.live-dlg-stage {'):][:300]
    assert 'aspect-ratio: 3 / 2' in stage
    # The sweeping shimmer band and the dimming of shown frames are gone.
    assert 'live-sheen' not in live_css
    assert '.is-waiting .live-dlg-img' not in live_css


def test_live_dialog_has_calm_placeholders(html, queue_js):
    assert html.count('live-dlg-wait-txt') == 2
    assert 'id="liveDlgCropsEmpty"' in html
    assert 'Waiting for first frame' in html
    assert "'has-frame'" in queue_js and 'liveDlgCropsEmpty' in queue_js


def test_live_dialog_close_is_a_borderless_icon_button(html, live_css):
    btn = html[html.find('id="liveDlgClose"'):][:160]
    assert 'live-dlg-close' in btn and 'aria-label="Close"' in btn
    assert 'border: 0' in live_css[live_css.find('.live-dlg-close {'):][:200]


def test_queue_panel_is_borderless_and_eta_lives_in_the_header(html):
    header = html[html.find('id="queuePanelHeader"'):][:700]
    assert 'id="queueOverallEta"' in header
    analyze = (_ANALYZER / 'css' / 'dialogs' / 'analyze.css').read_text(encoding='utf-8')
    section = analyze[analyze.find('Analysis queue panel: borderless'):]
    assert '#queuePanel .queue-item {' in section and 'border: 0;' in section
    assert 'border: 1px solid' not in section
