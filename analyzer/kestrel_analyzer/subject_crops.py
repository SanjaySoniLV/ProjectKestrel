"""Cut one detected animal out of a photo and prepare the arrays its models take. CPU work only."""

from __future__ import annotations

from .exposure_compensation import apply_exposure_crop_numpy, compose_total_stops, compute_stops_numpy_solver
from .ml import bioclip_species, siglip


def cut_subject(decoded: dict, mask, confidence: float, index: int, exposure_quality: str, square_crops) -> dict:
    """The exposure-corrected square crop and mask of one detection.

    ``square_crops`` is the detector wrapper (``get_square_crop_box`` and ``get_square_crop``)."""
    noauto_linear, meter_scale = decoded["noauto_linear"], float(decoded["raw_meter_scale"])
    bbox = square_crops.get_square_crop_box(mask)
    if noauto_linear is not None:
        stops = compute_stops_numpy_solver(noauto_linear, mask, meter_scale, exposure_quality)
        corrected = apply_exposure_crop_numpy(
            noauto_linear, (bbox["y_min"], bbox["x_min"], bbox["y_max"], bbox["x_max"]),
            meter_scale * (2.0 ** float(stops)),
        )
        total_stops = compose_total_stops(stops, meter_scale)
        exposure_pipeline = "numpy_linear_v2"
    else:  # a JPEG, or a RAW file read through its preview: no exposure correction
        stops, total_stops, meter_scale, corrected = 0.0, 0.0, 1.0, None
        exposure_pipeline = "legacy_auto_bright_v1"
    crop, crop_mask = square_crops.get_square_crop(mask, decoded["img"], bbox=bbox, crop=corrected)
    return {
        "index": index,
        "confidence": float(confidence),
        "quality_crop": crop,
        "quality_mask": crop_mask,
        "stops": stops,
        "total_stops": total_stops,
        "exposure_pipeline": exposure_pipeline,
        "exposure_subject_stops": round(float(stops), 4),
        "exposure_meter_scale": round(meter_scale, 6),
        "crop_bbox": bbox,
    }


def add_model_inputs(item: dict, quality_clf, with_siglip: bool) -> dict:
    crop = item["quality_crop"]
    item["species_input"] = bioclip_species.preprocess(crop)[None]
    if with_siglip:
        item["siglip_input"] = siglip.preprocess(crop)[None]
    item["quality_input"] = quality_clf.prepare(crop, item["quality_mask"])
    return item
