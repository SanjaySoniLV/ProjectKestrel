# Bundled files directly in `models/`

The PyInstaller specs bundle `models/` wholesale, so everything here ships to every user.
Each subfolder has its own `NOTICES.md` (`bioclip/`, `birds/`, `diagnostics/`, `quality/`, `siglip/`,
`speciesnet/`).
Build inputs, backups and experiments don't belong here; inputs that are only read when an
asset is rebuilt live in `tools/model_sources/`.

No model weights sit in this folder itself. Sharpness scoring ships in `quality/`
(`model.onnx` and `quality_normalization_data.csv`): a Kestrel-trained head on a pretrained
ConvNeXt-Atto backbone (`convnext_atto` from PyTorch Image Models / timm,
https://github.com/huggingface/pytorch-image-models, Apache-2.0). Attribution and the
AGPLv3 licence for the Kestrel-trained head are in `quality/NOTICES.md`.

## Optional direct macOS build

The build tool derives four local ONNX files from the existing weights.
The corresponding source notices and license terms apply to these conversions.

| File under `models/apple/` | Source |
| --- | --- |
| `sam-encoder.onnx` | [SAM-HQ ViT-Tiny encoder](speciesnet/NOTICES.md) |
| `fp16.onnx` | [BioCLIP 2 image tower](bioclip/NOTICES.md) |
| `siglip.onnx` | [SigLIP 2 image tower](siglip/NOTICES.md) |
| `quality.onnx` | [Kestrel quality model](quality/NOTICES.md) |

`parallel-sam.enabled` is an empty build marker and contains no weights.
