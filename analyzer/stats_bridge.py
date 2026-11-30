"""Photography stats methods of the JS bridge: totals, crops and the share card.

``api_bridge.Api`` inherits ``StatsBridgeMixin``. The stats themselves are
``photo_stats``; this file only validates input and shapes results.
"""
from __future__ import annotations

import base64
import os

import photo_stats
from settings_utils import error, info

_PNG_PREFIX = 'data:image/png;base64,'
_MAX_CARD_BYTES = 12 * 1024 * 1024


class StatsBridgeMixin:
    """Lifetime photography stats for Settings > Stats and milestone prompts."""

    def get_photo_stats(self):
        """Lifetime totals plus a data URL for each top species' newest crop."""
        try:
            store = photo_stats.load_store()
            totals = photo_stats.aggregate(store)
            for sp in totals['top_species']:
                data = photo_stats.crop_bytes(store, sp['name'])
                sp['crop'] = ('data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')) if data else ''
            return {'success': True, 'stats': totals}
        except Exception as e:
            error(f'[API] get_photo_stats error: {e}')
            return {'success': False, 'error': str(e)}

    def _queue_stats_backfill(self, root_real: str, kestrel_dir: str) -> None:
        """Summarise a just-opened folder if its stats entry is missing or stale.

        Skipped while the folder is being analyzed: the CSV changes after every
        photo then, and the finished run summarises it anyway.
        """
        try:
            from queue_manager import _queue_manager
            if _queue_manager.has_running_writer(root_real):
                return
            photo_stats.collect_folder_async(root_real, kestrel_dir)
        except Exception as e:  # stats must never break opening a folder
            error(f'[API] stats backfill error: {e}')

    def save_stats_card(self, data_url):
        """Ask where to save the share card PNG the frontend drew, then write it."""
        try:
            if not isinstance(data_url, str) or not data_url.startswith(_PNG_PREFIX):
                return {'success': False, 'error': 'Not a PNG image'}
            data = base64.b64decode(data_url[len(_PNG_PREFIX):], validate=True)
            if not data.startswith(b'\x89PNG') or len(data) > _MAX_CARD_BYTES:
                return {'success': False, 'error': 'Not a PNG image'}
            path = self._pywebview_save_dialog('kestrel-stats.png')
            if not path:
                return {'success': False, 'cancelled': True}
            if not path.lower().endswith('.png'):
                path += '.png'
            from kestrel_analyzer.atomic_io import write_bytes_atomic
            write_bytes_atomic(path, data)
            info('[API] stats card saved')
            return {'success': True, 'name': os.path.basename(path)}
        except Exception as e:
            error(f'[API] save_stats_card error: {e}')
            return {'success': False, 'error': str(e)}

    @staticmethod
    def _pywebview_save_dialog(default_name: str) -> str:
        """Native save panel (NSSavePanel on macOS grants sandbox write access)."""
        import webview
        wins = getattr(webview, 'windows', None)
        if not wins:
            return ''
        file_dialog = getattr(webview, 'FileDialog', None)
        kind = getattr(file_dialog, 'SAVE', None) if file_dialog is not None else None
        if kind is None:
            kind = getattr(webview, 'SAVE_DIALOG', None)
        if kind is None:
            return ''
        result = wins[0].create_file_dialog(kind, save_filename=default_name, file_types=('PNG image (*.png)',))
        if isinstance(result, (list, tuple)):
            result = result[0] if result else ''
        return str(result or '')
