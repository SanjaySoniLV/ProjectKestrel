# Project Kestrel 🦅

Project Kestrel is a free desktop app that organizes your bird photos. It finds the birds in every photo, groups bursts into scenes, ranks each scene by sharpness and identifies the species. You can then cull the outing in minutes, search your whole library, and share the outing with others.

Analysis runs on your own computer. You don't need an account or an internet connection.

![Python](https://img.shields.io/badge/python-3.11-blue.svg)
![License](https://img.shields.io/badge/license-AGPLv3-green.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux%20%28source%29-lightgrey.svg)

[Website](https://projectkestrel.org) | [Download](https://projectkestrel.org/download) | [Docs](https://projectkestrel.org/docs/) | [Perch](https://projectkestrel.org/perch) | [Cloud Compute](https://projectkestrel.org/cloud) | [Donate](https://donate.stripe.com/aFa28kbrLeb45mFgFE1ZS00)

![Project Kestrel showing an outing as a timeline of scenes](readme_imgs/timeline.webp)

## Get Kestrel

| Platform | Where | Needs |
|---|---|---|
| **Windows** | [Microsoft Store](https://apps.microsoft.com/detail/9NQR2WFFNP5J). Free, updates automatically. | Windows 10 (version 1809) or newer, more than 8 GB of memory |
| **macOS** | [Free download](https://projectkestrel.org/download?platform=macos), or the paid [App Store version](https://apps.apple.com/us/app/project-kestrel/id6787119598?mt=12), which updates automatically. They are the same app. | Apple Silicon (M1 or later), macOS 14 or newer |
| **Linux** | [Run from source](#running-from-source) | Python 3.11 |

There are no new builds for Intel Macs. You can use the last Intel build, linked on the [download page](https://projectkestrel.org/download), or [build it yourself](DEVELOPMENT.md#building-on-intel-x86_64-macs).

Releases are named after birds. See the [release history](https://projectkestrel.org/docs/release-history/) for what's new, or [Getting started](https://projectkestrel.org/docs/getting-started/) if you're new to Kestrel.

## How you use it

### 1. Analyze your folders
Choose the folders that hold your RAW or JPEG photos. You can start while your card is still copying: Kestrel analyzes each photo once it has fully arrived.

### 2. Browse the timeline
Your outing appears as scenes in the order you took them. Each scene shows its species and star rating.

### 3. Compare the photos in a scene
The scene viewer shows the full photo beside a close-up of the bird. The sharpest photos come first, so you can choose by pose and light.

![The scene viewer, with the full photo and a close-up of the bird](readme_imgs/scene-viewer.webp)

### 4. Cull the outing
Cull mode goes through the folder scene by scene and asks you to accept or reject each photo. Kestrel suggests which to accept, and you confirm or change its suggestions. You can run a second, stricter pass on the photos you accepted, and return to an earlier pass from **Culling history**.

**Kestrel never deletes your photos.** Rejected photos move to a `_KESTREL_Rejects` folder, and you decide what to do with them.

![Cull mode, with accepted and rejected photos in a scene](readme_imgs/cull-mode.webp)

### 5. Search your library
Search every folder by species or family, or describe the photo: "bird in flight", "heron in a marsh", "feeding from a flower". [More about smart search](https://projectkestrel.org/docs/smart-search/).

![Search results for "feeding from a flower"](readme_imgs/smart-search.webp)

### 6. Edit and share
Double-click a photo to open it in your editor. Kestrel can write your ratings as XMP metadata, which Lightroom, darktable, Capture One and other editors read. To share the outing, use [Perch](#perch).

## Features

- **Bird detection.** Kestrel finds each bird and scores its sharpness, not the background's.
- **Species identification.** Covers about 11,250 bird species, narrowed to the regions you choose. You can correct any species by common name, scientific name or four-letter banding code.
- **Other wildlife.** Kestrel also recognizes more than 1,150 other species. This is newer and less tested than bird identification.
- **Sharpness ranking.** The score covers focus, motion blur and noise. It doesn't judge composition or light.
- **Scene grouping.** Photos from the same burst are grouped so you can compare them side by side.
- **Languages.** The app is available in English and 15 other languages.

> Species identification can be wrong, especially between similar species. Family results are more reliable. Check the species before you rely on it.

## Perch

[Perch](https://projectkestrel.org/perch) is an optional, free service for sharing a whole birding outing as a timeline, with your photos, scenes and notes.

![A perch in the browser](readme_imgs/perch.png)

- Kestrel uploads smaller copies of your photos. Your originals and RAW files stay on your computer.
- You choose who can see each perch: only you, certain people, anyone with the link, or everyone. You can change this at any time.
- Each account has 3 GB of space, about 15,000 photos. There are no ads.

## Cloud Compute

[Cloud Compute](https://projectkestrel.org/cloud) is an optional paid service that analyzes your photos on cloud GPUs. It's useful for a large backlog or a slow computer. It runs the same analysis and returns the results to your library.

Your photos are deleted from the cloud once they're analyzed. The results are deleted when your computer downloads them, or after 30 days.

New accounts get 2,500 images free, with no card required. Subscriptions help fund Project Kestrel.

## Running from source

Use these steps on Linux, or if you want to work on the code.

You need:
- Python 3.11
- Git and [Git LFS](https://git-lfs.com/). The models are stored in Git LFS, and analysis fails without them.
- Optional, for fast RAW loading: a C++ compiler. Use `g++` or `clang++` on Linux and macOS, or LLVM with the Visual Studio C++ build tools on Windows.

### 1. Get the code

```bash
git lfs install
git clone https://github.com/SanjaySoniLV/ProjectKestrel.git
cd ProjectKestrel
git lfs pull
```

### 2. Install the dependencies

Create and activate a [virtual environment](https://docs.python.org/3/library/venv.html), then install the file for your platform:

```bash
pip install -r requirements-windows.txt   # Windows
pip install -r requirements-macos.txt     # macOS
pip install -r requirements.txt           # Linux
```

On Linux, the app window also needs a Qt or GTK backend for pywebview. For Qt:

```bash
pip install "pywebview[qt]==6.2.1"
```

Qt also needs a few system libraries. On Ubuntu 24.04:

```bash
sudo apt install libegl1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xkb1 libxkbcommon-x11-0
```

For other distributions, see the [pywebview installation guide](https://pywebview.flowrl.com/guide/installation.html).

### 3. Build the RAW libraries

```bash
python tools/build_native.py
```

This compiles Kestrel's fast RAW decoder. **It isn't included when you clone or pull the repository.** If you skip this step or the build fails, Kestrel still opens RAW files with rawpy, but more slowly, and it may not open files from the newest cameras.

### 4. Start Kestrel

```bash
python analyzer/visualizer.py
```

Or analyze a folder without opening the app:

```bash
python analyzer/cli.py "/path/to/photos" --gpu
```

### Updating

```bash
git pull
git lfs pull
pip install -r requirements.txt   # or the file for your platform
python tools/build_native.py
```

## How it works

1. **Read.** Kestrel decodes the RAW file, or uses the JPEG.
2. **Detect.** [MegaDetector](https://github.com/agentmorris/MegaDetector) finds the animals, and [SAM-HQ](https://github.com/SysCV/sam-hq) outlines each one.
3. **Identify.** [BioCLIP 2](https://huggingface.co/imageomics/bioclip-2) removes false detections such as branches, separates birds from other wildlife, and identifies the species from the regions you chose.
4. **Score.** Kestrel's own quality model scores the sharpness of the bird, using its outline to ignore the background. It was trained on hand-ranked bird photos, including birds partly hidden by leaves and branches. You can choose in **Settings > Star ratings** how much a hidden head or an obstruction changes the score.
5. **Group.** Photos are grouped into scenes by capture time and how similar they look.
6. **Index for search.** [SigLIP 2](https://huggingface.co/timm/ViT-B-16-SigLIP2) indexes each photo and bird crop, so you can search by description.

Folders analyzed with an older analysis version (2.x or 3.x) can be upgraded without analyzing the photos again. Your ratings, culling decisions and tags are kept. Upgraded quality scores are close to those of a fresh analysis, but not identical.

### What uses the network

Analysis, culling and search run on your computer. Signing in, Perch and Cloud Compute need the internet, and all three are optional. When it's online, the app also checks for updates and sends basic usage counts, such as how many photos were analyzed. It sends crash reports unless you turn them off in Settings. Detailed analytics are sent only if you agree. See the [Privacy Policy](https://projectkestrel.org/privacy-policy).

### GPU acceleration

GPU acceleration is on by default. If there's no compatible GPU, Kestrel uses the CPU.

- **Windows:** DirectML, on any DirectX 12 GPU from AMD, Intel or NVIDIA. On Windows 11 version 24H2 or newer, you can also set up enhanced GPU performance in **Settings > Performance**. Kestrel tests it on your computer first and uses it only for the models that pass and run faster.
- **macOS:** Core ML. Some models run on the CPU, where they are faster.
- **Linux:** the dependencies in `requirements.txt` use the CPU only.

If you have trouble with your GPU, turn off **Use the GPU when available** in the Analyze window, under **All settings**, or pass `--no-gpu` on the command line. See also [Faster analysis](https://projectkestrel.org/docs/faster-analysis/) and [GPU crashes](https://projectkestrel.org/docs/gpu-crashes/).

### Files Kestrel creates

Kestrel saves its results in a `.kestrel` folder beside your photos:

```
your_photos/
├── .kestrel/
│   ├── kestrel_database.csv    # Results for each photo
│   ├── kestrel_scenedata.json  # Scenes, and your ratings and tags
│   ├── kestrel_metadata.json   # How the folder was analyzed
│   ├── export/                 # Smaller copies of your photos
│   ├── crop/                   # Close-ups of the birds
│   └── embeddings/             # Data for smart search
└── [your original photos]
```

## Supported files

| Brand | RAW formats |
|---|---|
| Canon | `.cr2`, `.cr3` |
| Nikon | `.nef`, `.nrw` |
| Sony | `.arw`, `.sr2` |
| Fujifilm | `.raf` |
| Olympus / OM System | `.orf` |
| Panasonic | `.rw2` |
| Adobe and others | `.dng` |
| Pentax | `.pef` |
| Samsung | `.srw` |
| Sigma | `.x3f` |
| Hasselblad | `.3fr`, `.fff` |
| Leica | `.rwl` |
| Phase One, Leaf, Mamiya | `.iiq`, `.mos`, `.mef` |
| Epson, Kodak, Minolta | `.erf`, `.dcr`, `.kdc`, `.mrw` |

Kestrel also reads JPEG, PNG and TIFF files. RAW files are preferred, because the quality model was trained on them.

The fast RAW decoder handles most `.cr2`, `.cr3`, `.nef`, `.arw`, `.raf`, `.orf`, `.rw2` and `.dng` files. Other RAW files are opened with rawpy. For Nikon High Efficiency files (HE and HE*), Kestrel uses the [full-size JPEG inside the file](https://projectkestrel.org/docs/nikon-unsupported-raws/).

If your camera's files don't open, [open an issue](https://github.com/SanjaySoniLV/ProjectKestrel/issues) or email [support@projectkestrel.org](mailto:support@projectkestrel.org).

## Contributing

Contributions are welcome! Please feel free to submit pull requests, report bugs, or suggest features. Read [AGENTS.md](AGENTS.md) for how the code is organised and the rules PRs are checked against, and [DEVELOPMENT.md](DEVELOPMENT.md) for setup, tests and packaging. Pull requests target the `dev` branch.

Project Kestrel is a one-person project — built over years of weekends because I wanted these tools for my own bird photography. The app is free and open source, and always will be; it's funded only by your donations, Cloud Compute subscriptions and the paid App Store version. There are [many ways to support it](https://projectkestrel.org/support-me), and money is only one of them — but if you'd like to, you can [donate via card](https://donate.stripe.com/aFa28kbrLeb45mFgFE1ZS00).

## Contact

Send questions or comments to [support@projectkestrel.org](mailto:support@projectkestrel.org)

## License

This project is licensed under the **GNU Affero General Public License v3.0 (AGPLv3)** — see the [LICENSE](LICENSE) file for the full text. The AGPL adds a "network use" clause to the standard GPL: if you run a modified version of Project Kestrel as a network service, you must offer the source of your modifications to the users of that service.

**Brand assets are not covered by the AGPLv3.** The "Project Kestrel", "Perch", and "Cloud Compute" names, logos, and other brand/visual-identity assets (including the files in [`assets/`](assets/)) are proprietary and all rights reserved — see [`assets/LICENSE`](assets/LICENSE). The AGPLv3 covers the source code only; it does not grant any right to use the names or brand. You may fork and redistribute the code, but not under the Project Kestrel, Perch, or Cloud Compute brand.

Copyright © 2026 Project Kestrel LLC.

## Terms of Use & Privacy Policy

The canonical Terms of Service and Privacy Policy live on the marketing site and apply to the desktop app, Perch, and Cloud Compute:

- **Terms of Service**: https://projectkestrel.org/terms-of-use
- **Privacy Policy**: https://projectkestrel.org/privacy-policy

## Acknowledgments

The app thanks these projects, with their licences, under Settings > About.

- **[LibRaw](https://www.libraw.org/)** (LGPL-2.1 / CDDL-1.0) and **[rawpy](https://github.com/letmaik/rawpy)** (MIT), which
  read RAW files. Kestrel's fast RAW decoder includes a modified copy of LibRaw; see
  [`analyzer/native/libraw/NOTICES.md`](analyzer/native/libraw/NOTICES.md).
- **[ONNX Runtime](https://onnxruntime.ai/)** (MIT), which runs the models.
- **[PyInstaller](https://pyinstaller.org/)**, which packages the app.
- **[BioCLIP 2](https://huggingface.co/imageomics/bioclip-2)** (Imageomics Institute, MIT licence) —
  the bird species classifier. Gu, J., Stevens, S., Campolongo, E., Thompson, M., Zhang, N., Wu, J.,
  Kopanev, A., Mai, Z., White, A., Balhoff, J., Dahdul, W., Rubenstein, D., Lapp, H., Berger-Wolf, T.,
  Chao, W.-L., & Su, Y. (2025). "BioCLIP 2: Emergent Properties from Scaling Hierarchical Contrastive
  Learning." *Advances in Neural Information Processing Systems 38*, 102778–102811. Model:
  doi:[10.57967/hf/5765](https://doi.org/10.57967/hf/5765). Trained on TreeOfLife-200M (iNaturalist,
  GBIF, EOL, BIOSCAN — various CC licences). Kestrel bundles an int8 ONNX conversion of it; see
  [`analyzer/models/bioclip/NOTICES.md`](analyzer/models/bioclip/NOTICES.md) for the licence text and
  BibTeX.
- **[SigLIP 2](https://huggingface.co/timm/ViT-B-16-SigLIP2)** (Google, ViT-B/16, Apache-2.0),
  loaded via **[open_clip](https://github.com/mlfoundations/open_clip)** for the conversion — smart
  search, and the checks for a hidden head or an obstruction. Tschannen, M., et al. (2025). "SigLIP 2:
  Multilingual Vision-Language Encoders with Improved Semantic Understanding, Localization, and Dense
  Features." arXiv:2502.14786. Kestrel bundles an int8 image tower, an fp16-weight text tower, a pruned
  int8 token table and the tokenizer; see [`analyzer/models/siglip/NOTICES.md`](analyzer/models/siglip/NOTICES.md).
- **[MegaDetector](https://github.com/agentmorris/MegaDetector)** — animal detection, and
  **[SAM-HQ](https://github.com/SysCV/sam-hq)** (Apache-2.0) — segmentation masks; see
  [`analyzer/models/speciesnet/NOTICES.md`](analyzer/models/speciesnet/NOTICES.md).

### Bundled bird-catalog data

The global species combobox (region-filtered, fuzzy-searchable, with optional
italicised scientific names) is powered by data bundled in
`analyzer/models/birds/birds_global.csv`. That CSV is built by
`tools/build_bird_catalog.py` from these authoritative sources:

- **IOC World Bird List (v15.1)** — Frank Gill, David Donsker & Pamela
  Rasmussen (Eds). 2025. doi:[10.14344/IOC.ML.15.1](https://doi.org/10.14344/IOC.ML.15.1).
  [worldbirdnames.org](https://www.worldbirdnames.org/). Licensed under
  [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Provides common
  names, scientific binomials, taxonomic order/family/genus, and the
  biogeographic breeding-range codes used by the region selector.
- **IBP-AOS Alpha Codes** — Pyle, P. and DeSante, D.F. *Four-letter (English
  Name) and Six-letter (Scientific Name) Alpha Codes for North American
  Birds.* The Institute for Bird Populations. [birdpop.org](https://www.birdpop.org/).
  Per the 66th AOS Supplement (2025). Provides the 4-letter banding codes
  surfaced in the combobox (e.g. typing `AMRO` → American Robin).

See [`analyzer/models/birds/NOTICES.md`](analyzer/models/birds/NOTICES.md)
for the full attribution.
