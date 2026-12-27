# Quality model (`models/quality/`)

| File | What it is |
|---|---|
| `model.onnx` | The default quality scorer. A pretrained ConvNeXt-Atto backbone (`convnext_atto`) takes a bird crop and its SAM-HQ mask (4 channels, 1024 x 1024); a Kestrel-trained head returns a sharpness logit. Used by `kestrel_analyzer/ml/quality.py`. |
| `model_fp16.onnx` | A half-precision copy of `model.onnx` with a fixed input size, for Windows GPUs, built by `tools/build_gpu_graphs.py`. |
| `quality_normalization_data.csv` | Percentile table that maps the model's logit onto Kestrel's 0-1 quality scale. |

The head and the percentile curve were trained for Project Kestrel on Project Kestrel's own
labelled bird-photo data, with synthetic foliage placed in front of the bird so that partly
hidden birds are still judged on sharpness.

## ConvNeXt-Atto backbone

The pretrained image backbone is ConvNeXt-Atto, the `convnext_atto` variant from PyTorch
Image Models (timm): https://github.com/huggingface/pytorch-image-models.
Licence: Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0).

This repository does not record an upstream checkpoint filename. The exported graph is that
timm variant: `timm.models.convnext.ConvNeXtBlock`, depths 2, 2, 6, 2, widths 40, 80, 160,
320, with a LayerScale parameter on each block.

Licence for the Kestrel-trained head and the normalization table: GNU Affero General Public
License v3 (AGPLv3), the same as the source code (see `LICENSE` at the repository root).
The ConvNeXt-Atto backbone remains under Apache-2.0.
