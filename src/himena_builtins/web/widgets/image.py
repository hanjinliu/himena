"""Image viewers of the web backend.

The current slice is rendered to an 8-bit image on the server and shown with
`ui.image` (as a PNG file). Other dimensions are selected with the sliders.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Callable

import numpy as np
from cmap import Colormap
from nicegui import ui
from nicegui.events import GenericEventArguments, ValueChangeEventArguments

from himena.consts import StandardType
from himena.data_wrappers import ArrayWrapper, wrap_array
from himena.plugins import validate_protocol
from himena.standards import model_meta, roi
from himena.types import WidgetDataModel
from himena_builtins._image_utils import (
    ChannelInfo,
    ImageTuple,
    channel_names,
    force_int,
    fourier_info,
    human_readable_size,
    physical_info,
    quick_min_max,
    update_meta,
)
from himena_builtins.web.widgets._image import (
    INTERP_LINEAR,
    INTERP_NEAREST,
    apply_colormap,
    to_pil_image,
)
from himena_builtins.web.widgets.text import _small_select

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from himena.widgets import MainWindow

_COMPLEX_MODES = ["Real", "Imag", "Abs", "Log Abs", "Phase"]
_CHANNEL_MODES = ["Comp.", "Mono", "Gray"]
_RGB_MODES = ["Color", "Gray"]

# emits the mouse position in the image element and the size of the element
_JS_MOUSE_POSITION = (
    "(e) => { const r = e.currentTarget.getBoundingClientRect(); "
    "emit(e.clientX - r.left, e.clientY - r.top, r.width, r.height); }"
)


class _AxisSlider(ui.element):
    """A slider of one axis: "name [------o----] 3/10"."""

    def __init__(self, size: int, on_moved: Callable[[], Any]):
        super().__init__("div")
        self.classes("himena-dims-slider-row")
        self._axis = model_meta.DimAxis(name="")
        self._on_moved = on_moved
        with self:
            self._name_label = ui.label("").classes("himena-dims-slider-name")
            self._slider = ui.slider(
                min=0, max=max(size - 1, 0), step=1, value=0, on_change=self._on_change
            ).props("dense")
            self._slider.classes("himena-dims-slider-bar")
            self._index_label = ui.label("").classes("himena-dims-slider-index")
        # update the image while dragging, but not for every step of the slider
        self._slider.on("update:model-value", self._on_dragged, throttle=0.1)
        self._update_index_label()

    @property
    def value(self) -> int:
        return int(self._slider.value or 0)

    @property
    def maximum(self) -> int:
        return int(self._slider._props["max"])

    def set_value(self, value: int) -> None:
        self._slider.set_value(int(value))

    def set_size(self, size: int) -> None:
        self._slider._props["max"] = max(size - 1, 0)
        if self.value > size - 1:
            self._slider.set_value(max(size - 1, 0))
        self._slider.update()
        self._update_index_label()

    def update_from_axis(self, axis: model_meta.DimAxis) -> None:
        self._axis = axis
        self._name_label.set_text(axis.name)

    def to_axis(self) -> model_meta.DimAxis:
        return self._axis

    def _update_index_label(self) -> None:
        self._index_label.set_text(f"{self.value}/{self.maximum}")

    def _on_change(self, e: ValueChangeEventArguments) -> None:
        self._update_index_label()

    def _on_dragged(self, e: GenericEventArguments) -> None:
        self._on_moved()


class _DimsSlider(ui.element):
    """Sliders of the dimensions other than (y, x)."""

    def __init__(self, on_change: Callable[[tuple[int, ...]], Any]):
        super().__init__("div")
        self.classes("himena-dims-slider")
        self._sliders: list[_AxisSlider] = []
        self._yx_axes = [model_meta.DimAxis(name="y"), model_meta.DimAxis(name="x")]
        self._rgb_axis: model_meta.DimAxis | None = None
        self._on_change = on_change
        self._last_value: tuple[int, ...] = ()

    def count(self) -> int:
        return len(self._sliders)

    def maximums(self) -> tuple[int, ...]:
        return tuple(sl.maximum for sl in self._sliders)

    def set_dimensions(
        self,
        shape: tuple[int, ...],
        axes: list[model_meta.DimAxis] | None = None,
        is_rgb: bool = False,
    ) -> None:
        ndim_rem = len(shape) - 3 if is_rgb else len(shape) - 2
        while len(self._sliders) > ndim_rem:
            self._sliders.pop().delete()
        for slider, size in zip(self._sliders, shape):
            slider.set_size(size)
        with self:
            for i in range(len(self._sliders), ndim_rem):
                self._sliders.append(_AxisSlider(shape[i], self._emit))
        if axes is None:
            axes = [model_meta.DimAxis(name=f"axis {i}") for i in range(len(shape))]
        for axis, slider in zip(axes, self._sliders):
            slider.update_from_axis(axis)
        yx = list(axes[ndim_rem : ndim_rem + 2])
        if len(yx) == 2:
            self._yx_axes = yx
        self._rgb_axis = (
            axes[ndim_rem + 2] if is_rgb and len(axes) > ndim_rem + 2 else None
        )
        self.set_visibility(ndim_rem > 0)

    def set_axis_names(self, names: list[str]) -> None:
        for name, slider in zip(names, self._sliders):
            slider.update_from_axis(slider.to_axis().model_copy(update={"name": name}))

    def axis_names(self) -> list[str]:
        return [slider.to_axis().name for slider in self._sliders]

    def to_dim_axes(self) -> list[model_meta.DimAxis]:
        return [slider.to_axis() for slider in self._sliders] + list(self._yx_axes)

    def value(self) -> tuple[int, ...]:
        return tuple(slider.value for slider in self._sliders)

    def set_value(self, value: tuple[int, ...]) -> None:
        """Set the value without calling the callback."""
        for slider, v in zip(self._sliders, value):
            slider.set_value(int(v))
        self._last_value = self.value()

    def _emit(self) -> None:
        value = self.value()
        if value != self._last_value:
            self._last_value = value
            self._on_change(value)


class WebImageViewBase(ui.element):
    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.classes("himena-image-view")
        self._himena_ui = himena_ui
        with self:
            with ui.element("div").classes("himena-image-box"):
                self._image = ui.image().props("fit=contain no-spinner no-transition")
                self._image.classes("himena-image himena-pixelated")
            self._dims_slider = _DimsSlider(self._slider_changed)
        self._dims_slider.set_visibility(False)
        self._image.on(
            "mousemove",
            self._on_mouse_moved,
            throttle=0.05,
            js_handler=_JS_MOUSE_POSITION,
        )
        self._image.on("mouseleave", lambda: self._on_hovered(None))

        self._control = self._make_control_widget()
        self._arr: ArrayWrapper | None = None
        self._is_modified = False
        self._is_editable = True
        self._current_image_slices: list[ImageTuple] | None = None
        self._image_shape: tuple[int, int] = (0, 0)
        self._is_rgb = False
        self._channel_axis: int | None = None
        self._channels: list[ChannelInfo] = [ChannelInfo(name="")]
        self._model_type: str = StandardType.IMAGE
        self._pixel_unit: str = "a.u."
        self._extension_default: str = ".png"
        self._play_setting: model_meta.ImagePlaySetting | None = None
        # ROIs are not shown, but kept in the model
        self._rois: roi.RoiListModel | Callable[[], roi.RoiListModel] = (
            roi.RoiListModel()
        )
        self._current_roi: roi.RoiModel | None = None
        self._current_roi_index: int | None = None

    # ------------------------------------------------------------------ protocol

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        self._model_type = model.type
        arr = wrap_array(model.value)
        is_initialized = self._arr is not None
        is_same_dimensionality = is_initialized and arr.ndim == self._arr.ndim
        is_same_array = is_initialized and (self._arr.arr is model.value)
        meta0 = model_meta.ImageMeta(
            axes=arr.infer_axes(),
            channels=[model_meta.ImageChannel(colormap=self._default_colormap().name)],
            interpolation="nearest",
            is_rgb=False,
            unit="a.u.",
        )
        self._arr = arr
        if isinstance(meta := model.metadata, model_meta.ImageMeta):
            update_meta(meta0, meta)
        self._is_rgb = meta0.is_rgb
        sl_old = self._dims_slider.value() if is_initialized else None
        sl_0 = self._calc_current_indices(arr, meta0, is_same_dimensionality)
        is_sl_same = sl_0 == sl_old

        # update sliders
        if not is_same_array:
            self._dims_slider.set_dimensions(arr.shape, meta0.axes, is_rgb=self._is_rgb)
        elif meta0.axes:
            self._dims_slider.set_axis_names([axis.name for axis in meta0.axes])
        self._dims_slider.set_value(sl_0)

        # update channel info
        if meta0.channel_axis is None or meta0.is_rgb:
            nchannels = 1
        else:
            nchannels = arr.shape[meta0.channel_axis]
        self._channel_axis = None if meta0.is_rgb else meta0.channel_axis
        self._control.update_rgb_channel_dtype(self._is_rgb, nchannels, arr.dtype)
        self._init_channels(meta0, nchannels)

        if is_same_array and is_sl_same and self._current_image_slices is not None:
            img_slices = self._current_image_slices
        else:
            img_slices = self._get_image_slices(sl_0, nchannels)
        self._update_channels(meta0, img_slices, nchannels)
        if not meta0.skip_image_rerendering or self._current_image_slices is None:
            self._set_image_slices(img_slices)

        # other settings
        self._rois = meta0.rois
        self._current_roi = meta0.current_roi
        self._current_roi_index = meta0.current_roi_index
        self._control.set_interpolation(meta0.interpolation == "linear")
        self._pixel_unit = meta0.unit or ""
        if ext_default := model.extension_default:
            self._extension_default = ext_default
        if meta0.play_setting is not None:
            self._play_setting = meta0.play_setting
        self._set_hover_info(self._default_hover_info())

    @validate_protocol
    def update_value(self, val):
        arr = wrap_array(val)
        if self._arr is None or arr.shape != self._arr.shape:
            raise ValueError(
                "`update_value` does not support updating the array shape. Please use "
                "`update_model` with `WidgetDataModel` instead."
            )
        self._arr = arr
        self._reset_image()
        self._set_hover_info(self._default_hover_info())

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        assert self._arr is not None
        channels = [
            model_meta.ImageChannel(contrast_limits=ch.clim, colormap=ch.colormap.name)
            for ch in self._channels
        ]
        current_indices = self._dims_slider.value()
        axes = self._dims_slider.to_dim_axes()
        if self._is_rgb:
            axes.append(self._dims_slider._rgb_axis or model_meta.DimAxis(name="RGB"))
        return WidgetDataModel(
            value=self._arr.arr,
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=model_meta.ImageMeta(
                current_indices=current_indices + (None, None),
                axes=axes,
                channels=channels,
                channel_axis=self._channel_axis,
                current_roi=self._current_roi,
                current_roi_index=self._current_roi_index,
                rois=self._rois,
                is_rgb=self._is_rgb,
                interpolation="linear" if self._control.interpolation else "nearest",
                play_setting=self._play_setting,
                unit=self._pixel_unit,
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 400

    @validate_protocol
    def is_modified(self) -> bool:
        return self._is_modified

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._is_modified = value

    @validate_protocol
    def is_editable(self) -> bool:
        return self._is_editable

    @validate_protocol
    def set_editable(self, editable: bool):
        self._is_editable = editable

    @validate_protocol
    def control_widget(self) -> ui.element:
        return self._control

    # ------------------------------------------------------------------ public

    @property
    def image(self) -> ui.image:
        """The image element showing the current slice."""
        return self._image

    @property
    def dims_slider(self) -> _DimsSlider:
        return self._dims_slider

    def current_channel(
        self, slider_value: tuple[int, ...] | None = None
    ) -> ChannelInfo:
        """The channel of the current slice."""
        if slider_value is None:
            slider_value = self._dims_slider.value()
        if self._channel_axis is not None and self._channel_axis < len(slider_value):
            return self._channels[slider_value[self._channel_axis]]
        return self._channels[0]

    def set_indices(self, *indices: int) -> None:
        """Set the indices of the dimension sliders."""
        self._dims_slider.set_value(tuple(indices))
        self._slider_changed(self._dims_slider.value())

    # ------------------------------------------------------------------ to override

    def _make_control_widget(self) -> _ImageViewControlBase:
        raise NotImplementedError

    def _default_colormap(self) -> Colormap:
        raise NotImplementedError

    def _composite(self, imgs: list[ImageTuple]) -> NDArray[np.uint8] | None:
        """Make the RGBA image to show."""
        raise NotImplementedError

    # ------------------------------------------------------------------ image

    def _calc_current_indices(
        self,
        arr_new: ArrayWrapper,
        meta0: model_meta.ImageMeta,
        is_same_dimensionality: bool,
    ) -> tuple[int, ...]:
        ndim_rem = arr_new.ndim - 3 if meta0.is_rgb else arr_new.ndim - 2
        if meta0.current_indices is not None:
            sl_0 = tuple(force_int(_i) for _i in meta0.current_indices[:ndim_rem])
        elif is_same_dimensionality:
            sl_0 = self._dims_slider.value()
        else:
            if meta0.axes:
                axis_names = [axis.name for axis in meta0.axes][:ndim_rem]
                sl_0 = tuple(
                    size // 2 if aname.lower() == "z" else 0
                    for aname, size in zip(axis_names, arr_new.shape)
                )
            else:
                sl_0 = (0,) * ndim_rem
        return tuple(
            min(max(0, s), size - 1) for s, size in zip(sl_0, arr_new.shape[:ndim_rem])
        )

    def _init_channels(self, meta: model_meta.ImageMeta, nchannels: int):
        if len(meta.channels) != nchannels:
            ch0 = meta.channels[0]
            channels = [
                ch0.model_copy(update={"colormap": None, "contrast_limits": (0, 1)})
                for _ in range(nchannels)
            ]
        else:
            channels = [
                ch.model_copy(update={"contrast_limits": (0, 1)})
                for ch in meta.channels
            ]
        names = channel_names(meta, nchannels)
        self._channels = [
            ChannelInfo.from_channel(i, names[i], c) for i, c in enumerate(channels)
        ]

    def _update_channels(
        self,
        meta: model_meta.ImageMeta,
        img_slices: list[ImageTuple],
        nchannels: int,
    ):
        if len(meta.channels) != nchannels:
            ch0 = meta.channels[0]
            ch0.contrast_limits = self._clim_for_ith_channel(img_slices, 0)
            channels = [
                ch0.model_copy(update={"colormap": None}) for _ in range(nchannels)
            ]
        else:
            channels = meta.channels
            for i, ch in enumerate(channels):
                if ch.contrast_limits is None:
                    ch.contrast_limits = self._clim_for_ith_channel(img_slices, i)
        names = channel_names(meta, nchannels)
        self._channels = [
            ChannelInfo.from_channel(i, names[i], c) for i, c in enumerate(channels)
        ]
        if len(self._channels) == 1 and channels[0].colormap is None:
            self._channels[0].colormap = self._default_colormap()

    def _clim_for_ith_channel(self, img_slices: list[ImageTuple], ith: int):
        return quick_min_max(img_slices[ith].arr)

    def _get_image_slice_for_channel(self, value: tuple[int, ...]) -> NDArray:
        return self._arr.get_slice(tuple(value))

    def _get_image_slices(
        self, value: tuple[int, ...], nchannels: int
    ) -> list[ImageTuple]:
        return [ImageTuple(self._get_image_slice_for_channel(value))]

    def _set_image_slices(self, imgs: list[ImageTuple]) -> None:
        self._current_image_slices = imgs
        rgba = self._composite(imgs)
        if rgba is None:
            rgba = np.zeros(imgs[0].arr.shape[:2] + (4,), dtype=np.uint8)
        self._image_shape = rgba.shape[:2]
        self._image.set_source(to_pil_image(rgba))

    def _reset_image(self) -> None:
        if self._arr is None:
            return
        imgs = self._get_image_slices(self._dims_slider.value(), len(self._channels))
        self._set_image_slices(imgs)

    def _slider_changed(self, value: tuple[int, ...]) -> None:
        if self._arr is None:
            return
        self._set_image_slices(self._get_image_slices(value, len(self._channels)))

    def _update_image_visibility(self, visible: list[bool]) -> None:
        slices = self._current_image_slices
        if slices is None:
            return
        for i, vis in enumerate(visible):
            if i < len(slices):
                slices[i] = ImageTuple(slices[i].arr, vis)
        self._set_image_slices(slices)

    def _set_smooth(self, smooth: bool) -> None:
        if smooth:
            self._image.classes(remove="himena-pixelated")
        else:
            self._image.classes(add="himena-pixelated")

    # ------------------------------------------------------------------ hover info

    def _on_mouse_moved(self, e: GenericEventArguments) -> None:
        """Convert the mouse position in the element to the image coordinates."""
        x, y, width, height = (float(a) for a in e.args)
        ny, nx = self._image_shape
        if nx == 0 or ny == 0 or width <= 0 or height <= 0:
            return self._on_hovered(None)
        # the image is fit to the element, keeping the aspect ratio ("contain")
        scale = min(width / nx, height / ny)
        x0 = (width - nx * scale) / 2
        y0 = (height - ny * scale) / 2
        self._on_hovered(((x - x0) / scale, (y - y0) / scale))

    def _on_hovered(self, pos: tuple[float, float] | None) -> None:
        if pos is None or self._current_image_slices is None or self._arr is None:
            self._set_hover_info(self._default_hover_info())
            return
        x, y = pos
        ix, iy = math.floor(x), math.floor(y)
        idx = self.current_channel().channel_index or 0
        if idx >= len(self._current_image_slices):
            idx = 0
        cur_img = self._current_image_slices[idx]
        ny, nx, *_ = cur_img.arr.shape
        if not (0 <= iy < ny and 0 <= ix < nx):
            self._set_hover_info(self._default_hover_info())
            return
        if not cur_img.visible:
            self._set_hover_info(f"x={x:.1f}, y={y:.1f} (invisible)")
            return
        intensity = cur_img.arr[iy, ix]
        if isinstance(intensity, np.ndarray) or self._arr.dtype.kind == "b":
            _int = str(intensity)
        else:
            fmt = ".3g" if self._arr.dtype.kind in "fc" else ".0f"
            try:
                _int = format(intensity, fmt)
            except (TypeError, ValueError):
                _int = str(intensity)
        if self._pixel_unit:
            _int += f" [{self._pixel_unit}]"
        yaxis, xaxis = self._dims_slider._yx_axes
        if self._model_type == StandardType.IMAGE_FOURIER:
            kx = (ix - nx // 2) / nx
            ky = (iy - ny // 2) / ny
            angle = math.degrees(math.atan2(ky, kx))
            self._set_hover_info(
                f"kx={fourier_info(kx, xaxis)}, ky={fourier_info(ky, yaxis)}, "
                f"theta={angle:.1f} value={_int}"
            )
        else:
            xinfo = physical_info(ix, xaxis)
            yinfo = physical_info(iy, yaxis)
            self._set_hover_info(f"x={xinfo}, y={yinfo}, value={_int}")

    def _set_hover_info(self, text: str) -> None:
        self._control.set_hover_info(text)

    def _default_hover_info(self) -> str:
        if self._arr is None:
            return ""
        nbytes = self._arr.nbytes
        return f"{self._arr.shape}, {self._arr.dtype}, {human_readable_size(nbytes)}"


class WebImageView(WebImageViewBase):
    """The built-in n-D image viewer widget.

    The current 2D slice of the image is shown, fit to the window.

    - For multi-dimensional images, dimension sliders are shown below the image.
    - For multi-channel images, the channel composition mode can be selected in the
      control widget. Toggle switches for each channel are next to it.
    - The auto contrast button sets the contrast limits of the current channel to the
      range of the current slice.
    - The pixel value under the mouse cursor is shown in the control widget.
    """

    __himena_widget_id__ = "builtins:WebImageView"
    __himena_display_name__ = "Built-in Image Viewer"
    _control: WebImageViewControl

    def _make_control_widget(self) -> WebImageViewControl:
        return WebImageViewControl(self)

    def _default_colormap(self) -> Colormap:
        return Colormap("gray")

    def _update_channels(self, meta, img_slices, nchannels):
        super()._update_channels(meta, img_slices, nchannels)
        self._control.set_channels(self._channels)

    def _get_image_slices(
        self, value: tuple[int, ...], nchannels: int
    ) -> list[ImageTuple]:
        if self._channel_axis is None:
            return super()._get_image_slices(value, nchannels)
        img_slices = []
        check_states = self._control.channel_visibility()
        for i in range(nchannels):
            vis = i >= len(check_states) or check_states[i]
            sl = list(value)
            sl[self._channel_axis] = i
            img_slices.append(ImageTuple(self._get_image_slice_for_channel(sl), vis))
        return img_slices

    def _clim_for_ith_channel(self, img_slices: list[ImageTuple], ith: int):
        ar0 = img_slices[ith].arr
        if ar0.dtype.kind == "c":
            ar0 = self._control.complex_transform(ar0)
        return quick_min_max(ar0)

    def _composite(self, imgs: list[ImageTuple]) -> NDArray[np.uint8] | None:
        layers = []
        is_gray = self._control.is_gray_mode()
        for imtup, ch in zip(imgs, self._channels):
            if not imtup.visible:
                continue
            rgba = None
            if not self._is_rgb:
                arr = imtup.arr
                if arr.dtype.kind == "c":
                    arr = self._control.complex_transform(arr)
                cmap = Colormap("gray") if is_gray else ch.colormap
                rgba = apply_colormap(arr, ch.clim, cmap)
            if rgba is None:
                rgba = ch.transform_image(
                    imtup.arr,
                    complex_transform=self._control.complex_transform,
                    is_rgb=self._is_rgb,
                    is_gray=is_gray,
                )
            if rgba is not None:
                layers.append(np.asarray(rgba))
        return _blend_additive(layers)


class WebImageLabelView(WebImageViewBase):
    """The built-in n-D image label viewer widget.

    Unlike the image viewer, this widget shows the image labels with discrete colors.
    """

    __himena_widget_id__ = "builtins:WebImageLabelView"
    __himena_display_name__ = "Built-in Image Label Viewer"
    _control: WebImageLabelViewControl

    def _make_control_widget(self) -> WebImageLabelViewControl:
        return WebImageLabelViewControl(self)

    def _default_colormap(self) -> Colormap:
        return Colormap("gnuplot:rainbow")

    def _composite(self, imgs: list[ImageTuple]) -> NDArray[np.uint8] | None:
        opacity = self._control.opacity
        layers = []
        for imtup, ch in zip(imgs, self._channels):
            rgba = ch.transform_labels(imtup.arr, opacity=opacity)
            if rgba is not None:
                layers.append(np.asarray(rgba))
        return _blend_over(layers)


def _blend_additive(layers: list[NDArray[np.uint8]]) -> NDArray[np.uint8] | None:
    """Blend images: the first one is normal and the others are additive."""
    if len(layers) == 0:
        return None
    if len(layers) == 1:
        return layers[0]
    rgb = np.zeros(layers[0].shape[:2] + (3,), dtype=np.uint16)
    alpha = np.zeros(layers[0].shape[:2], dtype=np.uint8)
    for layer in layers:
        rgb += layer[..., :3]
        if layer.shape[2] == 4:
            np.maximum(alpha, layer[..., 3], out=alpha)
        else:
            alpha[:] = 255
    out = np.empty(rgb.shape[:2] + (4,), dtype=np.uint8)
    out[..., :3] = np.minimum(rgb, 255)
    out[..., 3] = alpha
    return out


def _blend_over(layers: list[NDArray[np.uint8]]) -> NDArray[np.uint8] | None:
    """Blend RGBA images by the "over" operator."""
    if len(layers) == 0:
        return None
    if len(layers) == 1:
        return layers[0]
    out = layers[0].astype(np.float32) / 255
    for layer in layers[1:]:
        src = layer.astype(np.float32) / 255
        a_src = src[..., 3:4]
        a_dst = out[..., 3:4]
        a_out = a_src + a_dst * (1 - a_src)
        rgb = src[..., :3] * a_src + out[..., :3] * a_dst * (1 - a_src)
        out[..., :3] = np.divide(rgb, a_out, out=np.zeros_like(rgb), where=a_out > 0)
        out[..., 3:4] = a_out
    return (out * 255).round().astype(np.uint8)


class _ImageViewControlBase(ui.element):
    def __init__(self, view: WebImageViewBase):
        super().__init__("div")
        self.classes("himena-control himena-image-control")
        self._view = view
        with self:
            self._hover_info = ui.label("").classes("himena-image-hover-info")
            self._add_widgets()
            self._interp_btn = ui.button(
                on_click=self._toggle_interpolation, color=None
            )
            self._interp_btn.props("flat dense size=sm").classes(
                "himena-control-button"
            )
            self._interp_btn.tooltip("Toggle interpolation mode")
            with self._interp_btn:
                self._interp_icon = ui.html(INTERP_NEAREST, sanitize=False)
        self._interpolation = False

    def _add_widgets(self) -> None:
        pass

    @property
    def interpolation(self) -> bool:
        return self._interpolation

    def set_interpolation(self, smooth: bool) -> None:
        self._interpolation = smooth
        self._interp_icon.set_content(INTERP_LINEAR if smooth else INTERP_NEAREST)
        self._view._set_smooth(smooth)

    def _toggle_interpolation(self) -> None:
        self.set_interpolation(not self._interpolation)

    def set_hover_info(self, text: str) -> None:
        self._hover_info.set_text(text)

    def update_rgb_channel_dtype(self, is_rgb: bool, nchannels: int, dtype) -> None:
        pass

    def toggle_channel(self, ith: int) -> None:
        pass


class WebImageViewControl(_ImageViewControlBase):
    _view: WebImageView

    def _add_widgets(self) -> None:
        self._image_type = "single"
        self._cmp_mode = _small_select(
            _COMPLEX_MODES, "Abs", "Method to display complex data",
            on_change=lambda e: self._view._reset_image(),
        )  # fmt: skip
        self._chn_vis = ui.element("div").classes("himena-channel-toggles")
        self._chn_switches: list[ui.checkbox] = []
        self._chn_mode = _small_select(
            [""], "", "Method to display multi-channel data",
            on_change=self._on_channel_mode_change,
        )  # fmt: skip
        self._cmp_mode.set_visibility(False)
        self._chn_mode.set_visibility(False)
        self._chn_vis.set_visibility(False)

    def update_rgb_channel_dtype(self, is_rgb: bool, nchannels: int, dtype) -> None:
        dtype = np.dtype(dtype)
        if is_rgb:
            kind = "rgb"
        elif nchannels > 1:
            kind = "multi"
        else:
            kind = "single"
        if kind != self._image_type:
            with self._chn_mode.handler_suppressed():
                if kind == "rgb":
                    self._chn_mode.set_options(_RGB_MODES, value=_RGB_MODES[0])
                elif kind == "multi":
                    self._chn_mode.set_options(_CHANNEL_MODES, value=_CHANNEL_MODES[0])
                else:
                    self._chn_mode.set_options([""], value="")
            self._image_type = kind
        self._chn_mode.set_visibility(kind != "single")
        self._chn_vis.set_visibility(kind == "multi" and self._is_composite())
        self._cmp_mode.set_visibility(dtype.kind == "c")

    def set_channels(self, channels: list[ChannelInfo]) -> None:
        """Update the channel toggles."""
        if self._image_type != "multi":
            return
        old = [sw.value for sw in self._chn_switches]
        names = [ch.name for ch in channels]
        if [sw.text for sw in self._chn_switches] == names:
            return
        self._chn_vis.clear()
        self._chn_switches.clear()
        with self._chn_vis:
            for i, ch in enumerate(channels):
                value = old[i] if i < len(old) else True
                sw = ui.checkbox(ch.name, value=value).props("dense size=xs")
                sw.classes("himena-channel-toggle")
                sw.style(f"--himena-channel-color: {ch.colormap(0.5).hex}")
                sw.on_value_change(self._on_channel_visibility_change)
                self._chn_switches.append(sw)

    def channel_visibility(self) -> list[bool]:
        caxis = self._view._channel_axis
        if caxis is None:
            return [True]
        if self._is_composite():
            return [bool(sw.value) for sw in self._chn_switches]
        nch = len(self._view._channels)
        sl = self._view._dims_slider.value()
        ith = sl[caxis] if caxis < len(sl) else 0
        return [i == ith for i in range(nch)]

    def toggle_channel(self, ith: int) -> None:
        """Toggle the visibility of the ith (1-based) channel (all for 0)."""
        if not self._chn_switches or not self._is_composite():
            return
        if ith == 0:
            for sw in self._chn_switches:
                sw.set_value(True)
        elif 0 < ith <= len(self._chn_switches):
            sw = self._chn_switches[ith - 1]
            sw.set_value(not sw.value)

    def is_gray_mode(self) -> bool:
        return self._chn_mode.value == "Gray"

    def _is_composite(self) -> bool:
        return self._chn_mode.value == "Comp."

    def complex_transform(self, arr: np.ndarray) -> np.ndarray:
        mode = self._cmp_mode.value
        if mode == "Real":
            return arr.real
        if mode == "Imag":
            return arr.imag
        if mode == "Abs":
            return np.abs(arr)
        if mode == "Log Abs":
            return np.log(np.abs(arr) + 1e-6)
        if mode == "Phase":
            return np.angle(arr)
        return arr

    def _on_channel_mode_change(self, e: ValueChangeEventArguments) -> None:
        self._chn_vis.set_visibility(
            self._image_type == "multi" and self._is_composite()
        )
        self._view._update_image_visibility(self.channel_visibility())

    def _on_channel_visibility_change(self, e: ValueChangeEventArguments) -> None:
        self._view._update_image_visibility(self.channel_visibility())


class WebImageLabelViewControl(_ImageViewControlBase):
    _view: WebImageLabelView

    def _add_widgets(self) -> None:
        ui.label("opacity").classes("himena-image-opacity-label")
        self._opacity = ui.slider(min=0.0, max=1.0, step=0.01, value=0.6)
        self._opacity.props("dense").classes("himena-image-opacity")
        self._opacity.tooltip("Opacity of the label colors")
        self._opacity.on("update:model-value", self._on_opacity_change, throttle=0.1)

    @property
    def opacity(self) -> float:
        return float(self._opacity.value)

    def _on_opacity_change(self, e: GenericEventArguments) -> None:
        self._view._reset_image()
