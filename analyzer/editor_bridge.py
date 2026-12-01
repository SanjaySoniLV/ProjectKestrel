"""Editor-launch methods of the JS bridge: open one photo, or several at once.

``api_bridge.Api`` inherits ``EditorBridgeMixin``. Path checks use the Api's
root-jail helpers (``_resolve_editor_target``, ``_is_within_root``,
``_editor_extension_allowed``); the launching itself is ``editor_launch``.
"""
from __future__ import annotations

import os

import editor_launch
import mac_sandbox
import photo_stats
from settings_utils import _ALLOWED_EDITORS, error, warn

# One launch puts every path on the editor's command line. Windows caps a
# command line at 32,767 characters, so 200 long paths still fit.
MAX_EDITOR_BATCH = 200


class EditorBridgeMixin:
    """Open originals in the user's chosen editor."""

    def _editor_target(self, root: str, relative: str) -> tuple[str, str, str]:
        """Resolve one photo inside ``root``. Returns (target, root, error)."""
        target, resolved_root = self._resolve_editor_target(root, relative)
        if not target:
            return '', '', 'Invalid path'
        if not self._is_within_root(target, resolved_root):
            self._log_security_reject('open_in_editor', 'Path escapes allowed root', root=root, relative=relative)
            return '', '', 'Path escapes allowed root'
        if not os.path.exists(target):
            return '', '', 'File not found'
        if not self._editor_extension_allowed(target):
            return '', '', 'Extension not allowed'
        return target, resolved_root, ''

    @staticmethod
    def _launch_in_editor(targets: list[str], resolved_root: str, editor: str) -> None:
        editor_name = str(editor or 'system').strip().lower()
        if editor_name not in _ALLOWED_EDITORS:
            editor_name = 'system'
        # Under the App Sandbox, hold security-scoped access to the folder
        # while LaunchServices hands the files to the editor (no-op off
        # sandbox; editor_launch itself routes through NSWorkspace there).
        if mac_sandbox.is_sandboxed():
            with mac_sandbox.access_for(resolved_root):
                editor_launch.launch_many(targets, editor_name)
        else:
            editor_launch.launch_many(targets, editor_name)
        try:
            photo_stats.count_editor_opens(len(targets))
        except OSError as e:  # the editor already opened; a missed count is harmless
            warn(f'[API] editor opens not counted: {e}')

    def open_in_editor(self, root: str, relative: str, editor: str = 'system'):
        """Open a photo in the configured editor."""
        try:
            target, resolved_root, err = self._editor_target(root, relative)
            if err:
                return {'success': False, 'error': err, 'path': target or None}
            self._launch_in_editor([target], resolved_root, editor)
            return {'success': True, 'path': target}
        except Exception as e:
            error(f'[API] open_in_editor error: {e}')
            return {'success': False, 'error': str(e)}

    def open_many_in_editor(self, root: str, relatives: list, editor: str = 'system'):
        """Open several photos from one folder in the configured editor, in one launch.

        Photos that are missing or not an image type are skipped and counted;
        a path that escapes ``root`` is skipped and logged. Returns
        ``{'success', 'opened', 'skipped'}``.
        """
        try:
            if not isinstance(relatives, (list, tuple)) or not relatives:
                return {'success': False, 'error': 'No photos given'}
            if len(relatives) > MAX_EDITOR_BATCH:
                return {'success': False, 'error': 'Too many photos', 'max': MAX_EDITOR_BATCH}
            targets: list[str] = []
            resolved_root = ''
            skipped = 0
            for rel in relatives:
                target, rr, err = self._editor_target(root, str(rel or ''))
                if err:
                    skipped += 1
                    continue
                if target not in targets:
                    targets.append(target)
                    resolved_root = rr
            if not targets:
                return {'success': False, 'error': 'No photos could be opened', 'skipped': skipped}
            if skipped:
                warn(f'[API] open_many_in_editor: skipped {skipped} of {len(relatives)} photos')
            self._launch_in_editor(targets, resolved_root, editor)
            return {'success': True, 'opened': len(targets), 'skipped': skipped}
        except Exception as e:
            error(f'[API] open_many_in_editor error: {e}')
            return {'success': False, 'error': str(e)}
