# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.hooks import collect_all
# tree is already imported by pyinstaller runtime environment.

# Bake the distribution channel into the bundle (read at runtime by
# dist_channel.py). The notarized Developer ID DMG is the 'direct' channel;
# CI may override via KESTREL_DIST_CHANNEL.
_dist_channel = os.environ.get('KESTREL_DIST_CHANNEL', 'direct').strip().lower()
if _dist_channel not in ('direct', 'appstore'):
    _dist_channel = 'direct'
with open('dist_channel.txt', 'w', encoding='utf-8') as _dcf:
    _dcf.write(_dist_channel)
print(f'[spec] dist_channel = {_dist_channel}')


# See if sample_sets exists
print(os.listdir("sample_sets"))
# Build datas list with proper sample_sets bundling using Tree()
# models/ includes MegaDetector + SAM-HQ ONNX (models/speciesnet/), the BioCLIP 2 species head,
# gate and wildlife labels (models/bioclip/, ~330 MB), SigLIP 2 for smart search and the head /
# occlusion probes (models/siglip/, ~359 MB) and the quality model (models/quality/).
datas = [('models', 'models'), ('kestrel_telemetry.py', '.'), ('build_attestation.py', '.'), ('folder_inspector.py', '.'), ('cli.py', '.'), ('VERSION.txt', '.'), ('VERSION_NUMBER.txt', '.'), ('kestrel_analyzer', 'kestrel_analyzer'), ('visualizer.html', '.'), ('css', 'css'), ('js', 'js'), ('csv_parser.js', '.'), ('logo.png', '.'), ('perch-logo.png', '.'), ('whatsnew-bird.jpg', '.'), ('logo.ico', '.'), ('settings_utils.py', '.'), ('editor_launch.py', '.'), ('queue_manager.py', '.'), ('api_bridge.py', '.'), ('settings_bridge.py', '.'), ('ui_language.py', '.'), ('i18n', 'i18n'), ('bird_catalog_bridge.py', '.'), ('favorites_bridge.py', '.'), ('analysis_options.py', '.'), ('advanced_diagnostics.py', '.'), ('diagnostics_bridge.py', '.'), ('editor_bridge.py', '.'), ('video_bridge.py', '.'), ('video_library.py', '.'), ('media_server.py', '.'), ('cull_session.py', '.'), ('photo_stats.py', '.'), ('stats_bridge.py', '.'), ('stats_sync.py', '.'), ('rewind.py', '.'), ('local_server.py', '.'), ('mac_sandbox.py', '.'), ('mac_oauth.py', '.'), ('dist_channel.py', '.'), ('dist_channel.txt', '.')]

# Optional direct Mac build. Keep the stock graphs for CPU selection and recovery.
_apple_models = os.environ.get('KESTREL_APPLE_MODELS_DIR')
if _apple_models:
    _graphs = ['sam-encoder.onnx', 'fp16.onnx']
    # Phase 4 models and decoder marker are opt-in additions to a Phase 3 build.
    for _extra in ('quality.onnx', 'siglip.onnx'):
        if os.path.isfile(os.path.join(_apple_models, _extra)):
            _graphs.append(_extra)
    _parallel = os.path.join(_apple_models, 'parallel-sam.enabled')
    if os.path.isfile(_parallel):
        datas.append((_parallel, 'models/apple'))
    for _graph in _graphs:
        _source = os.path.join(_apple_models, _graph)
        if os.path.getsize(_source) < 100_000:
            raise ValueError(f'Invalid Apple graph: {_source}')
        datas.append((_source, 'models/apple'))

# CI generates build_attestation.json with the HMAC attestation for official builds.
# Source builds and dev workflows skip generation, in which case the bundle just
# doesn't include the file and the client falls back to the legacy auth header.
if os.path.exists('build_attestation.json'):
    datas.append(('build_attestation.json', '.'))
    print('[spec] Including build_attestation.json (official build).')
else:
    print('[spec] No build_attestation.json present (source/dev build).')

# Add sample_sets using Tree() - convert 3-element tuples to 2-element format for datas
sample_sets_tree = Tree('sample_sets', prefix='sample_sets')
datas += [(item[0], item[1]) for item in sample_sets_tree]  # Only use first 2 elements of each tuple
binaries = []
hiddenimports = ['pywebview', 'certifi','PIL','exifread','settings_utils','editor_launch','queue_manager','api_bridge', 'settings_bridge', 'ui_language', 'bird_catalog_bridge', 'favorites_bridge', 'analysis_options', 'advanced_diagnostics', 'diagnostics_bridge', 'editor_bridge', 'video_bridge', 'video_library', 'media_server', 'cull_session', 'photo_stats', 'stats_bridge', 'stats_sync', 'rewind', 'local_server','build_attestation','mac_sandbox','mac_oauth','dist_channel']
binaries += collect_dynamic_libs('onnxruntime')
tmp_ret = collect_all('msvc-runtime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
# pyexiv2 bundles the exiv2 C++ library as a native extension inside the wheel
# (used to embed XMP into JPEG originals). collect_all pulls in the compiled
# module and its bundled shared libs so the frozen app can import it.
tmp_ret = collect_all('pyexiv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
# optree removed: was a transitive dependency of torch via speciesnet (now eliminated)

# After your datas definition, add:
print("=== Verifying source files exist ===")
for src, dst in datas:
    exists = os.path.exists(src)
    print(f"  {src} -> {dst} | exists: {exists}")
    if os.path.isdir(src):
        contents = os.listdir(src)
        print(f"    contents: {contents}")


a = Analysis(
    ['visualizer.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['runtime_hook.py'],
    # AuthenticationServices is excluded so the direct-download DMG keeps the
    # proven loopback sign-in flow. mac_oauth.py is still bundled (its import of
    # AuthenticationServices is guarded), so it simply reports "unavailable" and
    # oauth_client falls back to loopback. Only the App Store spec ships the
    # ASWebAuthenticationSession transport (see requirements-macos.txt).
    # StoreKit is excluded for the same reason: it exists only to read the App
    # Store storefront, which a direct-download build has no notion of.
    # api_bridge.get_support_url() short-circuits on dist_channel before ever
    # reaching it, so the DMG always gets the full /support-me page.
    excludes=['AuthenticationServices', 'StoreKit'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ProjectKestrel',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon='../assets/logo.ico',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='ProjectKestrel',
    icon='../assets/logo.ico',
)

# Apple Silicon builds bundle onnxruntime 1.28 (requirements-macos.txt), whose
# wheel is built for macOS 14.0. Say so in Info.plist so older macOS refuses to
# open the app cleanly instead of failing to load the library. The Intel build
# keeps onnxruntime 1.23.2 and no minimum.
import platform as _platform
# macOS shows these strings the first time Kestrel reads a protected location.
# Without them the prompt gives no reason, and one "Don't Allow" then silently
# hides every photo in that location.
_FOLDER_PROMPT = 'Project Kestrel reads the photos in folders you choose so it can analyze and show them.'
_info_plist = {
    'NSDesktopFolderUsageDescription': _FOLDER_PROMPT,
    'NSDocumentsFolderUsageDescription': _FOLDER_PROMPT,
    'NSDownloadsFolderUsageDescription': _FOLDER_PROMPT,
    'NSRemovableVolumesUsageDescription': 'Project Kestrel reads the photos on memory cards and external drives you choose.',
    'NSNetworkVolumesUsageDescription': 'Project Kestrel reads the photos on network drives you choose.',
}
if _platform.machine() == 'arm64':
    _info_plist['LSMinimumSystemVersion'] = '14.0'

app = BUNDLE(
    coll,
    name='Project Kestrel.app',
    icon='../assets/logo.ico',
    bundle_identifier='org.ProjectKestrel',
    info_plist=_info_plist,
)
