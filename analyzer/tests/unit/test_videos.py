"""Videos on the timeline: listing, dating, favorites, streaming and the JS merge.

Videos are read-only; every test that writes a favorite also checks the video
file's bytes and modified time are unchanged.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import textwrap
from datetime import datetime, timezone

import pytest

import api_bridge
import media_server
import video_library

pytestmark = pytest.mark.unit

_ANALYZER_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_NODE = shutil.which("node")
_QT = 2082844800


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _mp4(created_unix: int, duration_s: int, version: int = 0, moov_last: bool = True) -> bytes:
    scale = 600
    if version == 1:
        mvhd = bytes([1, 0, 0, 0]) + struct.pack(">QQIQ", created_unix + _QT, created_unix + _QT, scale, duration_s * scale)
    else:
        mvhd = bytes([0, 0, 0, 0]) + struct.pack(">IIII", created_unix + _QT, created_unix + _QT, scale, duration_s * scale)
    moov = _box(b"moov", _box(b"mvhd", mvhd + b"\0" * 80))
    ftyp = _box(b"ftyp", b"isom\0\0\0\0isom")
    mdat = _box(b"mdat", b"\0" * 4096)
    return ftyp + (mdat + moov if moov_last else moov + mdat)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / ".kestrel").mkdir()
    (tmp_path / "IMG_0001.CR3").write_bytes(b"raw")
    created = int(datetime(2026, 4, 23, 12, 0, tzinfo=timezone.utc).timestamp())
    (tmp_path / "clip.MP4").write_bytes(_mp4(created, 8))
    (tmp_path / "._clip.MP4").write_bytes(b"appledouble")
    (tmp_path / "old.mts").write_bytes(b"\0" * 188)
    return tmp_path


class TestReadMvhd:
    @pytest.mark.parametrize("version", [0, 1])
    def test_reads_creation_time_and_duration(self, tmp_path, version):
        created = 1_776_946_800
        p = tmp_path / "a.mp4"
        p.write_bytes(_mp4(created, 8, version=version))
        assert video_library.read_mvhd(str(p)) == (float(created), 8.0)

    def test_moov_before_mdat(self, tmp_path):
        p = tmp_path / "a.mov"
        p.write_bytes(_mp4(1_776_946_800, 3, moov_last=False))
        assert video_library.read_mvhd(str(p))[1] == 3.0

    def test_not_an_mp4(self, tmp_path):
        p = tmp_path / "a.mts"
        p.write_bytes(b"\x47" * 400)
        assert video_library.read_mvhd(str(p)) == (None, None)


class TestPickCaptureTime:
    def test_mvhd_in_utc_when_it_matches_the_file_clock(self):
        ts = 1_776_946_800.0
        mtime = ts + 8
        assert video_library.pick_capture_time(ts, 8, mtime) == datetime.fromtimestamp(ts)

    def test_camera_wrote_local_time_into_mvhd(self, monkeypatch):
        # The camera's clock (local) went into mvhd as if it were UTC; the
        # file's modified time says when it really ended, so local wins.
        monkeypatch.setenv("TZ", "America/Chicago")
        if hasattr(__import__("time"), "tzset"):
            __import__("time").tzset()
        try:
            local_start = datetime(2026, 4, 23, 7, 0, 0)
            written = local_start.replace(tzinfo=timezone.utc).timestamp()
            mtime = local_start.timestamp() + 10
            assert video_library.pick_capture_time(written, 10, mtime) == local_start
        finally:
            monkeypatch.delenv("TZ")
            if hasattr(__import__("time"), "tzset"):
                __import__("time").tzset()

    def test_no_mvhd_uses_modified_time_minus_duration(self):
        assert video_library.pick_capture_time(None, None, 1_776_946_800.0) == datetime.fromtimestamp(1_776_946_800.0)


class TestListAndFavorite:
    def test_lists_only_visible_video_files(self, folder):
        vids = video_library.list_videos(str(folder), str(folder / ".kestrel"))
        assert [v["filename"] for v in vids] == ["clip.MP4", "old.mts"]
        clip = vids[0]
        assert clip["duration"] == 8.0 and clip["playable"] is True and clip["favorite"] is False
        assert clip["capture_time"] == datetime.fromtimestamp(
            datetime(2026, 4, 23, 12, 0, tzinfo=timezone.utc).timestamp()).strftime("%Y-%m-%dT%H:%M:%S")
        assert vids[1]["playable"] is False

    def test_favorite_is_stored_in_kestrel_folder_and_video_untouched(self, folder):
        video = folder / "clip.MP4"
        before = (video.read_bytes(), os.stat(video).st_mtime_ns)
        video_library.set_favorite(str(folder / ".kestrel"), "clip.MP4", True)
        store = json.loads((folder / ".kestrel" / "kestrel_videos.json").read_text())
        assert store == {"version": 1, "videos": {"clip.MP4": {"favorite": True}}}
        assert video_library.list_videos(str(folder), str(folder / ".kestrel"))[0]["favorite"] is True
        video_library.set_favorite(str(folder / ".kestrel"), "clip.MP4", False)
        store = json.loads((folder / ".kestrel" / "kestrel_videos.json").read_text())
        assert store["videos"] == {}
        assert (video.read_bytes(), os.stat(video).st_mtime_ns) == before
        assert sorted(p.name for p in folder.iterdir()) == ["._clip.MP4", ".kestrel", "IMG_0001.CR3", "clip.MP4", "old.mts"]


class TestBridge:
    @pytest.fixture
    def api(self):
        return api_bridge.Api()

    def test_list(self, api, folder):
        res = api.list_folder_videos(str(folder))
        assert res["success"] and len(res["videos"]) == 2

    @pytest.mark.parametrize("name", ["../clip.MP4", "IMG_0001.CR3", "sub/clip.MP4", "._clip.MP4", "missing.mp4"])
    def test_rejects_names_that_are_not_a_video_in_the_folder(self, api, folder, name):
        assert api.video_stream_url(str(folder), name)["success"] is False
        assert api.set_video_favorite(str(folder), name, True)["success"] is False
        assert not (folder / ".kestrel" / "kestrel_videos.json").exists()

    def test_stream_url_serves_only_that_file(self, api, folder):
        res = api.video_stream_url(str(folder), "clip.MP4")
        assert res["success"] and res["url"].startswith("/media/") and res["mime"] == "video/mp4"
        assert media_server.lookup(res["url"][len("/media/"):])[0] == os.path.realpath(folder / "clip.MP4")
        assert api.video_stream_url(str(folder), "clip.MP4")["url"] == res["url"]


class _FakeHandler:
    def __init__(self, headers):
        self.headers = headers
        self.wfile = io.BytesIO()
        self.status = None
        self.sent = {}

    def send_response(self, code):
        self.status = code

    def send_error(self, code):
        self.status = code

    def send_header(self, k, v):
        self.sent[k] = v

    def end_headers(self):
        pass


class TestMediaServer:
    @pytest.mark.parametrize("header,expected", [
        ("", None),
        ("bytes=0-", (0, 99)),
        ("bytes=10-19", (10, 19)),
        ("bytes=-10", (90, 99)),
        ("bytes=90-500", (90, 99)),
        ("bytes=100-", "invalid"),
        ("bytes=5-1", "invalid"),
        ("items=0-1", "invalid"),
    ])
    def test_parse_range(self, header, expected):
        assert media_server.parse_range(header, 100) == expected

    def test_serves_a_range_of_a_registered_file(self, tmp_path):
        p = tmp_path / "v.mp4"
        p.write_bytes(bytes(range(100)))
        url = media_server.register(str(p), "video/mp4")
        h = _FakeHandler({"Range": "bytes=10-19"})
        media_server.serve(h, url)
        assert h.status == 206 and h.sent["Content-Range"] == "bytes 10-19/100"
        assert h.wfile.getvalue() == bytes(range(10, 20))

    def test_unknown_or_path_like_tokens_are_404(self):
        for path in ("/media/nope", "/media/../../etc/passwd", "/media/" + "a" * 32):
            h = _FakeHandler({})
            media_server.serve(h, path)
            assert h.status == 404


_MERGE = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    global.document = { getElementById: () => null };
    global.getSetting = (k, d) => d;
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const s = (t) => ({ id: 's' + t, captureTimeMs: t });
    const v = (t) => ({ isVideo: true, id: 'v' + t, captureTimeMs: t });
    const out = window.KestrelVideos.mergeByTime([s(1), s(5), s(9)], [v(10), v(0), v(6), v(NaN)]).map(x => x.id);
    console.log(JSON.stringify({ out, dur: [61, 3725, 0].map(window.KestrelVideos.formatDuration) }));
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_js_merges_videos_into_a_capture_time_grid():
    res = subprocess.run([_NODE, "-e", _MERGE, os.path.join(_ANALYZER_DIR, "js", "videos.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["out"] == ["v0", "s1", "s5", "v6", "s9", "v10", "vNaN"]
    assert data["dur"] == ["1:01", "1:02:05", ""]


_THUMB = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    const made = [];
    const node = (tag) => {
      const n = { tagName: tag, children: [], classList: { add() {}, toggle() {} }, dataset: {}, isConnected: true,
        setAttribute() {}, addEventListener() {}, appendChild(c) { this.children.push(c); return c; },
        append(...c) { this.children.push(...c); } };
      made.push(n);
      return n;
    };
    global.document = { getElementById: () => null, createElement: node, createTextNode: (t) => ({ t }) };
    global.getSetting = (k, d) => d;
    global.hasPywebviewApi = true;
    global.pywebview = { api: { video_stream_url: async () => ({ success: true, url: '/media/tok' }) } };
    global.KestrelIcon = { el: (n) => ({ icon: n }) };
    global.KestrelFavorites = { COL: 'favorite', syncButton() {} };
    const watched = [];
    global.IntersectionObserver = class { constructor(cb) { this.cb = cb; } observe(t) { watched.push([this, t]); } unobserve() {} };
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const item = { key: 'r\\nclip.MP4', root: 'r', video: { filename: 'clip.MP4', playable: true, duration: 8 } };
    window.KestrelVideos.buildCard(item);
    (async () => {
      for (const [obs, t] of watched) obs.cb([{ isIntersecting: true, target: t }]);
      await new Promise(r => setTimeout(r, 10));
      const vids = made.filter(n => n.tagName === 'video');
      console.log(JSON.stringify({ tags: [...new Set(made.map(n => n.tagName))], src: vids.map(v => v.src), muted: vids.map(v => v.muted) }));
    })();
    """
)


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_card_thumbnail_is_the_paused_video_not_a_canvas_copy():
    # A canvas copy of a GPU-decoded frame is black in WebView2, so the card
    # shows the video element itself, paused near the start.
    res = subprocess.run([_NODE, "-e", _THUMB, os.path.join(_ANALYZER_DIR, "js", "videos.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert "canvas" not in data["tags"] and "img" not in data["tags"]
    assert data["src"] == ["/media/tok#t=0.5"] and data["muted"] == [True]


_RECHECK = textwrap.dedent(
    """
    const fs = require('fs');
    global.window = global;
    const node = (tag) => ({ tagName: tag, children: [], on: {}, classList: { add() {}, toggle() {} }, dataset: {},
      isConnected: true, setAttribute() {}, addEventListener(t, f) { this.on[t] = f; },
      appendChild(c) { this.children.push(c); return c; }, append(...c) { this.children.push(...c); } });
    const made = [];
    global.document = { getElementById: () => null, createElement: (t) => { const n = node(t); made.push(n); return n; },
      createTextNode: (t) => ({ t }) };
    global.getSetting = (k, d) => d;
    global.hasPywebviewApi = true;
    global.parseCaptureTimeMs = () => NaN;
    const clip = { filename: 'clip.MP4', playable: true, duration: 8, capture_time: '' };
    const listings = JSON.parse(process.argv[2]);
    let lists = 0, renders = 0, now = 1e12;
    Date.now = () => now;
    global.renderScenes = () => { renders++; };
    global.pywebview = { api: {
      list_folder_videos: async () => listings[Math.min(lists++, listings.length - 1)],
      video_stream_url: async () => ({ success: true, url: '/media/tok' }),
    } };
    global.KestrelIcon = { el: (n) => ({ icon: n }) };
    global.KestrelFavorites = { COL: 'favorite', syncButton() {} };
    global.IntersectionObserver = undefined;
    eval(fs.readFileSync(process.argv[1], 'utf8'));
    const tick = () => new Promise(r => setTimeout(r, 10));
    const fd = { folderPath: 'r', scenes: [] };
    const shown = () => window.KestrelVideos.withVideos(fd, { groupByTime: true }).map(x => x.id);
    (async () => {
      shown();
      await tick();
      const before = shown();
      window.KestrelVideos.buildCard({ key: 'r\\nclip.MP4', root: 'r', video: clip });
      await tick();
      const poster = made.find(n => n.tagName === 'video');
      now += 11000;  // past the recheck interval, well inside the 5-minute rescan
      poster.on.error();
      await tick();
      console.log(JSON.stringify({ before, after: shown(), lists, renders }));
    })();
    """
)


def _run_recheck(listings):
    res = subprocess.run([_NODE, "-e", _RECHECK, os.path.join(_ANALYZER_DIR, "js", "videos.js"), json.dumps(listings)],
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


_CLIP = {"filename": "clip.MP4", "playable": True, "duration": 8, "capture_time": ""}


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_a_video_deleted_outside_kestrel_leaves_the_timeline_when_it_fails_to_load():
    # Videos have no database rows, so the repair check never sees them; a
    # failed load lists the folder again instead of waiting five minutes.
    data = _run_recheck([{"success": True, "videos": [_CLIP]}, {"success": True, "videos": []}])
    assert data["before"] == ["video:clip.MP4"]
    assert data["after"] == [] and data["lists"] == 2 and data["renders"] == 2


@pytest.mark.skipif(_NODE is None, reason="no node runtime available")
def test_a_video_that_is_still_there_stays_after_a_failed_load():
    data = _run_recheck([{"success": True, "videos": [_CLIP]}])
    assert data["after"] == ["video:clip.MP4"] and data["lists"] == 2 and data["renders"] == 1
