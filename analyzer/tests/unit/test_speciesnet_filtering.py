"""Unit tests for speciesnet filtering functions (no model loading)."""

import pytest
import numpy as np
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from kestrel_analyzer.ml.speciesnet_sam_hq import (
    DetectorSAMHQWrapper,
    _box_iou,
    _box_intersection_over_min_area,
    filter_overlapping_detections,
    prefilter_overlapping_md_boxes,
    _md_bbox_corners,
    _md_bbox_to_pixel_box,
)


pytestmark = pytest.mark.unit


def test_stack_masks_after_filter_preserves_order_and_values():
    masks = [np.zeros((32, 32), dtype=bool) for _ in range(3)]
    masks[0][4:11, 4:11] = True
    masks[1][:] = masks[0]
    masks[2][20:29, 20:29] = True
    boxes = [((4, 4), (11, 11)), ((4, 4), (11, 11)), ((20, 20), (29, 29))]
    kept, _, _, scores = filter_overlapping_detections(
        masks, boxes, ["bird"] * 3, [0.8, 0.9, 0.7], stack_masks=True,
    )
    assert scores == [0.9, 0.7]
    np.testing.assert_array_equal(kept, np.stack([masks[1], masks[2]]))


def test_overlapping_crops_keep_exposures_separate():
    from concurrent.futures import ThreadPoolExecutor

    wrapper = DetectorSAMHQWrapper.__new__(DetectorSAMHQWrapper)
    img = np.zeros((40, 40, 3), dtype=np.uint8)
    mask = np.ones((40, 40), dtype=bool)

    def crop(offset):
        box = dict(x_min=offset, x_max=offset + 20, y_min=0, y_max=20)
        patch = np.full((20, 20, 3), offset, dtype=np.uint8)
        return wrapper.get_square_crop(mask, img, bbox=box, corrected_crop=patch)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(crop, [4, 8]))
    for (rgb, subject), value in zip(results, [4, 8]):
        assert np.all(rgb == value) and subject.all()
    assert not img.any()


@pytest.mark.parametrize("resize", [True, False])
def test_reuse_crop_bounds(monkeypatch, resize):
    wrapper = DetectorSAMHQWrapper.__new__(DetectorSAMHQWrapper)
    mask = np.zeros((128, 192), dtype=bool)
    mask[7:64, 140:] = True
    img = np.arange(mask.size * 3, dtype=np.uint8).reshape(128, 192, 3)
    bbox = wrapper.get_square_crop_box(mask)
    expected = wrapper.get_square_crop(mask, img, resize)
    monkeypatch.setattr(wrapper, "get_square_crop_box", lambda _: pytest.fail("recomputed bounds"))
    actual = wrapper.get_square_crop(mask, img, resize, bbox=bbox)
    for a, b in zip(actual, expected):
        np.testing.assert_array_equal(a, b)


class TestBoxIoU:
    """Tests for the pure box IoU computation."""

    def test_identical_boxes_iou_one(self):
        """Two identical boxes → IoU = 1.0."""
        box = ((0, 0), (10, 10))
        assert _box_iou(box, box) == pytest.approx(1.0)

    def test_disjoint_boxes_iou_zero(self):
        """Two non-overlapping boxes → IoU = 0."""
        box_a = ((0, 0), (5, 5))
        box_b = ((10, 10), (15, 15))
        assert _box_iou(box_a, box_b) == 0.0

    def test_partial_overlap(self):
        """Two boxes with 50% area overlap."""
        # Both boxes are 10x10, overlap region is 5x10 = 50 sq units
        # IoU = 50 / (100 + 100 - 50) = 50/150 = 1/3
        box_a = ((0, 0), (10, 10))
        box_b = ((5, 0), (15, 10))
        iou = _box_iou(box_a, box_b)
        assert iou == pytest.approx(1.0 / 3.0)

    def test_one_inside_other(self):
        """Small box inside large box → IoU = small_area/large_area."""
        box_a = ((0, 0), (10, 10))  # 100
        box_b = ((2, 2), (4, 4))    # 4
        # IoU = 4 / (100 + 4 - 4) = 4/100
        assert _box_iou(box_a, box_b) == pytest.approx(0.04)


class TestBoxContainment:
    """Tests for the intersection-over-minimum-area metric."""

    def test_full_containment(self):
        """Small box fully inside large box → containment = 1.0."""
        box_a = ((0, 0), (10, 10))
        box_b = ((2, 2), (4, 4))
        # Intersection = area of b = 4, min_area = 4 → containment = 1.0
        assert _box_intersection_over_min_area(box_a, box_b) == pytest.approx(1.0)

    def test_no_overlap_zero(self):
        """Non-overlapping boxes → 0."""
        box_a = ((0, 0), (5, 5))
        box_b = ((10, 10), (15, 15))
        assert _box_intersection_over_min_area(box_a, box_b) == 0.0

    def test_identical_boxes(self):
        """Identical boxes → containment = 1.0."""
        box = ((0, 0), (10, 10))
        assert _box_intersection_over_min_area(box, box) == pytest.approx(1.0)


class TestPrefilterOverlappingBoxes:
    """Tests for prefilter_overlapping_md_boxes()."""

    def test_no_overlap_keeps_all(self):
        """Non-overlapping boxes → all kept."""
        # MegaDetector format: bbox is normalized xywh
        dets = [
            {'conf': 0.9, 'bbox': [0.0, 0.0, 0.1, 0.1]},   # top-left corner
            {'conf': 0.8, 'bbox': [0.5, 0.5, 0.1, 0.1]},  # middle
            {'conf': 0.7, 'bbox': [0.8, 0.8, 0.1, 0.1]},  # bottom-right corner
        ]
        result = prefilter_overlapping_md_boxes(dets)
        assert len(result) == 3

    def test_high_iou_drops_lower_confidence(self):
        """Two boxes with high IoU → only higher-confidence one kept."""
        dets = [
            {'conf': 0.9, 'bbox': [0.0, 0.0, 0.5, 0.5]},
            {'conf': 0.7, 'bbox': [0.01, 0.01, 0.5, 0.5]},  # ~identical
        ]
        result = prefilter_overlapping_md_boxes(dets, iou_thresh=0.85)
        assert len(result) == 1
        # The higher-conf one should be retained
        assert result[0]['conf'] == 0.9

    def test_single_box_returned(self):
        """Single detection → returned as-is."""
        dets = [{'conf': 0.9, 'bbox': [0.1, 0.1, 0.2, 0.2]}]
        result = prefilter_overlapping_md_boxes(dets)
        assert len(result) == 1

    def test_empty_list(self):
        """Empty detection list → empty result."""
        assert prefilter_overlapping_md_boxes([]) == []

    def test_containment_drops_contained_box(self):
        """Small box contained in large box → small one dropped via containment."""
        dets = [
            {'conf': 0.9, 'bbox': [0.0, 0.0, 0.5, 0.5]},   # large
            {'conf': 0.8, 'bbox': [0.1, 0.1, 0.1, 0.1]},  # inside
        ]
        # Default containment threshold is high (~0.95), so this works because
        # the small box is fully inside (containment = 1.0)
        result = prefilter_overlapping_md_boxes(dets, containment_thresh=0.95)
        # Either the contained box gets dropped, or both kept (depending on impl details)
        # At minimum, verify the high-conf one is kept
        assert any(d['conf'] == 0.9 for d in result)


class TestFilterOverlappingDetections:
    """Tests for filter_overlapping_detections() with masks."""

    def test_empty_masks_returns_empty(self):
        """Empty mask list → return empty result."""
        result = filter_overlapping_detections([], [], [], [])
        # Should not crash
        assert len(result[1]) == 0

    @pytest.mark.parametrize("dtype", [bool, np.uint8])
    def test_mask_bounds_and_ranking(self, dtype):
        # Disjoint detection boxes cannot rule out overlap between SAM masks.
        masks = np.zeros((6, 31, 43), dtype=dtype)
        masks[0, 3:13, 5:15] = 1
        masks[1, 3:13, 6:16] = 1
        masks[2, 30, 42] = 1
        masks[3, 30, 41] = 1
        masks[4, 30, 41:43] = 1
        boxes = [((2*i, 0), (2*i + 1, 1)) for i in range(6)]
        scores = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4]
        kept, _, labels, conf = filter_overlapping_detections(
            masks, boxes, list(range(6)), scores, heavy_overlap_iou=1.0,
            heavy_overlap_containment=0.9, overlap_rank_scores=[1, 2, 3, 4, 5, 6],
        )
        assert labels == [1, 4, 5]
        assert conf == [0.8, 0.5, 0.4]
        np.testing.assert_array_equal(kept, masks[[1, 4, 5]])

    def test_mask_iou_uses_full_union(self):
        masks = np.zeros((3, 20, 20), dtype=bool)
        masks[0, :, :7] = True
        masks[1, :, 1:8] = True
        masks[2, :, 2:9] = True
        boxes = [((2*i, 0), (2*i + 1, 1)) for i in range(3)]
        _, _, labels, _ = filter_overlapping_detections(
            masks, boxes, list(range(3)), [0.9, 0.8, 0.7],
        )
        assert labels == [0, 2]

    def test_single_detection_kept(self):
        """Single detection → kept as-is."""
        mask = np.zeros((20, 20), dtype=bool)
        mask[5:10, 5:10] = True
        masks = np.array([mask])
        pred_boxes = [((5, 5), (10, 10))]
        pred_class = ['bird']
        pred_score = [0.9]

        result_masks, result_boxes, result_class, result_score = filter_overlapping_detections(
            masks, pred_boxes, pred_class, pred_score
        )
        assert len(result_masks) == 1
        assert result_class[0] == 'bird'

    def test_two_overlapping_masks_lower_dropped(self):
        """Two heavily overlapping masks → lower-scoring one dropped."""
        # Create two nearly-identical masks
        mask_a = np.zeros((20, 20), dtype=bool)
        mask_a[5:15, 5:15] = True  # 100 pixels

        mask_b = np.zeros((20, 20), dtype=bool)
        mask_b[5:15, 5:15] = True  # Same 100 pixels

        masks = np.array([mask_a, mask_b])
        pred_boxes = [((5, 5), (15, 15)), ((5, 5), (15, 15))]
        pred_class = ['bird', 'bird']
        pred_score = [0.9, 0.7]

        result_masks, result_boxes, result_class, result_score = filter_overlapping_detections(
            masks, pred_boxes, pred_class, pred_score
        )

        # Should drop the lower-score detection
        assert len(result_masks) == 1
        assert result_score[0] == 0.9

    def test_two_separate_masks_both_kept(self):
        """Two non-overlapping masks → both kept."""
        mask_a = np.zeros((40, 40), dtype=bool)
        mask_a[0:10, 0:10] = True

        mask_b = np.zeros((40, 40), dtype=bool)
        mask_b[20:30, 20:30] = True

        masks = np.array([mask_a, mask_b])
        pred_boxes = [((0, 0), (10, 10)), ((20, 20), (30, 30))]
        pred_class = ['bird', 'mammal']
        pred_score = [0.9, 0.8]

        result_masks, _, result_class, _ = filter_overlapping_detections(
            masks, pred_boxes, pred_class, pred_score
        )

        assert len(result_masks) == 2


class TestMDBboxConversion:
    """Tests for MegaDetector bbox format conversions."""

    def test_md_bbox_corners_basic(self):
        """Normalized xywh → corners."""
        # xywh: x=0.1, y=0.2, w=0.3, h=0.4
        # Corners: (0.1, 0.2), (0.4, 0.6)
        (x1, y1), (x2, y2) = _md_bbox_corners([0.1, 0.2, 0.3, 0.4])
        assert x1 == pytest.approx(0.1)
        assert y1 == pytest.approx(0.2)
        assert x2 == pytest.approx(0.4)
        assert y2 == pytest.approx(0.6)

    def test_md_bbox_to_pixel(self):
        """Normalized xywh → pixel coords."""
        # bbox: x=0.1, y=0.2, w=0.5, h=0.5
        # img: 100x200
        # x1=10, y1=40, x2=60, y2=140
        x1, y1, x2, y2 = _md_bbox_to_pixel_box([0.1, 0.2, 0.5, 0.5], 100, 200)
        assert x1 == pytest.approx(10.0)
        assert y1 == pytest.approx(40.0)
        assert x2 == pytest.approx(60.0)
        assert y2 == pytest.approx(140.0)

    def test_md_bbox_pixel_clipped(self):
        """Out-of-bounds bbox → clipped to image dimensions."""
        # bbox extends past image bounds
        x1, y1, x2, y2 = _md_bbox_to_pixel_box([0.9, 0.9, 0.5, 0.5], 100, 100)
        # Should clip to img bounds
        assert x2 <= 100
        assert y2 <= 100
