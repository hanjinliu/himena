"""Image utilities shared by the image viewers of all the backends."""

from __future__ import annotations

import dataclasses
import math
from typing import TYPE_CHECKING, Any, Callable, NamedTuple
import warnings

from cmap import Colormap
import numpy as np

from himena.standards import model_meta

if TYPE_CHECKING:
    from numpy.typing import NDArray

    ComplexTransform = Callable[[NDArray[np.complexfloating]], NDArray[np.number]]


def quick_min_max(
    arr: NDArray[np.number],
    down_sample_to: int = 1048576,
) -> tuple[float, float]:
    if arr.dtype.kind == "b":
        return (0.0, 1.0)
    down_sample_factor = arr.size / down_sample_to
    if down_sample_factor <= 1.0:
        return float(arr.min()), float(arr.max())
    stride = int(np.ceil(down_sample_factor))
    arr_ref = arr[::stride]
    return float(arr_ref.min()), float(arr_ref.max())


@dataclasses.dataclass
class ChannelInfo:
    name: str
    clim: tuple[float, float] = dataclasses.field(default=(0.0, 1.0))
    colormap: Colormap = dataclasses.field(default_factory=lambda: Colormap("gray"))
    channel_index: int | None = None

    def transform_image(
        self,
        arr: NDArray[np.number] | None,
        complex_transform: ComplexTransform = np.abs,
        is_rgb: bool = False,
        is_gray: bool = False,
    ) -> NDArray[np.uint8] | None:
        """Convenience method to transform the array to a displayable RGBA image."""
        if is_rgb:
            return self.transform_image_rgb(arr, is_gray=is_gray)
        else:
            if is_gray:
                return self.as_gray().transform_image(arr, complex_transform)
            return self.transform_image_2d(arr, complex_transform)

    def transform_labels(
        self,
        arr: NDArray[np.uint] | None,
        opacity: float = 0.7,
        period: int = 256,
    ) -> NDArray[np.uint8] | None:
        """Transform an uint array to a displayable RGBA image."""
        if arr is None:
            return None
        mask_background = arr == 0
        if arr.dtype == np.uint8:
            # NOTE: arr % 256 raises OverflowError for arr.dtype == np.uint8.
            arr_index = arr.copy()
        else:
            arr_index = np.empty(arr.shape, dtype=np.uint8)
            np.mod(arr - 1, period, out=arr_index)
        arr_index *= 109
        arr_normed = self.colormap(arr_index, N=period, bytes=True)
        arr_normed[:, :, 3] = int(255 * opacity)
        arr_normed[mask_background] = 0
        out = np.ascontiguousarray(arr_normed)
        return out

    def transform_image_2d(
        self,
        arr: NDArray[np.number] | None,
        complex_transform: ComplexTransform,
    ) -> NDArray[np.uint8] | None:
        """Transform the array to a displayable RGBA image."""
        if arr is None:
            return None
        if arr.ndim == 3:
            return arr  # RGB
        cmin, cmax = self.clim
        if arr.dtype.kind == "c":
            arr = complex_transform(arr)
        if arr.dtype.kind == "b":
            false_color = (np.array(self.colormap(0.0).rgba) * 255).astype(np.uint8)
            true_color = (np.array(self.colormap(1.0).rgba) * 255).astype(np.uint8)
            arr_normed = np.where(arr[..., np.newaxis], true_color, false_color)
        elif cmax > cmin:
            arr_ = (arr - cmin) / (cmax - cmin)
            arr_normed = (self.colormap(arr_, bytes=True)).astype(np.uint8)
        else:
            color = np.array(self.colormap(0.5).rgba8, dtype=np.uint8)
            arr_normed = np.empty(arr.shape + (4,), dtype=np.uint8)
            arr_normed[:] = color[np.newaxis, np.newaxis]
        out = np.ascontiguousarray(arr_normed)
        assert out.dtype == np.uint8
        return out

    def transform_image_rgb(
        self,
        arr: NDArray[np.number] | None,
        is_gray: bool = False,
    ):
        """Transform the RGBA array to a displayable RGBA image."""
        if arr is None:
            return None
        cmin, cmax = self.clim
        if cmax == cmin:
            amp = 128
        else:
            amp = 255 / (cmax - cmin)
        if is_gray:
            # make a gray image
            arr_gray = arr[..., 0] * 0.3 + arr[..., 1] * 0.59 + arr[..., 2] * 0.11
            arr_gray = arr_gray.astype(np.uint8)
            if arr.shape[2] == 4:
                alpha = arr[..., 3]
            else:
                alpha = np.full(arr_gray.shape, 255, dtype=np.uint8)
            arr = np.stack([arr_gray, arr_gray, arr_gray, alpha], axis=-1)
        if (cmin, cmax) == (0, 255):
            arr_normed = arr
        else:
            if arr.shape[2] == 3:
                arr_normed = ((arr - cmin) * amp).clip(0, 255).astype(np.uint8)
            else:
                arr_normed = arr.copy()
                if is_gray:
                    sl = slice(None)
                else:
                    sl = (slice(None), slice(None), slice(None, 3))
                arr_normed[sl] = ((arr[sl] - cmin) * amp).clip(0, 255).astype(np.uint8)
        return arr_normed

    def as_gray(self) -> ChannelInfo:
        return ChannelInfo(
            name=self.name,
            clim=self.clim,
            colormap=Colormap("gray"),
            channel_index=self.channel_index,
        )

    @classmethod
    def from_channel(
        cls,
        idx: int,
        name: str,
        channel: model_meta.ImageChannel,
    ) -> ChannelInfo:
        input_clim = channel.contrast_limits
        if input_clim is None:
            raise ValueError("Contrast limits are not set.")
        if channel.colormap is None:
            colormap = Colormap(f"cmap:{DEFAULT_COLORMAPS[idx % 6]}")
        else:
            colormap = Colormap(channel.colormap)
        return cls(
            name=name,
            channel_index=idx,
            colormap=colormap,
            clim=channel.contrast_limits,
        )


class ImageTuple(NamedTuple):
    """A layer of image and its visibility."""

    arr: NDArray[np.number]
    visible: bool = True


DEFAULT_COLORMAPS = ["green", "magenta", "cyan", "yellow", "red", "blue"]


def force_int(idx: Any) -> int:
    if isinstance(idx, int):
        return idx
    if hasattr(idx, "__index__"):
        return idx.__index__()
    warnings.warn(f"Cannot convert {idx} to int, using 0 instead.")
    return 0


def update_meta(meta0: model_meta.ImageMeta, meta: model_meta.ImageMeta):
    if meta.rois:
        meta0.rois = meta.rois
    if meta.axes:
        meta0.axes = meta.axes
    if meta.is_rgb:
        meta0.is_rgb = meta.is_rgb
        meta0.interpolation = "linear"
    if meta.channel_axis is not None:
        meta0.channel_axis = meta.channel_axis
    if meta.current_indices:
        meta0.current_indices = meta.current_indices
    if meta.channels:
        meta0.channels = meta.channels
    if meta.current_roi:
        meta0.current_roi = meta.current_roi
    if meta.unit is not None:
        meta0.unit = meta.unit
    if meta.interpolation:
        meta0.interpolation = meta.interpolation
    if meta.play_setting is not None:
        meta0.play_setting = meta.play_setting
    meta0.current_roi_index = meta.current_roi_index
    meta0.skip_image_rerendering = meta.skip_image_rerendering
    return None


def channel_names(meta: model_meta.ImageMeta, nchannels: int) -> list[str]:
    if meta.channel_axis is None:
        names = [""]
    elif meta.axes is None:
        names = [f"Ch-{i}" for i in range(nchannels)]
    else:
        names = [meta.axes[meta.channel_axis].get_label(i) for i in range(nchannels)]
    return names


def physical_info(xpix: float, axis: model_meta.DimAxis) -> str:
    xpos = xpix * axis.scale + axis.origin
    digit = digits_for_scale(axis.scale)
    if axis.unit:
        return f"{int(xpix)} ({xpos:.{digit}f} {axis.unit})"
    else:
        return f"{int(xpix)} ({xpos:.{digit}f})"


def fourier_info(kx: float, axis: model_meta.DimAxis) -> str:
    if kx == 0:
        wlen = float("inf")
    else:
        wlen = axis.scale / kx
    digit = digits_for_scale(axis.scale)
    if axis.unit:
        return f"{kx:.2f} ({wlen:.{digit}f} /c)"
    else:
        return f"{kx:.2f} ({wlen:.{digit}f} {axis.unit}/c)"


def digits_for_scale(scale: float) -> int:
    if scale < 10:
        return -math.floor(math.log10(scale)) + 1
    else:
        return 0


# copied from `ndv`
def human_readable_size(nbytes: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB"]
    for unit in units:
        if nbytes < 1024:
            return f"{nbytes:.2f}".rstrip("0").rstrip(".") + unit
        nbytes /= 1024.0
    return f"{nbytes:.2f}YB"  # In case nbytes is extremely large


@dataclasses.dataclass
class ImageViewConfigs:
    default_stick_to_grid: bool = dataclasses.field(default=True)
    roi_handle_size: int = dataclasses.field(default=5, metadata={"min": 1, "max": 10})
    default_show_all: bool = dataclasses.field(default=True)
    default_show_labels: bool = dataclasses.field(default=True)
