"""The start URL of the UI window, carrying the chosen display languages.

pywebview runs in private mode, so the page's localStorage is empty on every
launch and the settings only reach it after the bridge hydrates them. The
interface language has to be known before the first paint, so it travels in
the URL instead (``?lang=de&birds=same``); ``js/i18n.js`` reads it there.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from settings_utils import load_persisted_settings, warn

_CODE_RE = re.compile(r'[a-z]{2}(-[a-z]{2})?')


def _choice(settings: dict, key: str, default: str) -> str:
    value = str(settings.get(key) or default).strip().lower()
    return value if value == default or _CODE_RE.fullmatch(value) else default


def language_query(settings: dict) -> str:
    """``lang=…&birds=…`` for the saved settings, with safe defaults."""
    return urlencode({
        'lang': _choice(settings, 'language', 'auto'),
        'birds': _choice(settings, 'bird_name_language', 'same'),
    })


def start_url(host: str, port: int) -> str:
    """The UI window's URL. Unreadable settings give the default languages."""
    try:
        settings = load_persisted_settings()
    except Exception as e:  # boundary: a settings problem must never block startup
        warn(f'[ui_language] using default languages: {e}')
        settings = {}
    return f'http://{host}:{port}/?{language_query(settings)}'
