"""Find and load the optional compiled libraries in kestrel_analyzer/native/.

tools/build_native.py writes them there. Callers must work without them.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable
from pathlib import Path


def file_name(name: str) -> str:
    base = f"kestrel_{name}"
    return {"win32": f"{base}.dll", "darwin": f"lib{base}.dylib"}.get(sys.platform, f"lib{base}.so")


def path(name: str) -> Path:
    return Path(__file__).resolve().parent / "native" / file_name(name)


class NativeLibrary:
    """One library, loaded on first use. ``get()`` returns ``None`` if it cannot be used."""

    def __init__(self, name: str, declare: Callable[[ctypes.CDLL], None]):
        self._name = name
        self._declare = declare
        self._lock = threading.Lock()
        self._attempted = False
        self._library: ctypes.CDLL | None = None

    def get(self) -> ctypes.CDLL | None:
        with self._lock:
            if not self._attempted:
                self._attempted = True
                file = path(self._name)
                if file.is_file():
                    try:
                        library = ctypes.CDLL(str(file))
                        self._declare(library)
                        self._library = library
                    except (OSError, AttributeError) as exc:
                        print(f"[native] {file.name} not usable, using rawpy: {exc}", file=sys.stderr)
            return self._library
