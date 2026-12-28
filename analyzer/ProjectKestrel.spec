# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.hooks import collect_submodules

# Bake the distribution channel into the bundle (read at runtime by
# dist_channel.py). The Windows installer / Microsoft Store bundle is the
# 'direct' channel; CI may override via KESTREL_DIST_CHANNEL.
_dist_channel = os.environ.get('KESTREL_DIST_CHANNEL', 'direct').strip().lower()
if _dist_channel not in ('direct', 'appstore'):
    _dist_channel = 'direct'
with open('dist_channel.txt', 'w', encoding='utf-8') as _dcf:
    _dcf.write(_dist_channel)
print(f'[spec] dist_channel = {_dist_channel}')

# models/ includes MegaDetector + SAM-HQ ONNX (models/speciesnet/), the BioCLIP 2 species head,
# gate and wildlife labels (models/bioclip/, ~330 MB), SigLIP 2 for smart search and the head /
# occlusion probes (models/siglip/, ~359 MB) and the quality model (models/quality/).
datas = [('models', 'models'), ('kestrel_telemetry.py', '.'), ('build_attestation.py', '.'), ('folder_inspector.py', '.'), ('cli.py', '.'), ('VERSION.txt', '.'), ('VERSION_NUMBER.txt', '.'), ('kestrel_analyzer', 'kestrel_analyzer'), ('visualizer.html', '.'), ('css', 'css'), ('js', 'js'), ('csv_parser.js', '.'), ('logo.png', '.'), ('perch-logo.png', '.'), ('whatsnew-bird.jpg', '.'), ('logo.ico', '.'), ('sample_sets', 'sample_sets'), ('settings_utils.py', '.'), ('editor_launch.py', '.'), ('queue_manager.py', '.'), ('live_preview.py', '.'), ('api_bridge.py', '.'), ('settings_bridge.py', '.'), ('ui_language.py', '.'), ('i18n', 'i18n'), ('bird_catalog_bridge.py', '.'), ('favorites_bridge.py', '.'), ('perch_sync.py', '.'), ('analysis_options.py', '.'), ('advanced_diagnostics.py', '.'), ('diagnostics_bridge.py', '.'), ('gpu_crash_watch.py', '.'), ('editor_bridge.py', '.'), ('video_bridge.py', '.'), ('video_library.py', '.'), ('media_server.py', '.'), ('cull_session.py', '.'), ('photo_stats.py', '.'), ('stats_bridge.py', '.'), ('stats_sync.py', '.'), ('rewind.py', '.'), ('local_server.py', '.'), ('mac_sandbox.py', '.'), ('dist_channel.py', '.'), ('dist_channel.txt', '.')]

# CI generates build_attestation.json with the HMAC attestation for official builds.
# Source builds and dev workflows skip generation, in which case the bundle just
# doesn't include the file and the client falls back to the legacy auth header.
if os.path.exists('build_attestation.json'):
    datas.append(('build_attestation.json', '.'))
    print('[spec] Including build_attestation.json (official build).')
else:
    print('[spec] No build_attestation.json present (source/dev build).')

binaries = []
hiddenimports = ['pywebview','PIL','exifread','settings_utils','editor_launch','queue_manager','live_preview','api_bridge', 'settings_bridge', 'ui_language', 'bird_catalog_bridge', 'favorites_bridge', 'perch_sync', 'analysis_options', 'advanced_diagnostics', 'diagnostics_bridge', 'gpu_crash_watch', 'editor_bridge', 'video_bridge', 'video_library', 'media_server', 'cull_session', 'photo_stats', 'stats_bridge', 'stats_sync', 'rewind', 'local_server','build_attestation','mac_sandbox','dist_channel']
binaries += collect_dynamic_libs('onnxruntime')
tmp_ret = collect_all('msvc-runtime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
# pyexiv2 bundles the exiv2 C++ library as a native extension inside the wheel
# (used to embed XMP into JPEG originals). collect_all pulls in the compiled
# module and its bundled shared libs so the frozen app can import it.
tmp_ret = collect_all('pyexiv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
# Windows ML (opt-in enhanced GPU mode, ml/enhanced_gpu.py): the winui3 extension modules and the
# Windows App SDK bootstrap DLL come from the wasdk-* wheels. Optional -- a build without them
# (e.g. onnxruntime-directml installed) just has no enhanced GPU mode.
try:
    tmp_ret = collect_all('winui3')
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
    hiddenimports += collect_submodules('winrt')
except Exception as _e:
    print(f'[spec] Windows ML packages not bundled: {_e}')
# optree removed: was a transitive dependency of torch via speciesnet (now eliminated)


a = Analysis(
    ['visualizer.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['runtime_hook.py'],
    # mac_sandbox lazily imports Foundation/AppKit (macOS only). Excluding them
    # on Windows silences the benign "missing module" PyInstaller warnings; the
    # code path is never reached off-mac.
    excludes=['Foundation', 'AppKit'],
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
    upx=True,
    console=False,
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
    upx=True,
    upx_exclude=[],
    name='ProjectKestrel',
)
