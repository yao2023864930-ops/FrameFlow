from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image


ANALYSIS_VERSION = "local-v1"
ANALYSIS_SIZE = 256


def load_gray(path: Path, size: int = ANALYSIS_SIZE) -> np.ndarray:
    with Image.open(path) as image:
        image = image.convert("L")
        image = image.resize((size, size), Image.Resampling.BILINEAR)
        return np.asarray(image, dtype=np.uint8)


def _bits_to_hex(bits: np.ndarray) -> str:
    value = 0
    for bit in bits.flatten():
        value = (value << 1) | (1 if bit else 0)
    return f"{value:016x}"


@lru_cache(maxsize=128)
def _weights(src: int, dst: int):
    # Express pixel boundaries in common integer units to avoid rounding gaps.
    start = np.arange(dst)[:, None] * src
    indices = start // dst + np.arange((src + dst - 1) // dst + 1)
    overlap = np.minimum(start + src, (indices + 1) * dst) - np.maximum(start, indices * dst)
    return indices.clip(max=src - 1), (overlap.clip(min=0) / src).astype(np.float32)


def _reduce_axis(image: np.ndarray, size: int, axis: int) -> np.ndarray:
    indices, weights = _weights(image.shape[axis], size)
    weighted = image.take(indices, axis=axis) * (weights[:, :, None] if axis == 0 else weights)
    return weighted.sum(axis=axis + 1)


def area_gray(gray: np.ndarray, width: int, height: int) -> np.ndarray:
    """Area-weighted grey preview. Keep the previous integer resize rounding."""
    h, w = gray.shape
    if (h, w) == (height, width):
        return gray
    if h % height == 0 and w % width == 0:
        pixels = gray.reshape(height, h // height, width, w // width)
        total = pixels.sum(axis=(1, 3), dtype=np.int32)
        if h == height * 2 and w == width * 2:
            return ((total + 2) // 4).astype(np.uint8)
        value = total.astype(np.float32) * np.float32((width * height) / (w * h))
    else:
        value = _reduce_axis(_reduce_axis(gray, width, 1), height, 0)
    return np.rint(value).astype(np.uint8)


@lru_cache(maxsize=16)
def _cosine_basis(size: int, hash_size: int):
    k = np.arange(hash_size)[:, None]
    x = np.arange(size) + .5
    basis = np.cos(k * x * (np.pi / size)) * np.sqrt(2 / size)
    basis[0] /= np.sqrt(2)
    return basis


def dhash(gray: np.ndarray, hash_size: int = 8) -> str:
    image = area_gray(gray, hash_size + 1, hash_size)
    difference = image[:, 1:] > image[:, :-1]
    return _bits_to_hex(difference)


def phash(gray: np.ndarray, hash_size: int = 8, highfreq_factor: int = 4) -> str:
    size = hash_size * highfreq_factor
    image = area_gray(gray, size, size)
    # Only the first 8x8 coefficients of the orthonormal DCT-II are needed.
    basis = _cosine_basis(size, hash_size)
    low = basis @ image @ basis.T
    low[np.abs(low) < 1e-9] = 0
    values = low.flatten()
    median = np.median(values[1:])
    bits = values > median
    return _bits_to_hex(bits)


def hamming_distance(left: str | None, right: str | None) -> int:
    if not left or not right:
        return 64
    try:
        return (int(left, 16) ^ int(right, 16)).bit_count()
    except ValueError:
        return 64


def sharpness(gray: np.ndarray) -> float:
    # Four-neighbour Laplacian with reflected borders. Widen before subtracting.
    data = np.pad(gray.astype(np.int16), 1, mode="reflect")
    response = (data[:-2, 1:-1] + data[2:, 1:-1] + data[1:-1, :-2] + data[1:-1, 2:]
                - 4 * data[1:-1, 1:-1])
    return float(response.var())


def aspect_ratio(width: int | None, height: int | None) -> float | None:
    if not width or not height:
        return None
    return width / height


def sharpness_label(value: float | None) -> tuple[str, str]:
    """Return (label, token color role) for a local sharpness signal."""
    if value is None:
        return "未分析", "muted"
    if value < 45:
        return f"模糊风险高 · {value:.0f}", "danger"
    if value < 110:
        return f"偏低 · {value:.0f}", "info"
    return f"正常 · {value:.0f}", "success"


def similarity_from_distance(distance: int, bits: int = 64) -> float:
    return max(0.0, 1.0 - distance / bits)
