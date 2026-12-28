# Project Kestrel - Development & Packaging Guide

## Architecture

Kestrel is a single desktop application: a pywebview shell wrapping a vanilla
JS/HTML/CSS UI, with a Python backend that exposes an `Api` class to JS via the
pywebview bridge. There is no PyQt GUI, no separate visualizer server, no SPA
framework.

```
ProjectKestrel/
├── analyzer/                        # Single unified app
│   ├── visualizer.py                # App entry: pywebview window + local-only HTTP server
│   ├── api_bridge.py                # `Api` class — every JS↔Python call lands here
│   ├── settings_bridge.py           # Settings + enhanced-GPU bridge methods (mixins on `Api`)
│   ├── bird_catalog_bridge.py       # Bird catalogue bridge methods (mixin on `Api`)
│   ├── queue_manager.py             # Sequential folder-analysis queue worker
│   ├── settings_utils.py            # Atomic settings.json I/O + schema validation
│   ├── cli.py                       # Headless CLI entry
│   ├── visualizer.html              # Main window markup (all dialogs inline, no style="")
│   ├── js/                          # ~50 vanilla-JS modules (classic scripts; load order
│   │                                #   is the <script> list at the end of visualizer.html)
│   ├── css/                         # Stylesheets; design tokens in css/base.css,
│   │                                #   dialogs on css/dialogs/kdlg.css
│   ├── cull_session.py              # Culling-pass history + undo, Cull mode session, Revert / Reset
│   ├── metadata_writer.py           # XMP sidecar writer
│   ├── editor_launch.py             # Open photos in external editors
│   ├── editor_bridge.py             # Editor-launch bridge methods (mixin on `Api`)
│   ├── video_bridge.py              # Timeline video bridge methods (mixin on `Api`)
│   ├── video_library.py             # Find and date a folder's videos; video favorites store
│   ├── media_server.py              # Read-only /media/<token> streaming for timeline videos
│   ├── folder_inspector.py          # Lightweight folder probing (no ML)
│   ├── shutdown_watch.py            # OS-shutdown / logoff detection
│   ├── kestrel_telemetry.py         # Cloudflare Worker API client (failsafe)
│   ├── runtime_hook.py              # PyInstaller runtime hook (Windows DLL search)
│   ├── ProjectKestrel.spec          # PyInstaller spec (Windows)
│   ├── ProjectKestrel-macos.spec    # PyInstaller spec (macOS, direct download)
│   ├── ProjectKestrel-macos-appstore.spec  # PyInstaller spec (sandboxed Mac App Store)
│   ├── native/                      # C++ source of the RAW libraries, LibRaw patches
│   ├── sample_sets/                 # Sample bird-photo sets shown in onboarding
│   ├── models/                      # Bundled AI model files
│   │   ├── bioclip/                 # BioCLIP 2 species head: int8 image tower ONNX,
│   │   │                            #   species_text_emb.npy + species_index.json
│   │   ├── birds/birds_global.csv   # IOC world bird catalog (species label space + regions)
│   │   ├── NOTICES.md               # Licence notice for the files directly in models/
│   │   ├── quality/                 # Quality model + its percentile curve
│   │   ├── siglip/                  # SigLIP 2 ViT-B/16: smart search + head/occlusion probes
│   │   └── speciesnet/              # MegaDetector ONNX + SAM-HQ encoder/decoder (folder name is historical)
│   ├── kestrel_analyzer/            # Core analysis pipeline (no UI dependencies)
│   │   ├── pipeline.py              # Main orchestration (`AnalysisPipeline`)
│   │   ├── config.py                # Paths and constants
│   │   ├── database.py              # kestrel_database.csv I/O + scenedata migration
│   │   ├── folder_watch.py          # Hands out photos while they are still being copied
│   │   ├── scene_grouping.py        # Which photos share a scene
│   │   ├── bundled_raw.py           # Opens RAW files with the bundled LibRaw, checked against rawpy
│   │   ├── raw_develop.py           # Fast RAW develop through the native library
│   │   ├── atomic_io.py             # The one atomic file writer (temp file + os.replace)
│   │   ├── image_utils.py, raw_exif.py, similarity.py, ratings.py, ...
│   │   └── ml/                      # detector+SAM-HQ wrapper, BioCLIP head, gate, SigLIP, quality model
│   └── tests/                       # pytest + unittest
├── packaging/                       # MSIX manifest + installer build scripts
│   ├── ProjectKestrel.appxmanifest
│   ├── build_installer_headless.bat       # Windows: PyInstaller build
│   ├── build_installer_headless_part2.bat # Windows: Inno Setup installer
│   ├── build_app_headless.sh              # macOS PyInstaller build
│   ├── vendor_macos_native_deps.sh        # macOS: bundle native libraries
│   └── kestrel_installer.iss              # Inno Setup script
├── tools/                           # Build-time tooling (not shipped): bird catalog, icons,
│   │                                #   GPU towers, benchmarks, the quality ratchet
│   └── model_sources/               # Inputs only read when assets are rebuilt (catalog label
│                                    #   lists, the original Keras quality model)
├── experiments/                     # Research scripts (not shipped, not imported by the app)
├── utils/
│   └── resave_quality_model.py      # Dev-only: re-save Keras model (historical)
├── test_imgs/                       # Tiny CI smoke-test images
├── requirements.txt                 # Generic / Linux-from-source dependencies
├── requirements-windows.txt         # DirectML build (Windows)
└── requirements-macos.txt           # CoreML / Apple Silicon
```

## Development Setup

### 1. Clone and install dependencies

```bash
git clone https://github.com/SanjaySoniLV/ProjectKestrel.git
cd ProjectKestrel
pip install -r requirements-windows.txt   # or requirements-macos.txt / requirements.txt
```

If `pip` ends up with both `opencv-python` and `opencv-python-headless` (an old
environment that still has `speciesnet` installed pulls in the headless one),
`cv2.imwrite` rejects the JPEG-quality parameter. Fix:

```bash
pip uninstall -y opencv-python-headless
pip install --force-reinstall opencv-python==4.11.0.86
```

### 2. Required model files

All under `analyzer/models/`:
- `bioclip/` (`bioclip2_image_int8.onnx` CPU graph + `bioclip2_image_wdq16.onnx` DirectML graph,
  both reading the int8 weights in `bioclip2_image.data`; `species_text_emb.npy`, `species_index.json`,
  `wildlife_text_emb.npy` + `wildlife_index.json` (bird/wildlife routing),
  `gate_text_emb.npy` + `gate_index.json` (false-positive gate))
- `siglip/` (SigLIP 2 image tower as CPU + DirectML graphs over one `siglip2_b16_image.data`, text tower, pruned token table, tokenizer, quality calibration,
  precomputed quality-prompt embeddings)
- `birds/birds_global.csv`
- `quality/` (quality model and its percentile curve)
- `speciesnet/` (MegaDetector ONNX variants, SAM-HQ ViT-Tiny encoder/decoder ONNX)
- `*_fp16.onnx` in those two folders: half-precision copies used on Windows GPUs. Rebuild them with
  `tools/build_gpu_graphs.py` whenever the model beside them changes.

All weights are bundled in the repo via Git LFS. No first-run downloads are needed.
Pipeline 3.0 removed the SpeciesNet classifier (224 MB) and the OpenAI CLIP prototype
(209 MB) and added SigLIP 2 (~359 MB).

### 3. Running the app

Desktop (pywebview) — the normal launch:
```bash
python analyzer/visualizer.py
```

Headless CLI:
```bash
python analyzer/cli.py "C:\path\to\photos" --no-gpu
python analyzer/cli.py "C:\path\to\photos" --gpu --parallel-prefetch 3

# Equivalent: forward through the same entry point
python analyzer/visualizer.py --cli "C:\path\to\photos" --no-gpu
```

Optional environment variables:
- `KESTREL_ALLOWED_ROOT` — jail bridge calls to this root directory.
- `KESTREL_ALLOWED_EXTENSIONS` — override the editor-launch extension allowlist
  (comma-separated list, e.g. `.cr3,.jpg`).
- `KESTREL_QF_API_BASE` — where "delete the bird crops I shared" is sent, instead of
  `https://perchapi.projectkestrel.org`, e.g. `http://127.0.0.1:8787` for a local
  `wrangler dev`. Local testing only. See `analyzer/quality_feedback_client.py`.

### 4. Output layout

For each analyzed folder, Kestrel creates `.kestrel/` containing:
- `kestrel_database.csv` — per-image analysis results
- `kestrel_scenedata.json` — scene grouping + user-edited ratings/tags
- `kestrel_metadata.json` — analysis-run audit trail (settings used, render mode)
- `export/` — resized JPEG thumbnails for the UI
- `crop/` — square bird crops for the UI
- `culling_TMP/` — RAW preview cache (deleted on app close)
- `kestrel_videos.json` — favorites for the videos beside the photos (only when
  one is set). Videos are shown on the timeline but never moved, renamed or
  written to; this file is the only thing Kestrel writes about them.

## Testing

Configured in `analyzer/tests/pytest.ini`. Markers: `unit`, `integration`, `e2e`,
`compat`, `ui`.

Before opening a PR, also run the checks CI runs on every PR (both block a merge):

```bash
ruff check analyzer tools
npm ci && npm run lint:js
python tools/quality_ratchet.py      # fails if a counted problem grew; --update locks in a drop
```

The ratchet counts things the codebase should have fewer of: broad
`except Exception: pass`, empty JS `catch {}`, hex colours outside
`css/base.css`, `!important`, `style=""` attributes in HTML, tombstone comments,
and the length of every file over 1,500 lines. None of them may grow.

There are two lanes, and the difference matters:

```bash
# Fast lane (~1 min). No ML weights needed, no LFS objects required.
# Use this while iterating.
pytest analyzer/tests -m unit

# FULL PRE-DEPLOY LANE (~4 min on CPU). Run this before cutting a build.
# Adds integration/e2e/compat, which load the real ONNX models -- so it needs
# the Git LFS objects under analyzer/models/ actually materialised, not
# pointer stubs.
pytest analyzer/tests -m "not ui"

pytest analyzer/tests/unit/test_database.py -v
pytest analyzer/tests/unit/test_database.py::TestName::test_case
```

**`-m unit` is not "the test suite".** It deliberately excludes every test that
touches a model, so a broken model path stays green there indefinitely. Five
quality-classifier integration tests were broken for roughly four months
without being noticed, because the fast lane was the only command documented
here and the dev build workflows mark their pytest step `continue-on-error`.
The four release workflows *do* gate on `-m "not ui"`, so anything the fast
lane misses surfaces as a failed release build rather than a failed commit.
Run the full lane before you deploy.

`conftest.py` puts `analyzer/` on `sys.path`, so tests import as
`from kestrel_analyzer.database import ...` (not `from analyzer.kestrel_analyzer...`).

Per-stage benchmark (old build vs this one, same photos):
```bash
python tools/bench_pipeline.py analyzer/tests/fixtures/test_sets/set_a_fresh --json new.json
python tools/bench_pipeline.py analyzer/tests/fixtures/test_sets/set_a_fresh --repo ../other-checkout --json old.json
python tools/bench_pipeline.py --compare old.json new.json
```

Pipeline smoke test on the bundled images:
```bash
python analyzer/cli.py test_imgs --no-gpu --parallel-prefetch 1
```

## Native RAW libraries

CR2, CR3, ARW, NEF, ORF, RW2, RAF and DNG files with an ordinary 2x2 (Bayer) or Fujifilm X-Trans
sensor pattern go through two small C++ libraries, built with:

```bash
python tools/build_native.py
```

- **`raw_reader`** opens and unpacks the file. It is LibRaw at a pinned commit, with the patches in
  `analyzer/native/libraw/`, and it replaces rawpy because it supports newer cameras and decodes on
  several threads. The build fetches the LibRaw source with git.
- **`raw_develop`** (`analyzer/native/`) does white balance, demosaic and colour conversion. It
  follows LibRaw's AHD algorithm, or its three-pass Markesteijn algorithm for X-Trans (LGPL-2.1,
  see the file headers), but works in tiles on several threads.

Both land in `analyzer/kestrel_analyzer/native/`, which is ignored by git and bundled by every
PyInstaller spec along with the rest of `kestrel_analyzer/`. Building needs git, plus clang-cl (LLVM)
and the Visual Studio C++ build tools on Windows, or clang++ or g++ elsewhere. The packaging scripts
run it; CI builds fail if a library cannot be compiled, or if the packaged app cannot decode a
photo with them (`--cli --check-raw FILE`). Local builds carry on. LibRaw's licence texts and
`analyzer/native/libraw/NOTICES.md` are copied next to the libraries and ship with the app; update
the notice when the patches change.

Both are optional. Without them, or for a file they do not handle (other formats, linear
DNGs, small-size RAW modes), rawpy does the work.

### When the bundled LibRaw is trusted

`bundled_raw.py` decides per kind of file: camera, compression and frame size. The first file of
each kind in a session is also opened by rawpy. Identical sensor data and calibration settle it.
If they differ, or rawpy cannot open the file, the developed picture is compared with the camera's
embedded JPEG: the pattern of light and dark must match and the overall colour must be close. A
file that settles nothing (no preview, or a flat scene) goes to rawpy and the next one is tried.

### Changing LibRaw

1. Update `LIBRAW_COMMIT` in `tools/build_native.py`, or edit a patch in `analyzer/native/libraw/`.
   Drop a patch once LibRaw includes it.
2. Rebuild, then run `python tools/check_raw_samples.py`. It downloads public-domain samples from
   raw.pixls.us and checks each against rawpy or its embedded JPEG. The "RAW samples" workflow does
   the same on Windows and macOS.
3. Run `analyzer/tests/integration/test_raw_decode.py`, which compares `raw_develop` with LibRaw.

Nikon's High Efficiency (HE and HE*) decoder is left out of the build because the compression is
patented and licensed separately from LibRaw's code. Kestrel uses the camera's embedded JPEG for
those files. `--nikon-he` includes it for local testing only.

## Building Executables

### Windows

```cmd
packaging\build_installer_headless.bat
packaging\build_installer_headless_part2.bat
```

- `build_installer_headless.bat` runs PyInstaller against
  `analyzer/ProjectKestrel.spec` and produces `analyzer/dist/ProjectKestrel/`.
- `build_installer_headless_part2.bat` packages with Inno Setup into
  `dist/installer/*.exe`.

CI (`.github/workflows/main.yml`) also builds an MSIX/MSIXBUNDLE via `makeappx`
using `packaging/ProjectKestrel.appxmanifest`.

### macOS

```bash
packaging/build_app_headless.sh
```

Targets `analyzer/ProjectKestrel-macos.spec`.

#### Building on Intel (x86_64) Macs

The spec builds for the host architecture (`target_arch=None`), so a native
Intel build needs no code changes — just an x86_64 environment. Verified on
macOS 26 / Intel with Python 3.12:

1. Make sure Git LFS is installed and the model weights are pulled **before**
   building:

   ```bash
   brew install git-lfs
   git lfs install
   git lfs pull
   ```

   Without this, the ONNX files under `analyzer/models/` are tiny pointer
   stubs (e.g. `quality/model.onnx` at ~130 bytes instead of ~15 MB) and the
   build "succeeds" but the app fails at model load.

2. Create the venv the build script expects, using an **x86_64** Python 3.12:

   ```bash
   python3.12 -m venv .venv2
   .venv2/bin/pip install -r requirements-macos.txt
   ```

   All pinned packages ship x86_64 macOS wheels except `rawpy`, which pip
   builds from source automatically (takes a few minutes).

3. Run `packaging/build_app_headless.sh`. Output lands in
   `analyzer/dist/Project Kestrel.app`. Confirm the architecture with:

   ```bash
   lipo -archs "analyzer/dist/Project Kestrel.app/Contents/MacOS/ProjectKestrel"
   ```

To produce a DMG locally, mirror the CI packaging step
(`.github/workflows/build-macos.yml`):

```bash
brew install create-dmg
create-dmg \
  --volname "Project Kestrel" \
  --window-size 540 380 \
  --icon-size 128 \
  --icon "Project Kestrel.app" 140 190 \
  --app-drop-link 400 190 \
  --hide-extension "Project Kestrel.app" \
  "artifact/ProjectKestrel.dmg" \
  "analyzer/dist/Project Kestrel.app"
```

Note that local builds are neither Developer ID-signed nor notarized
(`codesign_identity=None` in the spec), so Gatekeeper will warn on other
machines. Signing and notarization happen in CI.

Both spec files use `analyzer/visualizer.py` as the entry point.

## Code Organization

### `analyzer/kestrel_analyzer/` — pure pipeline (no UI dependencies)

The pipeline is reusable from the CLI, the queue manager, or any future
caller. All ML model loading is lazy and triggered by
`AnalysisPipeline.load_models()`. Key modules:

- `pipeline.py` — `AnalysisPipeline.process_folder()` is the main entry. Drives
  decode → MegaDetector + SAM-HQ → square subject crop → one BioCLIP 2
  embedding per crop (false-positive gate, bird/wildlife routing, bird
  species) → SigLIP 2 crop embedding (search, head/occlusion probes) + the quality model
  on the crop and its mask → SigLIP 2 whole-frame embedding → scene grouping →
  CSV write (pipeline 4.0).
- `photo_overlap.py`, `subject_crops.py` — detection and masks run one photo ahead of the main loop on
  their own thread, and a small pool cuts the crops and prepares the model inputs. Every ONNX `run` and
  session rebuild takes `DEVICE_LOCK` (`ml/resilient_session.py`): two threads using DirectML at once
  can lose the device or return wrong results without an error.
- `folder_watch.py` — lets a run start while photos are still being copied into the folder. It hands out
  each photo once its copy is complete, holds a JPEG back until its RAW could have arrived, and ends the
  run after 30 seconds without a new file. Only the queue uses it; the CLI and Cloud Compute analyze the
  files that are there at the start.
- `scene_grouping.py` — compares each photo with the one before it. Photos that arrive out of order are
  compared again with their real neighbours at the end of the run, so the scenes match those of an
  ordered run. Scenes the user named, tagged or reviewed are never split or merged. The key
  `scenes_unsettled` in `kestrel_metadata.json` marks a folder whose run stopped before that step.
- `overlap_guard.py` — after a GPU failure, analysis goes back to one photo at a time. The choice is kept
  in `photo_overlap.json` in the user data folder: off for a day, then a week, then until the next app
  version. A leftover `photo_overlap_running_<pid>` file means a run crashed, which counts as a failure.
- `database.py` — `kestrel_database.csv` I/O. Includes a one-time migration that
  moves user-editable columns (`rating`, `scene_name`, etc.) out of the CSV
  and into `kestrel_scenedata.json`.
- `ml/speciesnet_sam_hq.py` — MegaDetector + SAM-HQ ViT-Tiny wrapper
  (`DetectorSAMHQWrapper`; the module/alias keep the pre-3.0 SpeciesNet name),
  on ONNX Runtime with DirectML/CoreML/CPU provider coordination.
- `ml/animal_gate.py` — zero-shot false-positive gate on the BioCLIP crop
  embedding (method + threshold mapping are one-line knobs).
- `ml/siglip.py` — SigLIP 2 image/text encoders. `quality_model.py` turns each
  crop's stored quality score into the effective `quality` with the head/occlusion
  influence settings (`quality_adjust.py`).
- `smart_search.py` + `query_parser.py` — smart search (species chips +
  SigLIP crop/frame scoring, `match_percent` display score); `query_parser.classify_query`
  routes the single search box between the species/family filter and smart search; `upgrade.py` — fast-upgrade a folder analysed
  by pipeline 2 or 3 to pipeline 4 from its stored crops (the quality model on a mask made from
  the saved crop; recorded as `fast_upgrade` in the folder's metadata).
- `ml/providers.py` — per-session provider / node-placement diagnostics and
  the BioCLIP/SigLIP tower device policy.
- `ml/bioclip_species.py` — BioCLIP 2 zero-shot bird species classifier
  (int8 ONNX image tower + precomputed IOC species text embeddings),
  geofenced per folder via `bird_catalog` regions.
- `embedding_store.py` — per-folder sidecar (`.kestrel/embeddings/`): BioCLIP
  crop embeddings (primary slot) plus `siglip2-b16` (crops) and
  `siglip2-b16-frame` (whole frames) slots for smart search.
- `ml/quality.py` — the quality model (RGB crop + mask, 1024 px) with
  percentile normalization; the only quality scorer since pipeline 4.0.
- `ratings.py` — Quality score → 1–5 star mapping using hardcoded
  per-profile thresholds (`very_strict`, `strict`, `balanced`, `lenient`,
  `very_lenient`).

### `analyzer/` — application shell (pywebview + bridge + queue)

- `visualizer.py` — Process entry. Owns the pywebview window, the local-only
  HTTP server that serves `visualizer.html`, session lifecycle (clean-exit /
  OS-shutdown / crash detection), and the crash-report handler.
- `api_bridge.py` — `Api` class. Every JS call comes through here. Adding a
  bridge call means: (1) new method on `Api`, (2) a call site in the relevant
  `analyzer/js/*.js` module, (3) settings-schema update in `settings_utils.py`
  if it persists. Bridge methods stay thin (validate, call a domain module,
  shape the result); for example the culling-pass history and Cull mode
  session logic live in `cull_session.py`.
- `queue_manager.py` — Sequential folder analysis queue. Lazy-imports
  `kestrel_analyzer.pipeline` so the app starts fast for browse-only sessions.
  Snapshots settings at enqueue time — changing settings mid-run does not
  affect the running job.
- `settings_utils.py` — Atomic `settings.json` I/O with schema validation,
  monotonic counter guards, and `.bak` recovery. Protected by `_SAVE_LOCK`
  because the JS bridge, queue worker, and startup path all write concurrently.
- `kestrel_analyzer/atomic_io.py` — every file Kestrel rewrites in place
  (settings, CSV, scenedata, XMP sidecars, cloud state, embeddings) goes
  through `write_atomic` and its wrappers: a unique temp file beside the
  destination, fsync, then `os.replace` with a retry for Windows sharing
  locks. Standard library only, so it can be imported without pandas.

### Frontend

- `js/*.js` are classic scripts sharing one global scope; load order is the
  `<script>` list at the end of `visualizer.html`. New files wrap their code in
  an IIFE and expose at most one namespace object.
- Colours, radii, spacing and type sizes come from the variables in
  `css/base.css`. Styles live in `css/`, never in `style=""` attributes (the
  quality ratchet fails on a new one). To show or hide something from JS,
  toggle the `.hidden` class.
- Dialogs use the `.kdlg` system in `css/dialogs/kdlg.css`.

### Translations

- **Interface text.** The English text is the key. `analyzer/i18n/<code>.json`
  maps it to the translation (`{"strings": {"Open folder": "Ordner öffnen"}}`;
  a plural is `{"one": …, "few": …, "other": …}` following the
  `Intl.PluralRules` categories). Anything a language lacks shows in English,
  so changing English text never breaks the UI; it just needs translating again.
- **Marking text.** In the HTML, `data-i18n` translates an element's own text
  (or, with a value, uses that value as the key), and
  `data-i18n-attr="title aria-label"` translates those attributes. A sentence
  with inline elements (`<b>`, `<kbd>`, a link) is one key with
  `data-i18n-rich`: the key is the inner HTML with bare tags
  (`Press <kbd>Enter</kbd> to confirm`), and the translation may move the
  tags but must keep the same ones. In JS, use `T()`, `T.n()` for counts and
  `T.species()` for bird names; markup built in JS can use `data-i18n` too,
  because a `MutationObserver` translates nodes added later.
- **How the language is chosen.** `visualizer.py` puts the saved choice in the
  start URL (`?lang=de&birds=same`, `ui_language.py`) because pywebview's
  private-mode `localStorage` is empty at launch. `js/i18n.js` loads in `<head>`,
  reads the language file synchronously and translates the page before it is
  shown, so `T()` works at parse time and constant blocks can call it. Changing
  the language in Settings reloads the page and reopens the open folders.
- **Bird names.** `tools/build_bird_names_i18n.py` builds
  `models/birds/names/<code>.json.gz` from the IOC Multiling list (27
  languages). They are display-only and load from the bridge after startup.
- **Checking.** `python tools/i18n_check.py --lang de` lists missing, unused
  and broken strings; `--write-missing` adds the missing ones as `""` for a
  translator. Adding a language is a new `<code>.json` plus one line in
  `LANGUAGES` in `js/i18n.js`.
- **Reports.** Feedback has an "A translation problem" type. It is sent as a
  bug report whose description starts with the language and the screen the
  user was on. Tests that run frontend modules under Node get `T` from
  `tests/node_i18n_prelude.js`.

### Settings flow

1. Backend persists `settings.json` at a platform-specific path
   (`%LOCALAPPDATA%\ProjectKestrel\` on Windows,
   `~/Library/Application Support/ProjectKestrel/` on macOS).
2. Frontend mirrors into `localStorage` under key `kestrel-webviz-settings-v1`.
3. JS reads/writes via `window.pywebview.api.get_settings()` /
   `save_settings_data()`.
4. Unknown keys pass through with size limits on save; settings that need
   validation require an entry in `_sanitize_settings_payload()` (and its
   allowlists) in `analyzer/settings_utils.py`.

## Security Posture

- All control flows through the pywebview JS bridge. The local HTTP server
  only serves static files (GET) on 127.0.0.1, plus `/media/<token>`: a
  read-only stream of one timeline video. The bridge issues a random token
  only after checking the file is a video directly inside an opened folder;
  a request can name a token, never a path (`media_server.py`).
- Bridge methods that accept paths jail every operation under a validated root
  via `_validate_root_dir` + `_is_within_root` + `_resolve_path_in_root`.
- `metadata_writer._safe_sidecar_path` rejects sidecar filenames containing
  path separators, drive letters, UNC prefixes, or traversal segments.
- `editor_launch._validate_custom_editor_path` rejects UNC, relative paths,
  control chars, and non-existent targets before `Popen`.
- `api_bridge.open_url` allowlists `http`, `https`, `mailto` schemes — no
  `file://`, `javascript:`, `data:`, custom URI handlers, or UNC paths.
- Static file serving sends a strict CSP plus `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.

## GPU Acceleration

GPU is on by default. On Windows the analyzer uses DirectML via
`onnxruntime-windowsml` (`requirements-windows.txt`); on macOS, CoreML via the
stock `onnxruntime` (`requirements-macos.txt`). The generic `requirements.txt`
is CPU-only, and CPU mode works everywhere. `ml/provider_coordinator.py`
handles automatic GPU→CPU fallback on session failure. Untick **Use GPU** in
the Analyze dialog, or pass `--no-gpu` to `cli.py`, to force CPU.

### Transformer towers (BioCLIP 2, SigLIP 2) and node placement

BioCLIP's CPU graph is dynamically quantised int8
(`DynamicQuantizeLinear` + `MatMulInteger`). CoreML has no kernels for those
ops, so a CoreML session splits the graph into many CoreML/CPU partitions and
copies activations between devices every layer; DirectML implements them.
Default (`tower_device = auto`): towers on CPU with CoreML, on the GPU with
DirectML. Override with the *Settings → BioCLIP device* select or
`KESTREL_TOWER_DEVICE=cpu|gpu|auto`. SigLIP's CPU graph
keeps int8 weights but does its maths in float32: its embedding feeds the head and occlusion
adjustment of the quality score, and rounding activations to 8 bits would make stars differ
between the CPU and the GPU.

Every ONNX session logs what it asked for and what it got, including how many
graph nodes ORT placed on each execution provider (parsed from ORT's verbose
"Node placements" log at session creation):

    [providers] siglip_image: requested=['DmlExecutionProvider', 'CPUExecutionProvider']
                actual=['DmlExecutionProvider', 'CPUExecutionProvider'] nodes: Dml=412, CPU=6

(`KESTREL_LOG_LEVEL=DEBUG` to see it on the console; the same records are in
the analysis log's `models_loaded` event under `placement`.) Many CPU nodes
next to a GPU EP = a split graph; compare the per-stage timings with
`tools/bench_pipeline.py --gpu` against the tower pinned to CPU.
`KESTREL_ORT_PLACEMENT_DIAG=0` disables the capture.
