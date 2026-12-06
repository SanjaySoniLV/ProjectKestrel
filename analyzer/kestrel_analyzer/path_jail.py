"""Checks that a file the app is about to modify, copy or move stays in a photo folder.

A bare filename that passes a basename check can still be a symlink whose
target lives anywhere on disk. Writing through it, or copying it, reaches that
target, so callers that act on a user's originals check the file itself here.

Standard library only.
"""
from __future__ import annotations

import os

# Copy and move open the source and follow links. Callers skip with this
# reason instead of acting on a symlink or a path that resolves outside root.
UNJAILED_REASON = 'symlink or outside folder'


def regular_file_in_root(path: str, root_real: str) -> bool:
    """True when ``path`` is a regular file, not a symlink, whose real path is under ``root_real``.

    ``root_real`` must already be a ``realpath``.
    """
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        real = os.path.normcase(os.path.realpath(path))
        root = os.path.normcase(root_real)
        return os.path.commonpath([real, root]) == root
    except (OSError, ValueError):
        # ValueError: different drives on Windows, so not under root.
        return False
