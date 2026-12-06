"""Photography stats methods of the JS bridge: totals, crops and the share card.

``api_bridge.Api`` inherits ``StatsBridgeMixin``. The stats themselves are
``photo_stats``; this file only validates input and shapes results.
"""
from __future__ import annotations

import base64
import os
import re
import uuid

import photo_stats
import rewind
import stats_sync
from settings_utils import error, info, load_persisted_settings, save_persisted_settings

_PNG_PREFIX = 'data:image/png;base64,'
_MAX_CARD_BYTES = 12 * 1024 * 1024


_CARD_NAME = re.compile(r'[a-z0-9-]{1,60}\.png')


def _png_bytes(data_url) -> bytes | None:
    """The PNG in a data URL from the frontend's canvas, or None."""
    if not isinstance(data_url, str) or not data_url.startswith(_PNG_PREFIX):
        return None
    try:
        data = base64.b64decode(data_url[len(_PNG_PREFIX):], validate=True)
    except ValueError:
        return None
    return data if data.startswith(b'\x89PNG') and len(data) <= _MAX_CARD_BYTES else None


def _attach_crops(store: dict, species: list[dict]) -> None:
    """Give each {name, count} a data URL of its local thumbnail ('' when none)."""
    crops: dict[str, str] = {}
    for sp in species:
        if sp['name'] not in crops:
            data = photo_stats.crop_bytes(store, sp['name'])
            crops[sp['name']] = ('data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')) if data else ''
        sp['crop'] = crops[sp['name']]


def _stats_device_id() -> str:
    """The random ID that keys this computer's synced counters.

    Never the telemetry machine ID: synced stats belong to an account, and the
    telemetry ID must stay unlinked from any account.
    """
    settings = load_persisted_settings()
    device_id = settings.get('stats_device_id')
    if isinstance(device_id, str) and re.fullmatch(r'[0-9a-f-]{36}', device_id):
        return device_id
    device_id = str(uuid.uuid4())
    settings['stats_device_id'] = device_id
    save_persisted_settings(settings)
    return device_id


class StatsBridgeMixin:
    """Lifetime photography stats for Settings > Stats and milestone prompts."""

    def get_photo_stats(self):
        """Lifetime totals, the folder list, and a data URL per top species' crop."""
        try:
            store = photo_stats.load_store()
            totals = photo_stats.aggregate(store)
            _attach_crops(store, totals['top_by_scenes'] + totals['top_by_photos'])
            settings = load_persisted_settings()
            totals['processed'] = int(settings.get('kestrel_impact_total_files') or 0)
            totals['compute_hours'] = round(float(settings.get('kestrel_impact_total_seconds') or 0) / 3600, 1)
            self._stats_refresh_stale()
            self._stats_sync_soon(store)
            return {'success': True, 'stats': totals, 'folders': photo_stats.folder_list(store),
                    'sync': self._stats_sync_status(store)}
        except Exception as e:
            error(f'[API] get_photo_stats error: {e}')
            return {'success': False, 'error': str(e)}

    def set_stats_folder_excluded(self, folder_id, excluded):
        """Remove a folder from the stats, or add it back."""
        try:
            if not isinstance(folder_id, str) or not re.fullmatch(r'[0-9a-f]{32}', folder_id):
                return {'success': False, 'error': 'Unknown folder'}
            if not photo_stats.set_folder_excluded(folder_id, bool(excluded)):
                return {'success': False, 'error': 'Unknown folder'}
            self._stats_sync_soon()
            return {'success': True}
        except Exception as e:
            error(f'[API] set_stats_folder_excluded error: {e}')
            return {'success': False, 'error': str(e)}

    # ── Account sync (opt-in; stats_sync.py) ────────────────────────────────

    def _stats_signed_in(self) -> bool:
        _token, _dev, err = self._check_auth_token()
        return err is None

    def _stats_sync_status(self, store: dict) -> dict:
        state = stats_sync.sync_state(store)
        pending, _removed = stats_sync.plan(store)
        return {'enabled': state['enabled'], 'signed_in': self._stats_signed_in(),
                'synced': len(state['sent']), 'pending': len(pending)}

    def _stats_sync_soon(self, store: dict | None = None) -> None:
        """Start a background sync when the user opted in and is signed in."""
        try:
            store = store if store is not None else photo_stats.load_store()
            if not stats_sync.sync_state(store)['enabled']:
                return
            from kestrel_analyzer.pipeline_version import read_app_version
            stats_sync.run_async(lambda: self._auth_make_client()[0], load_persisted_settings,
                                 _stats_device_id(), (read_app_version() or '')[:32])
        except Exception as e:  # sync is optional: never break the stats pane
            error(f'[API] stats sync error: {e}')

    def set_stats_sync(self, enabled):
        """Turn account sync on or off. Turning it off keeps what was synced."""
        try:
            photo_stats.update_sync(enabled=bool(enabled))
            if enabled:
                self._stats_sync_soon()
            return {'success': True, 'sync': self._stats_sync_status(photo_stats.load_store())}
        except Exception as e:
            error(f'[API] set_stats_sync error: {e}')
            return {'success': False, 'error': str(e)}

    def delete_synced_stats(self):
        """Delete the stats stored with the account and turn sync off."""
        try:
            client, err = self._auth_make_client()
            if err:
                return {'success': False, 'error': err.get('error', 'not signed in')}
            client.delete_photo_stats()
            photo_stats.update_sync(enabled=False, clear=True)
            info('[API] synced stats deleted')
            return {'success': True, 'sync': self._stats_sync_status(photo_stats.load_store())}
        except Exception as e:
            error(f'[API] delete_synced_stats error: {e}')
            return {'success': False, 'error': str(e)}

    def _stats_refresh_stale(self) -> None:
        """Bring folders whose database changed since their summary up to date.

        A folder opened mid-analysis, or merged from Cloud Compute after it was
        summarised, is caught here the next time stats load, without reopening it.
        Folders the local queue is writing are left for the run's own summary.
        """
        try:
            from queue_manager import _queue_manager

            def _after(n: int) -> None:
                if n:
                    self._stats_sync_soon()
            def _busy(root: str) -> bool:
                return bool(_queue_manager.has_running_writer(root)
                            or self._running_upgrade_job(os.path.join(root, '.kestrel')))
            photo_stats.refresh_stale_async(skip=_busy, done=_after)
        except Exception as e:  # stats must never break the pane
            error(f'[API] stats refresh error: {e}')

    # ── Kestrel Rewind (rewind.py) ──────────────────────────────────────────

    def get_rewind(self, year=None):
        """One year's Rewind (the newest year with photos unless one is given)."""
        try:
            store = photo_stats.load_store()
            years = rewind.years_available(store)
            y = str(year) if isinstance(year, (str, int)) and str(year) in years else (years[0] if years else '')
            data = rewind.summary(store, y) if y else None
            if data:
                _attach_crops(store, data['top_by_photos'] + data['top_by_scenes'])
            return {'success': True, 'years': years, 'rewind': data, 'build': rewind.build_status()}
        except Exception as e:
            error(f'[API] get_rewind error: {e}')
            return {'success': False, 'error': str(e)}

    def build_rewind(self, root_path):
        """Count every analysed folder under a folder the user picked."""
        try:
            root_real, err = self._validate_root_dir(root_path, context='build_rewind', require_exists=True)
            if err:
                return {'success': False, 'error': err}
            from queue_manager import _queue_manager
            started = rewind.build_from_folder(root_real, skip=_queue_manager.has_running_writer,
                                               done=self._stats_sync_soon)
            return {'success': True, 'started': started, 'build': rewind.build_status()}
        except Exception as e:
            error(f'[API] build_rewind error: {e}')
            return {'success': False, 'error': str(e)}

    def get_rewind_build_status(self):
        return {'success': True, 'build': rewind.build_status()}

    def _queue_stats_backfill(self, root_real: str, kestrel_dir: str) -> None:
        """Summarise a just-opened folder if its stats entry is missing or stale.

        Skipped while the folder is being analyzed or upgraded: the CSV is being
        rewritten then, and the next stats refresh picks up the finished file.
        """
        try:
            from queue_manager import _queue_manager
            if _queue_manager.has_running_writer(root_real) or self._running_upgrade_job(kestrel_dir):
                return
            photo_stats.collect_folder_async(root_real, kestrel_dir)
        except Exception as e:  # stats must never break opening a folder
            error(f'[API] stats backfill error: {e}')

    def save_stats_card(self, data_url, name=None):
        """Ask where to save a share card PNG the frontend drew, then write it."""
        try:
            data = _png_bytes(data_url)
            if data is None:
                return {'success': False, 'error': 'Not a PNG image'}
            default = name if isinstance(name, str) and _CARD_NAME.fullmatch(name) else 'kestrel-stats.png'
            path = self._pywebview_save_dialog(default)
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

    def save_rewind_cards(self, data_urls, year):
        """Save every Rewind card into one folder the user picks."""
        try:
            if not isinstance(data_urls, list) or not 0 < len(data_urls) <= 12:
                return {'success': False, 'error': 'No images'}
            if not isinstance(year, str) or not re.fullmatch(r'\d{4}', year):
                return {'success': False, 'error': 'Invalid year'}
            images = [_png_bytes(u) for u in data_urls]
            if any(b is None for b in images):
                return {'success': False, 'error': 'Not a PNG image'}
            folders = self._pywebview_folder_dialog(allow_multiple=False)
            folder = folders[0] if folders else ''
            if not folder or not os.path.isdir(folder):
                return {'success': False, 'cancelled': True}
            from kestrel_analyzer.atomic_io import write_bytes_atomic
            for i, data in enumerate(images, start=1):
                write_bytes_atomic(os.path.join(folder, f'kestrel-rewind-{year}-{i}.png'), data)
            info(f'[API] {len(images)} rewind cards saved')
            return {'success': True, 'count': len(images)}
        except Exception as e:
            error(f'[API] save_rewind_cards error: {e}')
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
