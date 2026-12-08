# Diagnostics reference (`models/diagnostics/`)

| File | What it is |
|---|---|
| `reference.CR3` | One Canon CR3 photo of a Yellow-headed Blackbird that Settings > Performance > Advanced diagnostics analyses on the user's CPU and GPU. |
| `reference.json` | The expected per-model results for that photo (detections, species, mask exposure, sharpness, head and occlusion, embeddings), written by `tools/build_diagnostics_reference.py` from a CPU run of the current pipeline. |

The photo was taken by the Project Kestrel author, who owns its copyright and licenses it for
redistribution with Project Kestrel under the same terms as the rest of this repository (AGPLv3).
It is the same file as `test_imgs/IMG_3361.CR3`.

Rebuild `reference.json` with `python tools/build_diagnostics_reference.py` whenever a model,
the RAW decode or the pipeline output changes. A unit test fails when the reference's pipeline
version or photo checksum no longer matches.
