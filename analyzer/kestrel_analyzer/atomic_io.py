"""Atomic file writes: the one temp-file + ``os.replace`` implementation.

Writing with ``open(path, "w")`` truncates the destination first, so a crash,
power loss or full disk mid-write leaves a partial file. Every writer here goes
to a unique temp file in the destination's directory, flushes and fsyncs it,
then ``os.replace``s it into place, so readers see either the whole previous
file or the whole new one. On failure the temp file is removed and the previous
file is left untouched; there is deliberately no fallback to a direct write.

Standard library only, so modules that must not pull in pandas (settings,
sidecars, cloud stores) can import it. ``kestrel_analyzer.database`` re-exports
these names.
"""
from __future__ import annotations

import filecmp
import json
import os
import shutil
import stat
import tempfile
import time
from typing import Any, Callable, Optional

DEFAULT_PREFIX = ".kestrel_atomic_"
DEFAULT_SUFFIX = ".tmp"


def retry_on_file_lock(op, attempts: int = 12, delay: float = 0.02):
    """Run ``op()``, retrying briefly on Windows' transient file-sharing errors.

    ``os.replace`` is atomic on both POSIX and Windows, but Windows adds a
    constraint POSIX does not have: CPython opens files without
    ``FILE_SHARE_DELETE``, so while *any* handle is open on the destination the
    underlying ``MoveFileEx`` fails with ``ERROR_ACCESS_DENIED`` (5) or
    ``ERROR_SHARING_VIOLATION`` (32). Symmetrically, a reader that calls
    ``open()`` during the rename can catch the destination in a delete-pending
    state and get ``ERROR_ACCESS_DENIED``. Both surface as ``PermissionError``.

    So on Windows the atomic write guarantees all-or-nothing *content* but not a
    collision-free ``open()``: the pipeline saving after every image and the UI's
    auto-refresh reader will occasionally step on each other in both directions.
    Both sides retry through here rather than failing — the writer to avoid
    silently dropping a save, the reader to avoid a spurious load error.

    Escalating backoff caps the total wait at roughly 1.3s; if the file is still
    locked after that the error propagates to the caller. POSIX never raises
    here and always succeeds on the first attempt.

    This is a mitigation, not a guarantee. A reader that reopens the file in a
    zero-gap loop can starve the writer past the retry window — genuinely fixing
    that would mean opening the destination with ``FILE_SHARE_DELETE``, which
    CPython's ``open()`` cannot do. The app's readers poll on a UI timer, so the
    window is wide open in practice.
    """
    for attempt in range(attempts):
        try:
            return op()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay * (attempt + 1))


def write_atomic(
    path,
    write_fn: Callable[[Any], None],
    *,
    binary: bool = False,
    encoding: str = "utf-8",
    newline: Optional[str] = "",
    prefix: str = DEFAULT_PREFIX,
    suffix: str = DEFAULT_SUFFIX,
    fsync: bool = True,
    before_replace: Optional[Callable[[str], None]] = None,
) -> None:
    """Call ``write_fn(file)`` on a temp file beside ``path``, then replace ``path``.

    ``write_fn`` gets an open file (text unless ``binary``) and writes the whole
    payload. ``prefix``/``suffix`` name the temp file, so callers that reap
    orphans from crashed writes can find theirs. ``before_replace(tmp_path)``
    runs after the data is on disk and before the replace, for fixing
    permissions or promoting a backup. ``fsync=False`` is for frequent,
    disposable writes such as live-preview frames.
    """
    path = os.fspath(path)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)

    # mkstemp creates with O_EXCL, so concurrent writers never share a temp path.
    tmp_fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=directory)
    try:
        # If fdopen raises it has not taken ownership of the descriptor; close
        # it so it can't leak (on Windows a leaked handle keeps the temp locked).
        try:
            if binary:
                f = os.fdopen(tmp_fd, "wb")
            else:
                f = os.fdopen(tmp_fd, "w", encoding=encoding, newline=newline)
        except BaseException:
            os.close(tmp_fd)
            raise
        with f:
            write_fn(f)
            # flush() errors (ENOSPC, EIO) must propagate: a partial temp file
            # must not be os.replace'd over a good destination.
            f.flush()
            if fsync:
                try:
                    os.fsync(f.fileno())
                except OSError:
                    # fsync can legitimately fail on some network filesystems;
                    # the replace below still gives readers an all-or-nothing view.
                    pass
        if before_replace is not None:
            before_replace(tmp)
        retry_on_file_lock(lambda: os.replace(tmp, path))
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass  # already gone or never created; the original error is what matters
        raise


def write_text_atomic(path, text: str, encoding: str = "utf-8", **kwargs) -> None:
    """Write ``text`` to ``path`` atomically. ``kwargs`` go to ``write_atomic``."""
    write_atomic(path, lambda f: f.write(text), encoding=encoding, **kwargs)


def write_bytes_atomic(path, data: bytes, **kwargs) -> None:
    """Write ``data`` to ``path`` atomically. ``kwargs`` go to ``write_atomic``."""
    write_atomic(path, lambda f: f.write(data), binary=True, **kwargs)


def write_json_atomic(path, obj, indent: Optional[int] = 2, sort_keys: bool = False, **kwargs) -> None:
    """Serialize ``obj`` to JSON at ``path`` atomically.

    Streams through ``json.dump`` rather than building the string first, which
    matters for large scenedata payloads.
    """
    write_atomic(path, lambda f: json.dump(obj, f, indent=indent, sort_keys=sort_keys), **kwargs)


def copy_file_atomic(src_path: str, dst_path: str) -> None:
    """Copy ``src_path`` over ``dst_path`` atomically, keeping mode and mtime."""
    def _copy(dst_f):
        with open(src_path, "rb") as src_f:
            shutil.copyfileobj(src_f, dst_f)

    def _copystat(tmp):
        try:
            shutil.copystat(src_path, tmp)
        except OSError:
            pass  # best-effort, as with shutil.copy2

    write_atomic(dst_path, _copy, binary=True, before_replace=_copystat)


_IS_WINDOWS = os.name == 'nt'


def unlink_even_if_read_only(path: str) -> None:
    """``os.unlink`` that also removes a file carrying the read-only attribute.

    Windows refuses to delete a read-only file (``WinError 5``, access denied),
    while renaming one is allowed. Camera "protect", card readers and some
    import tools leave RAW files read-only, so a move that ends in an unlink
    would fail on every such photo. On that error the attribute is cleared and
    the unlink retried once; if the retry fails too, the mode is put back.
    POSIX unlink ignores the file's own mode, so nothing changes there.
    """
    try:
        os.unlink(path)
        return
    except PermissionError:
        if not _IS_WINDOWS:
            raise
        mode = os.stat(path).st_mode
        if mode & stat.S_IWRITE:
            raise  # not the read-only attribute: a lock or an ACL
    os.chmod(path, mode | stat.S_IWRITE)
    try:
        os.unlink(path)
    except OSError:
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        raise


def _unlink_moved_name(src: str, dst: str) -> None:
    """Remove ``src`` once ``dst`` holds the file, keeping ``dst`` read-only if ``src`` was.

    A hard link shares the read-only attribute with its other name, so clearing
    it to delete ``src`` clears it on ``dst`` too; it is set back afterwards.
    A separate copy keeps its own attribute and is left alone.
    """
    try:
        mode = os.stat(src).st_mode
        linked = os.path.samefile(src, dst)
    except OSError:
        mode, linked = None, False
    unlink_even_if_read_only(src)
    if linked and not mode & stat.S_IWRITE:
        try:
            os.chmod(dst, mode)
        except OSError:
            pass  # the move is done; only the attribute is lost


def _unlink_src_or_rollback(src: str, dst: str) -> None:
    """Unlink ``src`` after ``dst`` was created; drop ``dst`` if that unlink fails.

    The no-overwrite guard treats an existing ``dst`` as a permanent conflict.
    If we created ``dst`` (hard link or exclusive copy) and then fail to remove
    ``src``, the caller reports failure while ``dst`` still exists — a retry
    for the same name is then refused forever. Rolling back ``dst`` restores
    the pre-move state so a later attempt can succeed.
    """
    try:
        _unlink_moved_name(src, dst)
    except OSError:
        try:
            unlink_even_if_read_only(dst)
        except OSError:
            pass
        raise


def copy_no_overwrite(src: str, dst: str) -> None:
    """Copy ``src`` to a new file ``dst``; raise ``FileExistsError`` if it exists.

    The destination is created with ``O_CREAT|O_EXCL``, so a file that appears
    between a caller's ``exists()`` check and the copy is never replaced. On
    any failure the partial destination is removed. mtime and mode are carried
    across best-effort: ``copystat`` can legitimately fail on SMB/NFS and exFAT
    targets, and a lost timestamp must never fail a copy whose bytes are
    already durable.
    """
    src = os.fspath(src)
    dst = os.fspath(dst)
    parent = os.path.dirname(dst)
    if parent:
        os.makedirs(parent, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, 'O_BINARY'):
        flags |= os.O_BINARY
    fd = os.open(dst, flags)
    try:
        with os.fdopen(fd, 'wb') as dest_fh:
            fd = -1
            with open(src, 'rb') as src_fh:
                shutil.copyfileobj(src_fh, dest_fh)
            dest_fh.flush()
            os.fsync(dest_fh.fileno())
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(dst)
        except OSError:
            pass
        raise
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass


def move_no_overwrite(src: str, dst: str) -> None:
    """Move ``src`` to ``dst`` without replacing an existing destination.

    ``os.rename`` / ``shutil.move`` overwrite on POSIX. Prefer a same-filesystem
    hard link (``os.link`` raises ``FileExistsError`` if ``dst`` already exists)
    then unlink the source. When linking is unsupported (cross-device, some
    Windows setups), copy with :func:`copy_no_overwrite` then unlink the source.
    Never falls through to ``shutil.move``. If unlinking ``src`` fails after
    ``dst`` exists, ``dst`` is removed so a retry is not blocked.

    Both paths preserve the source's mtime and mode. The hard link gets that for
    free — it is the same inode — but the copy fallback would otherwise stamp the
    destination with the time of the move and default permission bits. That
    fallback is not an exotic branch: ``os.link`` fails cross-device and on
    exFAT/FAT32, which is how camera cards and most portable drives are
    formatted, so it is the *common* path for a destination on another volume.
    """
    src = os.fspath(src)
    dst = os.fspath(dst)
    parent = os.path.dirname(dst)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        os.link(src, dst)
    except FileExistsError:
        raise
    except OSError:
        copy_no_overwrite(src, dst)
    _unlink_src_or_rollback(src, dst)


def _holds_same_bytes(src: str, dst: str) -> bool:
    """True when ``dst`` is a regular file (not a link) with exactly ``src``'s bytes."""
    try:
        if os.path.islink(dst) or not os.path.isfile(dst):
            return False
        if os.path.samefile(src, dst):
            return True
        if os.path.getsize(src) != os.path.getsize(dst):
            return False
        return filecmp.cmp(src, dst, shallow=False)
    except OSError:
        return False


def move_unless_conflict(src: str, dst: str) -> None:
    """Move ``src`` to ``dst`` like :func:`move_no_overwrite`, accepting an identical ``dst``.

    When ``dst`` already holds exactly ``src``'s bytes the move has in effect
    already happened, so only ``src`` is removed. On Windows a file that another
    program holds open cannot be deleted under any of its names: the hard-link
    path can then create ``dst``, fail to unlink ``src`` and fail to roll ``dst``
    back, leaving the photo under both names. A folder copied together with its
    reject folder ends up the same way. Without this, every later move of that
    name is refused as a conflict. Anything else at ``dst`` still raises
    ``FileExistsError`` and is never touched.
    """
    try:
        move_no_overwrite(src, dst)
    except FileExistsError:
        if not _holds_same_bytes(src, dst):
            raise
        _unlink_moved_name(src, dst)
