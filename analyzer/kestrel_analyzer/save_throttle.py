"""Spaces out the saves of a folder's database while it is being analysed.

Every save rewrites the whole CSV, so its cost grows with the folder: a few milliseconds at 100
photos, over half a second at 10,000. Saving after each photo would spend more time on the CSV
than on the photos in a large folder.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

import pandas as pd

# A save may take up to this share of the run's time. The wait between saves is also the most
# work a crash can lose, about ten times one save (those photos are analysed again on resume).
MAX_SHARE = 0.1


class SaveThrottle:
    """Calls ``save(database, stage)`` right away while saves are cheap, and less often as they get slower.

    ``max_share`` 1.0 saves every time.
    """

    def __init__(
        self,
        save: Callable[[pd.DataFrame, str], bool],
        clock: Callable[[], float] = time.monotonic,
        max_share: float = MAX_SHARE,
    ):
        self._max_share = max_share
        self._save = save
        self._clock = clock
        self._not_before = float("-inf")
        self._pending: Optional[tuple] = None

    def save(self, database: pd.DataFrame, stage: str) -> None:
        self._pending = (database, stage)
        if self._clock() >= self._not_before:
            self.flush()

    def flush(self) -> None:
        """Write what is waiting, if anything. Needed on every way out of a run."""
        if self._pending is None:
            return
        started = self._clock()
        if self._save(*self._pending):
            self._pending = None
            finished = self._clock()
            self._not_before = finished + (finished - started) * (1.0 / self._max_share - 1.0)

    def discard(self) -> None:
        """Forget what is waiting, because the caller has just saved the same rows itself."""
        self._pending = None
