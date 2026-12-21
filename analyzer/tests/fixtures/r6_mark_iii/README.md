# Canon EOS R6 Mark III rendering samples

These two CR3s reproduce the magenta cast on rawpy 0.27.0 with LibRaw 0.22.1.
The filenames give the black level measured in the masked sensor borders.
A single fixed correction cannot handle both exposures.

| Level | Default rawpy development | Kestrel read_image |
| --- | --- | --- |
| 512 | ![Egret before](r6-512-before.jpg) | ![Egret after](r6-512-after.jpg) |
| 2048 | ![Geese before](r6-2048-before.jpg) | ![Geese after](r6-2048-after.jpg) |

Run from the repository root with the project dependencies installed.

```sh
python -m pytest analyzer/tests/integration/test_raw_decode.py -k r6_mark_iii
```

The test decodes the RAW files directly. The JPEGs are visual references only.
They show the same full frame rendered with rawpy's default postprocess
settings before and after applying the measured black level. The test checks
color on the full-resolution output so a future decoder can supply the
correct levels without a Kestrel override.

The contributed copies omit identifying metadata, including serial numbers,
capture dates and location fields. Sensor samples and embedded JPEGs match
the originals. Use these for rendering tests only, since their metadata is
intentionally incomplete.
