"""Database saves are spaced by their own cost, and nothing finished is lost on the way out."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.save_throttle import SaveThrottle  # noqa: E402

pytestmark = pytest.mark.unit


class _Disk:
    """A fake clock plus a save that takes ``cost`` seconds."""

    def __init__(self, cost):
        self.now, self.cost, self.saved, self.works = 0.0, cost, [], True
        self.throttle = SaveThrottle(self.save, clock=lambda: self.now)

    def save(self, rows, _stage):
        self.now += self.cost
        if self.works:
            self.saved.append(rows)
        return self.works

    def run(self, photos, seconds_each):
        for i in range(photos):
            self.now += seconds_each
            self.throttle.save(i, "save_database")


def test_cheap_saves_happen_after_every_photo():
    d = _Disk(cost=0.01)
    d.run(20, seconds_each=1.0)
    assert d.saved == list(range(20))


def test_slow_saves_stay_under_a_tenth_of_the_run_and_flush_keeps_the_last_photo():
    d = _Disk(cost=0.6)
    d.run(300, seconds_each=1.0)
    assert len(d.saved) * d.cost <= 0.1 * d.now + d.cost
    d.throttle.flush()
    assert d.saved[-1] == 299


def test_flush_writes_nothing_twice():
    d = _Disk(cost=0.01)
    d.run(1, seconds_each=1.0)
    d.throttle.flush()
    assert d.saved == [0]


def test_a_failed_save_is_tried_again_with_the_next_photo():
    d = _Disk(cost=1.3)
    d.works = False
    d.run(2, seconds_each=0.5)
    d.works = True
    d.run(1, seconds_each=0.5)
    assert d.saved == [0]
    assert d.now == pytest.approx(3 * 1.8)


def test_discard_drops_what_the_caller_saved_itself():
    d = _Disk(cost=5.0)
    d.run(2, seconds_each=0.1)
    d.throttle.discard()
    d.throttle.flush()
    assert d.saved == [0]


def test_max_share_of_one_saves_every_photo_however_slow():
    d = _Disk(cost=5.0)
    d.throttle = SaveThrottle(d.save, clock=lambda: d.now, max_share=1.0)
    d.run(20, seconds_each=0.1)
    assert d.saved == list(range(20))
