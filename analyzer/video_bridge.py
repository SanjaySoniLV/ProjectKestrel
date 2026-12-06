"""Video methods of the JS bridge: list a folder's videos, stream one, favorite one.

``api_bridge.Api`` inherits ``VideoBridgeMixin``. Every method resolves the
folder with the Api's root-jail helpers and accepts only a plain file name
with a video extension, so a request can never reach outside the folder or
name a photo. Videos are read-only: the only write is the favorites store in
``.kestrel/`` (``video_library``).
"""
from __future__ import annotations

import os

import media_server
import video_library
from settings_utils import error


class VideoBridgeMixin:
    """Show the videos that sit beside a folder's photos."""

    def _video_target(self, folder_path: str, filename: str, context: str):
        """(root, kestrel_dir, video_path, error) for one video in a folder."""
        root, kestrel_dir, _, err = self._resolve_folder_root_and_kestrel(folder_path, context=context)
        if err:
            return '', '', '', err
        name = self._sanitize_plain_filename(str(filename or ''), context)
        if not name or not video_library.is_video_name(name):
            self._log_security_reject(context, 'Not a video file name', filename=filename)
            return '', '', '', 'Not a video'
        path = os.path.realpath(os.path.join(root, name))
        if not self._is_within_root(path, root) or not os.path.isfile(path):
            return '', '', '', 'Video not found'
        return root, kestrel_dir, path, ''

    def list_folder_videos(self, folder_path: str):
        """Videos directly in an analyzed folder, with capture times and favorites."""
        try:
            root, kestrel_dir, _, err = self._resolve_folder_root_and_kestrel(
                folder_path, context='list_folder_videos')
            if err:
                return {'success': False, 'error': err, 'videos': []}
            return {'success': True, 'videos': video_library.list_videos(root, kestrel_dir)}
        except Exception as e:
            error(f'[API] list_folder_videos error: {e}')
            return {'success': False, 'error': str(e), 'videos': []}

    def video_stream_url(self, folder_path: str, filename: str):
        """A ``/media/<token>`` URL the page's ``<video>`` element can play."""
        try:
            _, _, path, err = self._video_target(folder_path, filename, 'video_stream_url')
            if err:
                return {'success': False, 'error': err}
            mime = video_library.mime_for(path)
            return {'success': True, 'url': media_server.register(path, mime), 'mime': mime}
        except Exception as e:
            error(f'[API] video_stream_url error: {e}')
            return {'success': False, 'error': str(e)}

    def set_video_favorite(self, folder_path: str, filename: str, favorite: bool):
        """Favorite a video. Recorded in ``.kestrel/``; the video is not touched."""
        try:
            _, kestrel_dir, path, err = self._video_target(folder_path, filename, 'set_video_favorite')
            if err:
                return {'success': False, 'error': err}
            if not os.path.isdir(kestrel_dir):
                return {'success': False, 'error': 'Folder has not been analyzed'}
            video_library.set_favorite(kestrel_dir, os.path.basename(path), bool(favorite))
            return {'success': True, 'favorite': bool(favorite)}
        except Exception as e:
            error(f'[API] set_video_favorite error: {e}')
            return {'success': False, 'error': str(e)}

    def open_video_in_player(self, folder_path: str, filename: str):
        """Open a video in the system's default video app (for formats the
        window cannot play). Goes through the same launcher as photos."""
        try:
            root, _, path, err = self._video_target(folder_path, filename, 'open_video_in_player')
            if err:
                return {'success': False, 'error': err}
            self._launch_in_editor([path], root, 'system')
            return {'success': True}
        except Exception as e:
            error(f'[API] open_video_in_player error: {e}')
            return {'success': False, 'error': str(e)}
