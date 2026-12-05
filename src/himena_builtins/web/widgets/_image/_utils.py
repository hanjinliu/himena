"""Conversion of the image slices to the images shown in the browser."""

from __future__ import annotations

import numpy as np
from cmap import Colormap
from numpy.typing import NDArray
from PIL import Image


def to_pil_image(arr: NDArray[np.uint8]) -> Image.Image:
    """Convert an RGBA image to a PIL image, with the channels reduced if possible.

    Gray (L) or RGB images are smaller and faster to encode than RGBA images. The image
    is saved as PNG by `ui.image`, with the fast compression level set to the image.
    """
    arr = np.asarray(arr)
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.ndim == 3 and arr.shape[2] == 4 and np.all(arr[..., 3] == 255):
        arr = arr[..., :3]
    if (
        arr.ndim == 3
        and arr.shape[2] == 3
        and np.array_equal(arr[..., 0], arr[..., 1])
        and np.array_equal(arr[..., 0], arr[..., 2])
    ):
        arr = arr[..., 0]
    img = Image.fromarray(np.ascontiguousarray(arr))
    # the default level (6) is 2-4 times slower, but makes the file only ~1.5x smaller
    img.encoderinfo = {"compress_level": 1}
    return img


def apply_colormap(
    arr: NDArray[np.number], clim: tuple[float, float], cmap: Colormap
) -> NDArray[np.uint8] | None:
    """Map a real 2D array to RGBA with the 256-color lookup table of the colormap.

    This gives the same result as `cmap((arr - cmin) / (cmax - cmin), bytes=True)` but
    is several times faster. None is returned if not applicable.
    """
    cmin, cmax = clim
    if arr.ndim != 2 or arr.dtype.kind not in "uif" or not cmax > cmin:
        return None
    lut = np.asarray(cmap(np.arange(256, dtype=np.uint8), N=256, bytes=True))
    scaled = np.subtract(arr, cmin, dtype=np.float32)
    scaled *= 256 / (cmax - cmin)
    nan_mask = None
    if arr.dtype.kind == "f" and np.isnan(scaled).any():
        nan_mask = np.isnan(scaled)
        scaled[nan_mask] = 0
    np.clip(scaled, 0, 255, out=scaled)
    out = lut[scaled.astype(np.uint8)]
    if nan_mask is not None:
        out[nan_mask] = 0
    return out
