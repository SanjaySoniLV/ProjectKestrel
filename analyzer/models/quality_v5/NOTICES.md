# Quality v5 (`models/quality_v5/`)

| File | What it is |
|---|---|
| `model.onnx` | The default quality scorer: a ConvNeXt that takes a bird crop and its SAM-HQ mask (4 channels, 1024 x 1024) and returns a sharpness logit. Used by `kestrel_analyzer/quality_candidates.py` and `kestrel_analyzer/ml/quality_v4.py`. |
| `quality_normalization_data.csv` | Percentile table that maps the model's logit onto Kestrel's 0-1 quality scale. |

Trained for Project Kestrel on Project Kestrel's own labelled bird-photo data, with synthetic
foliage placed in front of the bird so that partly hidden birds are still judged on sharpness.
It is not a third-party model.

Licence: GNU Affero General Public License v3 (AGPLv3), the same as the source code
(see `LICENSE` at the repository root).
