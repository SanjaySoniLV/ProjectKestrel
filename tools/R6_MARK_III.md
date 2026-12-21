# EOS R6 Mark III RAW rendering

The Apple Silicon app bundled rawpy 0.27.0 and LibRaw 0.22.1. Testing rawpy 0.28.0 with LibRaw 0.22.2 separately on a sample CR3 produced the same incorrect per-channel black levels of 0, 38, 114 and 76. The shielded pixels in that file sit around 512. The app keeps its pinned dependency and corrects this specific input condition before RAW development.

## Applicability

The workaround checks the Canon EOS R6 Mark III model tag, CR3 extension, 7144 × 4760 raw layout, known margins, white level and suspect low black levels. It samples all four Bayer positions from both the top and left masked strips, checks agreement and noise, then supplies the measured black level with zero per-channel offsets. It leaves the decoder defaults in place for other layouts, unrecognized levels and inconsistent samples. It does not modify original photos.

The fix is applied in the analysis path, ordinary RAW reads and full-resolution previews. The CR3 preview cache key is versioned to avoid returning a stale full-size image. Existing analysis databases, stored crops and exports do not update on launch. Use a fresh copy of a folder to compare results without disturbing existing culling decisions.

## Verification on the 54 local files

39 files measured 512, three measured 513 and twelve measured 2048. A fixed correction of 512 would have been wrong for the last group. The color check compared half-size, camera-white-balanced RAW developments with and without the override against each embedded camera JPEG. At 512 × 340 resolution, pixels with any channel at or below 5 or at or above 245 were excluded. For each image the statistic was median (R+B)/(2G). The median absolute difference from the camera JPEG fell from 0.520 to 0.026. All 54 differences decreased. This test measures the magenta cast and does not certify color calibration or identification accuracy.

The packaged rerun returned 33 crops on 29 singles and 184 on 25 multis, up from 29 and 175. Primary species labels changed for 8 singles and 11 multis. Primary ratings changed for 25 singles and 14 multis. Scene assignments stayed the same. Primary crops can represent different subjects after reanalysis, so changes are comparisons by filename. No ground truth was supplied to measure prediction accuracy.
