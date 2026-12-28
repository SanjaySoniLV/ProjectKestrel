"""Which photos FolderWatch hands to the analysis, and when, while files are being copied in."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer import folder_watch  # noqa: E402
from kestrel_analyzer.folder_watch import QUIET_SECONDS, FolderWatch, file_state  # noqa: E402

pytestmark = pytest.mark.unit

FULL = b"\xff" * 9000


class Copying:
    """A folder with files arriving on a simulated clock. A file is open for writing until it is full."""

    def __init__(self, folder, monkeypatch, age=0.0):
        self.folder, self.now, self.events, self.open, self.states = folder, 0.0, [], set(), []
        monkeypatch.setattr(folder_watch, "_open_for_writing", lambda p: os.path.basename(p) in self.open)
        wall = time.time()
        monkeypatch.setattr(folder_watch.time, "time", lambda: wall + age + self.now)

    def write(self, name, data=FULL):
        (self.folder / name).write_bytes(data)

    def copy(self, start, name, seconds=1.0, data=FULL):
        """``name`` turns up half written at ``start`` and is complete ``seconds`` later."""
        def begin():
            self.open.add(name)
            self.write(name, data[:len(data) // 2])

        def end():
            self.write(name, data)
            self.open.discard(name)
        self.at(start, begin)
        self.at(start + seconds, end)

    def at(self, when, action):
        self.events.append((when, len(self.events), action))
        self.events.sort()

    def advance(self, seconds):
        self.now += seconds
        while self.events and self.events[0][0] <= self.now:
            self.events.pop(0)[2]()

    def watch(self, already_done=(), **kw):
        watch = FolderWatch(str(self.folder), on_state=self.states.append, clock=lambda: self.now,
                            wait=self.advance, **kw)
        self.advance(0)
        watch.begin(already_done)
        return watch

    def run(self, watch, analysis_seconds=0.5):
        """[(time, name)] of everything handed out."""
        out = []
        for name in watch.names():
            out.append((self.now, name))
            self.advance(analysis_seconds)
        return out


@pytest.fixture
def card(tmp_path, monkeypatch):
    return Copying(tmp_path, monkeypatch)


def _names(handed):
    return [n for _, n in handed]


def test_a_folder_that_is_not_being_copied_does_not_wait(tmp_path, monkeypatch):
    old = Copying(tmp_path, monkeypatch, age=3600)
    for n in ("b.CR3", "a.CR3", "c.JPG"):
        old.write(n)
    watch = old.watch()
    assert not watch.copying()
    handed = old.run(watch, analysis_seconds=0)
    assert _names(handed) == ["a.CR3", "b.CR3", "c.JPG"]
    assert old.now <= 2 * folder_watch.SCAN_SECONDS
    assert not any(s.copying for s in old.states)


def test_photos_are_handed_out_as_they_arrive_and_the_run_ends_by_itself(card):
    for i in range(5):
        card.copy(10 * i, f"{i}.CR3", seconds=8)
    handed = card.run(card.watch())
    assert _names(handed) == [f"{i}.CR3" for i in range(5)]
    for i, (when, _) in enumerate(handed):
        assert 10 * i + 8 <= when <= 10 * i + 8 + 6
    assert 48 + QUIET_SECONDS <= card.now <= 48 + QUIET_SECONDS + 5
    assert not card.states[-1].copying and card.states[-1].total == 5


def test_a_half_copied_photo_is_never_handed_out(card):
    card.copy(0, "a.CR3", seconds=100)
    card.copy(0, "b.CR3", seconds=1)
    handed = dict((n, t) for t, n in card.run(card.watch()))
    assert handed["b.CR3"] < 10
    assert handed["a.CR3"] >= 100


@pytest.mark.skipif(sys.platform == "win32", reason="Windows asks who has the file open instead")
def test_a_growing_file_counts_as_unfinished_where_open_files_cannot_be_seen(card):
    for t in range(0, 20):
        card.at(t, lambda t=t: card.write("a.CR3", b"x" * (100 + t)))
    ((when, _),) = card.run(card.watch())
    assert when >= 19 + folder_watch.SETTLE_SECONDS


def test_a_photo_with_an_empty_end_waits_until_it_is_filled(card):
    card.write("a.CR3", FULL[:4000] + b"\0" * 5000)
    card.at(20, lambda: card.write("a.CR3"))
    ((when, _),) = card.run(card.watch())
    assert 20 <= when < 30


def test_a_photo_that_never_gets_its_end_is_still_handed_out(card):
    """A card pulled mid-copy: the photo gets its Error row instead of vanishing from the results."""
    card.write("a.CR3", FULL[:4000] + b"\0" * 5000)
    ((when, name),) = card.run(card.watch())
    assert name == "a.CR3" and when >= QUIET_SECONDS


def test_a_photo_that_grows_after_it_was_handed_out_is_handed_out_again(card):
    card.write("a.CR3", FULL[:5000])
    card.at(12, lambda: card.write("a.CR3"))
    assert _names(card.run(card.watch())) == ["a.CR3", "a.CR3"]


def test_a_photo_edited_later_is_not_analyzed_again(tmp_path, monkeypatch):
    old = Copying(tmp_path, monkeypatch, age=3600)
    old.write("a.JPG")
    old.copy(1, "b.JPG")
    old.at(8, lambda: old.write("a.JPG", FULL + FULL))
    assert _names(old.run(old.watch(), analysis_seconds=3)) == ["a.JPG", "b.JPG"]


@pytest.mark.parametrize("first,second", [("JPG", "CR3"), ("CR3", "JPG")])
def test_only_the_raw_of_a_pair_is_analyzed_whichever_arrives_first(card, first, second):
    for i in range(4):
        card.copy(10 * i, f"{i}.{first}", seconds=2)
        card.copy(10 * i + 3, f"{i}.{second}", seconds=6)
    assert _names(card.run(card.watch())) == [f"{i}.CR3" for i in range(4)]


def test_a_lone_jpeg_goes_ahead_once_a_later_photo_has_arrived(card):
    card.copy(0, "a.JPG")
    card.copy(5, "b.JPG", seconds=10)
    handed = dict((n, t) for t, n in card.run(card.watch()))
    assert handed["a.JPG"] < 10


def test_jpegs_that_turn_up_together_do_not_wait_for_each_other(card):
    card.write("z.CR3")
    for n in ("a.JPG", "b.JPG", "c.JPG"):
        card.at(5, lambda n=n: card.write(n))
    handed = dict((n, t) for t, n in card.run(card.watch()))
    assert max(handed["a.JPG"], handed["b.JPG"]) < 15 < handed["c.JPG"]


def test_a_long_video_keeps_the_copy_going(card):
    card.copy(0, "a.CR3")
    card.copy(2, "clip.MP4", seconds=100)
    card.copy(103, "b.CR3")
    assert _names(card.run(card.watch())) == ["a.CR3", "b.CR3"]
    assert any(s.waiting and s.seconds_left is None for s in card.states)


def test_a_file_left_open_does_not_hold_the_run_forever(card):
    card.copy(0, "a.CR3", seconds=10**9)
    assert _names(card.run(card.watch())) == ["a.CR3"]
    assert card.now < folder_watch.OPEN_LIMIT_SECONDS + 60


def test_photos_already_analyzed_are_counted_but_not_handed_out(card):
    card.write("a.CR3")
    card.write("c.CR3")
    card.copy(5, "b.CR3")
    watch = card.watch(already_done=["a.CR3", "c.CR3"])
    assert _names(card.run(watch)) == ["b.CR3"]
    assert (card.states[-1].handed, card.states[-1].total) == (3, 3)


def test_out_of_order_arrivals_go_on_from_the_last_photo(card):
    for n in ("1", "2", "7", "8"):
        card.write(f"{n}.CR3")
    card.copy(5, "3.CR3")
    card.copy(5, "9.CR3")
    handed = _names(card.run(card.watch(), analysis_seconds=2))
    assert sorted(handed) == [f"{n}.CR3" for n in "123789"]
    assert handed.index("9.CR3") < handed.index("3.CR3")


def test_finish_stops_the_wait_and_leaves_out_unfinished_photos(card):
    card.write("a.CR3")
    card.copy(0, "b.CR3", seconds=500)
    watch = card.watch()
    card.at(12, watch.finish)
    assert _names(card.run(watch)) == ["a.CR3"]
    assert card.now < 15
    assert card.states[-1].total == 1 and watch.everything_handed


def test_finish_still_hands_out_the_finished_photos(card):
    for n in ("a.CR3", "b.CR3", "c.JPG"):
        card.write(n)
    watch = card.watch()
    names = watch.names()
    assert next(names) == "a.CR3"
    watch.finish()
    assert list(names) == ["b.CR3", "c.JPG"]


def test_cancelling_ends_the_wait_and_reports_whether_photos_were_left(card):
    cancel = threading.Event()
    card.write("a.CR3")
    watch = card.watch(cancel_event=cancel)
    card.at(10, cancel.set)
    assert _names(card.run(watch)) == ["a.CR3"]
    assert card.now <= 12 and watch.stopped and watch.everything_handed

    card.write("b.CR3")
    watch = card.watch(cancel_event=cancel)
    assert card.run(watch) == [] and not watch.everything_handed


def test_a_deleted_photo_is_skipped(card):
    card.write("a.CR3")
    card.write("b.CR3")
    watch = card.watch()
    os.remove(card.folder / "b.CR3")
    assert _names(card.run(watch)) == ["a.CR3"]


def test_a_folder_that_drops_out_for_a_moment_is_picked_up_again(card, monkeypatch):
    real, gone = os.scandir, []

    def scandir(path):
        if gone:
            raise OSError("device not ready")
        return real(path)

    monkeypatch.setattr(folder_watch.os, "scandir", scandir)
    card.write("a.CR3")
    watch = card.watch()
    card.at(5, lambda: gone.append(1))
    card.at(15, gone.clear)
    card.copy(14, "b.CR3")
    assert _names(card.run(watch)) == ["a.CR3", "b.CR3"]


def test_the_countdown_restarts_with_every_new_file(card):
    card.write("a.CR3")
    card.copy(25, "b.CR3")
    card.run(card.watch())
    left = [s.seconds_left for s in card.states if s.waiting and s.seconds_left is not None]
    lowest = next(i for i, s in enumerate(left) if s < 10)
    assert max(left[lowest:]) > 25
    assert left[-1] < 2


def test_sidecars_do_not_look_like_a_copy(tmp_path, monkeypatch):
    old = Copying(tmp_path, monkeypatch, age=3600)
    old.write("a.CR3")
    watch = old.watch()
    old.write("a.xmp")
    old.advance(3)
    assert _names(old.run(watch)) == ["a.CR3"]
    assert old.now < 10


def test_neighbours_name_the_photos_before_and_after(card):
    for n in ("a.CR3", "b.CR3", "c.CR3"):
        card.write(n)
    watch = card.watch()
    card.run(watch)
    assert [watch.neighbours(n) for n in ("a.CR3", "b.CR3")] == [(None, "b.CR3", True), ("a.CR3", "c.CR3", True)]
    assert watch.neighbours("c.CR3")[:2] == ("b.CR3", None)


def test_finish_from_another_thread_wakes_a_real_wait(tmp_path):
    (tmp_path / "a.CR3").write_bytes(FULL)
    watch = FolderWatch(str(tmp_path), scan_seconds=0.05, settle_seconds=0.05)
    watch.begin([])
    timer = threading.Timer(0.5, watch.finish)
    timer.start()
    started = time.monotonic()
    assert list(watch.names()) == ["a.CR3"]
    assert time.monotonic() - started < 5
    timer.join()


@pytest.mark.skipif(sys.platform != "win32", reason="open files can only be seen on Windows")
def test_windows_sees_a_file_another_program_is_writing(tmp_path):
    path = tmp_path / "a.CR3"
    writer = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; f = open(sys.argv[1], 'wb'); f.write(b'x' * 9000); f.flush(); print('open', flush=True); input()",
         str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert writer.stdout.readline().strip() == "open"
        assert file_state(str(path)) == folder_watch.WRITING
    finally:
        writer.communicate("\n", timeout=30)
    assert file_state(str(path)) == folder_watch.READY
    with open(path, "rb"):  # a program that only reads it is no obstacle
        assert file_state(str(path)) == folder_watch.READY
