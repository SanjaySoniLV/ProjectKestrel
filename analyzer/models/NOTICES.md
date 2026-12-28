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
