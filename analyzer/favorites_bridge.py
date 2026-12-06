"""Copy or move a folder's favorite photos to another folder.

``api_bridge.Api`` inherits ``FavoritesBridgeMixin``. The companion lookup
(RAW+JPEG pairs, ``.xmp`` sidecars, case-insensitive matching) is the reject
move's: ``_build_dir_index``, ``_resolve_dir_filename`` and
``_find_companion_files`` on ``Api``, so a favorite leaves with exactly the
files a reject would take with it.

Existing files in the destination are never replaced. When a name is taken,
the photo is treated as already copied if every taken name holds a file of the
same size and modification time as the source (re-running the copy into the
same folder is a no-op). Otherwise the whole photo, companions included, is
copied under the first free ``-2``, ``-3``, ... suffix on its stem, so
``IMG_0001.CR3`` + ``IMG_0001.JPG`` stay a pair as ``IMG_0001-2.CR3`` +
``IMG_0001-2.JPG``.
"""
from __future__ import annotations

import contextlib
import os

from kestrel_analyzer.atomic_io import copy_no_overwrite, move_no_overwrite
from kestrel_analyzer.path_jail import UNJAILED_REASON, regular_file_in_root
from settings_utils import error, info, warn

try:
    import mac_sandbox as _mac_sandbox
except ImportError:
    _mac_sandbox = None

_REJECTS_DIRNAME = '_KESTREL_Rejects'
_MAX_SUFFIX = 999
_MTIME_SLACK_SEC = 2.0  # FAT/exFAT store mtime in 2 s steps

SOURCE_NOT_FOUND = 'source not found'
IN_REJECTS_NOT_MOVED = 'in the rejects folder; only copied, never moved'
NO_FREE_NAME = 'no free file name in the destination'
DEST_EXISTS = 'a file with this name already exists in the destination'


def _same_file(src: str, dst: str) -> bool:
    """True when ``dst`` looks like an earlier copy of ``src`` (size and mtime)."""
    try:
        a, b = os.stat(src), os.stat(dst)
    except OSError:
        return False
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= _MTIME_SLACK_SEC


def _suffixed(name: str, stem: str, n: int) -> str:
    """``name`` with ``-n`` added after ``stem`` (``IMG.CR3.xmp`` -> ``IMG-2.CR3.xmp``)."""
    if stem and name.startswith(stem):
        return f'{stem}-{n}{name[len(stem):]}'
    base, ext = os.path.splitext(name)
    return f'{base}-{n}{ext}'


def plan_destination_names(src_dir: str, names: list[str], dest_dir: str) -> list[tuple[str, str | None]]:
    """Map each file of one photo (main first) to its destination name.

    ``None`` means the file is already in ``dest_dir`` and is left alone. An
    empty list means every suffix up to ``_MAX_SUFFIX`` is taken.
    """
    taken = [n for n in names if os.path.lexists(os.path.join(dest_dir, n))]
    if not taken:
        return [(n, n) for n in names]
    if all(_same_file(os.path.join(src_dir, n), os.path.join(dest_dir, n)) for n in taken):
        return [(n, None if n in taken else n) for n in names]
    stem = os.path.splitext(names[0])[0]
    for i in range(2, _MAX_SUFFIX + 1):
        mapped = [(n, _suffixed(n, stem, i)) for n in names]
        if not any(os.path.lexists(os.path.join(dest_dir, d)) for _, d in mapped):
            return mapped
    return []


def _drop_unjailed(src_dir: str, names: list[str], root_real: str) -> tuple[list[str], list[dict]]:
    """Keep only regular files whose real path stays under ``root_real``.

    Copy and move open the source, which follows a symlink, so a name that
    only appears to live in the folder can still read a file outside it.
    """
    kept: list[str] = []
    skipped: list[dict] = []
    for name in names:
        if regular_file_in_root(os.path.join(src_dir, name), root_real):
            kept.append(name)
            continue
        warn(f'[favorites] skipped symlink or out-of-folder file: {name}')
        skipped.append({'filename': name, 'reason': UNJAILED_REASON})
    return kept, skipped


class FavoritesBridgeMixin:
    """``copy_favorites_to_folder`` for the folder actions menu and Cull mode."""

    def _favorite_source(self, name, root_real, root_index, rejects_real, rejects_index):
        """(directory, on-disk name, index) for a favorite, shoot folder first."""
        real = self._resolve_dir_filename(name, root_index, root_real)
        if real:
            return root_real, real, root_index
        if rejects_real:
            real = self._resolve_dir_filename(name, rejects_index, rejects_real)
            if real:
                return rejects_real, real, rejects_index
        return '', '', None

    def _rejects_dir_in_root(self, root_real: str) -> str:
        path = os.path.join(root_real, _REJECTS_DIRNAME)
        if not os.path.isdir(path):
            return ''
        real = os.path.realpath(path)
        if not self._is_within_root(real, root_real):
            self._log_security_reject('copy_favorites_to_folder', 'Reject folder escapes root',
                                      root=root_real, reject=real)
            return ''
        return real

    def _validate_favorites_dest(self, dest_path: str, root_real: str) -> tuple[str, str]:
        dest_real, err = self._validate_root_dir(dest_path, context='copy_favorites_to_folder',
                                                 require_exists=True)
        if err:
            return '', err
        if os.path.normcase(dest_real) == os.path.normcase(root_real):
            return '', 'Choose a different folder from the one the photos are in'
        kestrel_dir = os.path.realpath(os.path.join(root_real, '.kestrel'))
        if self._is_within_root(dest_real, kestrel_dir):
            self._log_security_reject('copy_favorites_to_folder', 'Destination inside .kestrel',
                                      dest=dest_real)
            return '', 'Invalid destination folder'
        return dest_real, ''

    def _transfer_favorite(self, src_dir, names, dest_real, move):
        """Copy or move one photo's files. Returns (done, renamed_to, already, skipped)."""
        plan = plan_destination_names(src_dir, names, dest_real)
        if not plan:
            return [], '', [], [{'filename': names[0], 'reason': NO_FREE_NAME}]
        transfer = move_no_overwrite if move else copy_no_overwrite
        done, already, skipped = [], [], []
        for i, (src_name, dst_name) in enumerate(plan):
            if dst_name is None:
                already.append(src_name)
                continue
            try:
                transfer(os.path.join(src_dir, src_name), os.path.join(dest_real, dst_name))
                done.append(src_name)
            except FileExistsError:
                warn(f'[favorites] destination appeared meanwhile, not overwriting: {dst_name}')
                skipped.append({'filename': src_name, 'reason': DEST_EXISTS})
            except OSError as e:
                warn(f'[favorites] failed to transfer {src_name}: {e}')
                skipped.append({'filename': src_name, 'reason': type(e).__name__})
            if i == 0 and not done and not already:
                # The main file failed: leave its companions where they are.
                return [], '', [], skipped
        renamed_to = plan[0][1] if plan[0][1] not in (None, names[0]) else ''
        return done, renamed_to, already, skipped

    def copy_favorites_to_folder(self, root_path: str, filenames, dest_path: str, move: bool = False):
        """Copy (or with ``move`` True, move) favorites and their companions.

        ``filenames`` are bare names of photos in ``root_path``. A favorite
        that was rejected into ``_KESTREL_Rejects`` is found there and copied,
        but never moved (that would break undoing the reject).

        Returns ``success`` (False on a bad folder or when no requested photo
        was transferred or already there), ``transferred`` (requested names
        copied or moved), ``renamed`` (``{'filename', 'to'}`` for photos given a
        suffix), ``already`` (requested names already in the destination),
        ``skipped`` (``{'filename', 'reason'}`` for files left alone), ``files``
        (every file transferred, companions included) and ``dest``.
        """
        try:
            root_real, err = self._validate_root_dir(root_path, context='copy_favorites_to_folder',
                                                     require_exists=True)
            if err:
                return {'success': False, 'error': err}
            dest_real, err = self._validate_favorites_dest(dest_path, root_real)
            if err:
                return {'success': False, 'error': err}
            raw = filenames if isinstance(filenames, (list, tuple)) else ([filenames] if filenames else [])
            move = bool(move)
            with (_mac_sandbox.access_for(dest_real) if _mac_sandbox else contextlib.nullcontext()):
                result = self._transfer_favorites(root_real, raw, dest_real, move)
            info(f"[favorites] {'moved' if move else 'copied'} {len(result['transferred'])} photo(s), "
                 f"{result['files']} file(s); {len(result['already'])} already there, "
                 f"{len(result['skipped'])} skipped")
            return result
        except Exception as e:
            error(f'[API] copy_favorites_to_folder error: {e}')
            return {'success': False, 'error': str(e)}

    def _transfer_favorites(self, root_real, raw_names, dest_real, move):
        root_index = self._build_dir_index(root_real)
        rejects_real = self._rejects_dir_in_root(root_real)
        rejects_index = self._build_dir_index(rejects_real) if rejects_real else None
        requested, transferred, already, renamed, skipped = [], [], [], [], []
        files = 0
        for raw in raw_names:
            name = self._sanitize_plain_filename(raw, context='copy_favorites_to_folder')
            requested.append(name or str(raw))
            if not name:
                skipped.append({'filename': str(raw), 'reason': 'invalid filename'})
                continue
            src_dir, real, index = self._favorite_source(name, root_real, root_index,
                                                         rejects_real, rejects_index)
            if not real:
                skipped.append({'filename': name, 'reason': SOURCE_NOT_FOUND})
                continue
            if move and src_dir != root_real:
                skipped.append({'filename': name, 'reason': IN_REJECTS_NOT_MOVED})
                continue
            names = [real, *self._find_companion_files(src_dir, real, dir_index=index)]
            kept, blocked = _drop_unjailed(src_dir, names, root_real)
            skipped.extend(blocked)
            # The main file is names[0]. If it is a link or outside the folder,
            # leave its companions too: transferring them would treat a sidecar
            # as the photo.
            if not kept or kept[0] != real:
                continue
            done, renamed_to, there, file_skipped = self._transfer_favorite(src_dir, kept, dest_real, move)
            files += len(done)
            skipped.extend(file_skipped)
            if done and done[0] == real:
                transferred.append(real)
                if renamed_to:
                    renamed.append({'filename': real, 'to': renamed_to})
            elif there and there[0] == real:
                already.append(real)
        _all, success = self._requested_mains_outcome(requested, transferred + already)
        result = {
            'success': success, 'move': move, 'dest': dest_real, 'files': files,
            'transferred': transferred, 'renamed': renamed, 'already': already, 'skipped': skipped,
        }
        if not success:
            result['error'] = 'none of the photos could be copied (see skipped)'
        return result
