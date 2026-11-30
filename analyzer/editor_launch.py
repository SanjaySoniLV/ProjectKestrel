"""Editor launching logic for Project Kestrel.

Handles opening original photo files in various editors across Windows, macOS, and Linux.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import sys

from settings_utils import load_persisted_settings, debug, info, warn

# macOS App Sandbox helper (import-safe no-op everywhere else). Under the
# sandbox we cannot Popen /usr/bin/open or third-party editor binaries; opening
# files in other apps must go through NSWorkspace (LaunchServices-brokered).
try:
    import mac_sandbox as _mac_sandbox
except ImportError:
    try:
        from analyzer import mac_sandbox as _mac_sandbox
    except ImportError:
        _mac_sandbox = None


def _sandboxed() -> bool:
    return _mac_sandbox is not None and _mac_sandbox.is_sandboxed()


# Cache for discovered darktable executable on Windows
_DARKTABLE_EXE = None


def _validate_custom_editor_path(raw: str) -> str | None:
    """Return a canonicalised ``customEditorPath`` or ``None`` if unsafe.

    Minimum hardening for a user-configured editor binary. The feature is intentionally retained,
    with its inherent "execute whatever the user configured" risk documented,
    but we close the most obvious foot-guns:

      * Reject empty / non-string values.
      * Reject any control character (incl. newline, NUL) — no shell is
        spawned via ``Popen([...])``, but these still confuse logs and have
        historically been used as argument-splitting delimiters on some
        shells.
      * Require an absolute path.
      * Reject UNC paths (``\\\\server\\share\\evil.exe``) and forward-slash
        UNC equivalents on Windows — those exfiltrate to arbitrary SMB
        shares via authentication-on-attempt.
      * Require the target to actually exist as a regular file on disk.
        On macOS we additionally allow ``.app`` bundles (which are
        directories). Directories anywhere else are rejected.

    If the path is acceptable, returns ``os.path.realpath(expanded)`` so any
    symlink games are resolved once, up front.
    """
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    for ch in candidate:
        o = ord(ch)
        if o < 0x20 or o == 0x7F:
            warn('[security] customEditorPath contains control characters; rejecting.')
            return None
    # UNC paths — drive-by NTLM relay risk.
    if sys.platform.startswith('win'):
        if candidate.startswith('\\\\') or candidate.startswith('//'):
            warn(f'[security] customEditorPath rejected (UNC not allowed): {candidate!r}')
            return None
    expanded = os.path.expanduser(candidate)
    if not os.path.isabs(expanded):
        warn(f'[security] customEditorPath rejected (must be absolute): {candidate!r}')
        return None
    try:
        resolved = os.path.realpath(expanded)
    except (OSError, ValueError):
        warn(f'[security] customEditorPath could not be resolved: {candidate!r}')
        return None
    if not os.path.exists(resolved):
        warn(f'[security] customEditorPath does not exist: {resolved!r}')
        return None
    if os.path.isdir(resolved):
        # macOS ``.app`` bundles are directories and are valid targets for
        # ``open -a``. Everywhere else, a directory target is almost always
        # a misconfiguration or an attempt to hand a bogus value to Popen.
        if sys.platform == 'darwin' and resolved.endswith('.app'):
            return resolved
        warn(f'[security] customEditorPath rejected (is a directory): {resolved!r}')
        return None
    if not os.path.isfile(resolved):
        warn(f'[security] customEditorPath is neither file nor .app bundle: {resolved!r}')
        return None
    return resolved


def _find_darktable_exe() -> str:
    """Best-effort discovery of darktable.exe on Windows.

    Many installs place darktable in one of:
      C:\\Program Files\\darktable\\bin\\darktable.exe
      C:\\Program Files\\darktable\\darktable.exe
      C:\\Program Files (x86)\\darktable\\bin\\darktable.exe
    We also scan PATH entries. Falls back to 'darktable.exe'.
    """
    global _DARKTABLE_EXE
    if _DARKTABLE_EXE and os.path.exists(_DARKTABLE_EXE):
        return _DARKTABLE_EXE
    candidates = [
        os.path.join(os.environ.get('ProgramFiles', ''), 'darktable', 'bin', 'darktable.exe'),
        os.path.join(os.environ.get('ProgramFiles', ''), 'darktable', 'darktable.exe'),
        os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'darktable', 'bin', 'darktable.exe'),
    ]
    # Add PATH search
    for p in os.environ.get('PATH', '').split(os.pathsep):
        if not p:
            continue
        exe = os.path.join(p, 'darktable.exe')
        candidates.append(exe)
    for exe in candidates:
        if exe and os.path.exists(exe):
            _DARKTABLE_EXE = exe
            return exe
    return 'darktable.exe'


def _find_on1_exes() -> list[str]:
    """Candidate ON1 Photo RAW executables on Windows, newest release first.

    ON1 installs each yearly release side by side with the year in both the
    folder and the executable name, e.g.
    ``C:\\Program Files\\ON1\\ON1 Photo RAW 2026\\ON1 Photo RAW 2026.exe``
    (the MAX edition uses the same layout). A fixed list of paths missed every
    install, so this globs for any year and falls back to the unversioned
    layout.
    """
    found: list[str] = []
    for env in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)'):
        base = os.environ.get(env, '')
        if not base:
            continue
        pattern = os.path.join(glob.escape(base), 'ON1', 'ON1 Photo RAW*', 'ON1 Photo RAW*.exe')
        try:
            found.extend(
                exe for exe in glob.glob(pattern)
                if 'unins' not in os.path.basename(exe).lower()
            )
        except Exception:
            continue

    def _year(p: str) -> int:
        m = re.search(r'(\d{4})', os.path.basename(os.path.dirname(p)))
        return int(m.group(1)) if m else 0

    # Newest year first; de-duplicate while keeping order (ProgramFiles and
    # ProgramW6432 usually point at the same folder).
    ordered: list[str] = []
    seen: set[str] = set()
    for exe in sorted(found, key=lambda p: (_year(p), p), reverse=True):
        key = os.path.normcase(os.path.abspath(exe))
        if key not in seen:
            seen.add(key)
            ordered.append(exe)
    ordered.append(os.path.join(os.environ.get('ProgramFiles', ''), 'ON1', 'ON1 Photo RAW', 'ON1 Photo RAW.exe'))
    return ordered


def launch(path: str, editor: str):
    """Open one photo in ``editor``."""
    launch_many([path], editor)


def launch_many(paths: list[str], editor: str):
    """Open several photos in ``editor`` with one launch where the editor allows it.

    Editors that take file arguments get every path in a single command, so a
    single-instance editor such as darktable imports them together instead of a
    second copy failing on its locked library. Openers that take one file
    (Windows' default handler, xdg-open, the macOS sandbox) are called per file.
    """
    paths = [os.path.abspath(p) for p in paths]
    if not paths:
        return
    debug(f"[LAUNCH] requested {len(paths)} path(s) first={paths[0]!r} editor={editor!r} platform={sys.platform}")
    for path in paths:
        if not os.path.exists(path):
            warn(f"[LAUNCH] path does not exist: {path}")
            raise FileNotFoundError(path)

    # Custom editor: load path from settings and validate before exec.
    # We can't prove the user-chosen binary is benign, but we can refuse the
    # obviously-dangerous cases (UNC, non-existent, control chars, relative
    # paths).
    if editor == 'custom':
        settings = load_persisted_settings()
        raw_custom = settings.get('customEditorPath')
        custom_exe = _validate_custom_editor_path(raw_custom) if raw_custom else None
        if custom_exe:
            # Audit log every custom-editor launch so the trail is obvious if
            # something goes sideways.
            info(f'[editor] launching custom editor: exe={custom_exe!r} targets={paths!r}')
            try:
                if sys.platform == 'darwin' and _sandboxed() and custom_exe.endswith('.app'):
                    # Sandbox: open the files with the user-chosen .app via
                    # NSWorkspace; the .app was bookmarked when picked.
                    if all(_mac_sandbox.open_in_app_at_path(p, custom_exe) for p in paths):
                        return
                    warn(f'[editor] sandbox NSWorkspace open failed for {custom_exe!r}; falling back')
                elif sys.platform == 'darwin' and custom_exe.endswith('.app'):
                    subprocess.Popen(['open', '-a', custom_exe, *paths]); return
                else:
                    subprocess.Popen([custom_exe, *paths]); return
            except Exception as e:
                warn(f'Custom editor launch failed ({custom_exe}): {e}, falling back to system default')
        else:
            if raw_custom:
                warn('[security] customEditorPath failed validation; falling back to system default.')
        editor = 'system'

    # Editor name -> (Windows exe candidates, macOS app name, Linux commands)
    _EDITOR_REGISTRY = {
        'darktable': {
            'win_find': lambda: [_find_darktable_exe()],
            'mac_app': 'darktable',
            'linux': [['flatpak', 'run', 'org.darktable.Darktable'], ['darktable']],
        },
        'lightroom': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Adobe Lightroom Classic', 'Lightroom.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Lightroom', 'Lightroom.exe'),
                'Lightroom.exe',
            ],
            'mac_app': 'Adobe Lightroom Classic',
            'linux': [['lightroom']],
        },
        'photoshop': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Adobe Photoshop 2025', 'Photoshop.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Adobe Photoshop 2024', 'Photoshop.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Adobe Photoshop 2023', 'Photoshop.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Adobe', 'Adobe Photoshop CC 2022', 'Photoshop.exe'),
                'Photoshop.exe',
            ],
            'mac_app': 'Adobe Photoshop 2025',
            'mac_app_fallbacks': ['Adobe Photoshop 2024', 'Adobe Photoshop 2023', 'Adobe Photoshop'],
            'linux': [],
        },
        'capture_one': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Capture One', 'CaptureOne.exe'),
                'CaptureOne.exe',
            ],
            'mac_app': 'Capture One',
            'linux': [],
        },
        'affinity': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Affinity', 'Photo 2', 'Photo.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Affinity', 'Photo', 'Photo.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Affinity Photo 2', 'Photo.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Affinity Photo', 'Photo.exe'),
            ],
            'mac_app': 'Affinity Photo 2',
            'mac_app_fallbacks': ['Affinity Photo'],
            'linux': [],
        },
        'gimp': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'GIMP 2', 'bin', 'gimp-2.10.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'GIMP 2', 'bin', 'gimp.exe'),
                'gimp.exe',
            ],
            'mac_app': 'GIMP',
            'linux': [['flatpak', 'run', 'org.gimp.GIMP'], ['gimp']],
        },
        'rawtherapee': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'RawTherapee', 'rawtherapee.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'RawTherapee', '5.9', 'rawtherapee.exe'),
                'rawtherapee.exe',
            ],
            'mac_app': 'RawTherapee',
            'linux': [['flatpak', 'run', 'com.rawtherapee.RawTherapee'], ['rawtherapee']],
        },
        'luminar': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Skylum', 'Luminar Neo', 'Luminar Neo.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Luminar Neo', 'Luminar Neo.exe'),
            ],
            'mac_app': 'Luminar Neo',
            'mac_app_fallbacks': ['Luminar AI', 'Luminar 4'],
            'linux': [],
        },
        'dxo': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'DxO', 'DxO PhotoLab 7', 'DxO.PhotoLab.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'DxO', 'DxO PhotoLab 6', 'DxO.PhotoLab.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'DxO', 'DxO PhotoLab', 'DxO.PhotoLab.exe'),
            ],
            'mac_app': 'DxO PhotoLab 7',
            'mac_app_fallbacks': ['DxO PhotoLab 6', 'DxO PhotoLab'],
            'linux': [],
        },
        'on1': {
            'win_find': _find_on1_exes,
            'mac_app': 'ON1 Photo RAW 2024',
            'mac_app_fallbacks': ['ON1 Photo RAW'],
            'linux': [],
        },
        'acdsee': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'ACD Systems', 'ACDSee Photo Studio Ultimate 2024', 'ACDSee.exe'),
                os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'ACD Systems', 'ACDSee', 'ACDSee.exe'),
                'ACDSee.exe',
            ],
            'mac_app': None,
            'linux': [],
        },
        'paintshop': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'Corel', 'Corel PaintShop Pro 2024', 'Corel PaintShop Pro.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'Corel', 'Corel PaintShop Pro', 'Corel PaintShop Pro.exe'),
            ],
            'mac_app': None,
            'linux': [],
        },
        'faststone': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'FastStone Image Viewer', 'FSViewer.exe'),
                os.path.join(os.environ.get('ProgramFiles', ''), 'FastStone Image Viewer', 'FSViewer.exe'),
                'FSViewer.exe',
            ],
            'mac_app': None,
            'linux': [],
        },
        'xnview': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'XnViewMP', 'xnviewmp.exe'),
                os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'XnViewMP', 'xnviewmp.exe'),
                'xnviewmp.exe',
            ],
            'mac_app': 'XnViewMP',
            'linux': [['xnviewmp']],
        },
        'irfanview': {
            'win_candidates': [
                os.path.join(os.environ.get('ProgramFiles', ''), 'IrfanView', 'i_view64.exe'),
                os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'IrfanView', 'i_view32.exe'),
                'i_view64.exe',
            ],
            'mac_app': None,
            'linux': [],
        },
    }

    entry = _EDITOR_REGISTRY.get(editor)

    # Windows
    if sys.platform.startswith('win'):
        if entry:
            # Special finder for darktable
            if 'win_find' in entry:
                candidates = entry['win_find']()
            else:
                candidates = entry.get('win_candidates', [])
            for exe in candidates:
                if exe and os.path.exists(exe):
                    try:
                        subprocess.Popen([exe, *paths]); return
                    except Exception:
                        continue
            warn(f'{editor} not found on Windows, falling back to system default')
        for path in paths:
            os.startfile(path)  # type: ignore[attr-defined]
        return

    # macOS
    if sys.platform == 'darwin':
        if entry:
            apps_to_try = []
            if entry.get('mac_app'):
                apps_to_try.append(entry['mac_app'])
            apps_to_try.extend(entry.get('mac_app_fallbacks', []))
            # Sandbox: locate the .app by display name and open via NSWorkspace
            # (LaunchServices-brokered); subprocess 'open -a' is unavailable.
            if _sandboxed():
                for app_name in apps_to_try:
                    try:
                        if all(_mac_sandbox.open_in_app_named(p, app_name) for p in paths):
                            debug(f"[LAUNCH] macOS sandbox: opened with {app_name!r}")
                            return
                    except Exception as e:
                        debug(f"[LAUNCH] macOS sandbox {app_name} open failed: {e}")
                # Fall through to system-default NSWorkspace open below.
            else:
                for app_name in apps_to_try:
                    try:
                        cmd = ['open', '-a', app_name, *paths]
                        debug(f"[LAUNCH] macOS: running: {cmd}")
                        subprocess.Popen(cmd)
                        return
                    except Exception as e:
                        debug(f"[LAUNCH] macOS {app_name} launch failed: {e}")
            if not apps_to_try:
                warn(f'{editor} not available on macOS, falling back to system default')

        # Sandbox system-default: NSWorkspace open / reveal (no subprocess).
        if _sandboxed():
            for path in paths:
                try:
                    if _mac_sandbox.open_default(path):
                        continue
                except Exception as e:
                    debug(f"[LAUNCH] macOS sandbox open_default raised: {e}")
                try:
                    _mac_sandbox.reveal_in_finder(path)
                except Exception as e:
                    debug(f"[LAUNCH] macOS sandbox reveal raised: {e}")
            return

        # System default: try a couple of strategies and log results
        try:
            cmd = ['open', *paths]
            debug(f"[LAUNCH] macOS: trying system open: {cmd}")
            p = subprocess.run(cmd, check=False)
            debug(f"[LAUNCH] macOS: open returned code {p.returncode}")
            if p.returncode == 0:
                return
        except Exception as e:
            debug(f"[LAUNCH] macOS: open() raised: {e}")

        # Never fall back to ``osascript``: interpolating ``path`` into an
        # AppleScript string lets a filename containing a double quote inject
        # arbitrary AppleScript, which can ``do shell script``. ``open path``
        # above is the macOS launcher; the only fallback is Finder reveal,
        # which is argv-safe because ``path`` is a distinct argv element.

        # Last resort: reveal in Finder
        try:
            cmd = ['open', '-R', *paths]
            debug(f"[LAUNCH] macOS: fallback reveal: {cmd}")
            subprocess.Popen(cmd)
            return
        except Exception as e:
            debug(f"[LAUNCH] macOS: reveal fallback failed: {e}")
        return

    # Linux / other
    if entry:
        for cmd_args in entry.get('linux', []):
            try:
                subprocess.Popen(cmd_args + paths); return
            except FileNotFoundError:
                continue
    for path in paths:
        subprocess.Popen(['xdg-open', path])
