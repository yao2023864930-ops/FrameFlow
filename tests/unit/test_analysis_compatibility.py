"""Reference values captured before removing the OpenCV runtime dependency."""
import numpy as np

from frameflow.core.analysis.hashing import area_gray, dhash, phash, sharpness


def test_hashes_and_sharpness_keep_reference_values():
    gray = np.random.default_rng(787).integers(0, 256, (256, 256), dtype=np.uint8)
    assert phash(gray) == "ef29378946d159a8"
    assert dhash(gray) == "5a554ba89353554d"
    assert sharpness(gray) == 108350.43387831724


def test_flat_images_and_area_resampling():
    flat = np.full((256, 256), 120, dtype=np.uint8)
    assert phash(flat) == "8000000000000000"
    assert dhash(flat) == "0000000000000000"
    assert sharpness(flat) == 0
    ramp = np.arange(15, dtype=np.uint8).reshape(3, 5)
    np.testing.assert_array_equal(area_gray(ramp, 2, 2), [[2, 5], [9, 12]])
    assert area_gray(ramp, 5, 3) is ramp
