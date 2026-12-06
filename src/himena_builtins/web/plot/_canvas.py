"""Plot widgets of the web backend, and the matplotlib backend for them.

The figure is drawn by the Agg renderer of matplotlib in the server and shown as an
image in the browser. The mouse events of the browser are passed to matplotlib by the
core of its WebAgg backend, so that the navigation toolbar (pan, zoom, home, back and
forward), the rotation of 3D axes and the event callbacks of matplotlib work as in
the desktop backends.

The browser asks for a new image only after the previous one is shown, so that the
images are not piled up while the figure is redrawn many times (e.g. during panning).

This module is also a matplotlib backend (`module://himena_builtins.web.plot._canvas`),
with which `plt.show()` adds the figures to the current main window.
"""

from __future__ import annotations

import base64
from io import BytesIO
import itertools
from pathlib import Path
from typing import Any, Callable
import warnings

import matplotlib
from matplotlib.backends import backend_webagg_core as _core
from matplotlib.figure import Figure
from nicegui import ui
from nicegui.element import Element
from nicegui.events import GenericEventArguments

import matplotlib.style
from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards import plotting as hplt
from himena.standards.model_meta import DimAxis
from himena.types import DropResult, WidgetDataModel
from himena_builtins._mpl import (
    TIGHT_LAYOUT_PAD,
    MatplotlibCanvasConfigs,
    convert_plot_layout,
    convert_plot_model,
    update_model_axis_by_mpl,
)
from himena_builtins.web.widgets._table import icon_button

MPL_ICON_PATH = Path(matplotlib.get_data_path()) / "images"
_FIGURE_NUMBERS = itertools.count(1)


class FigureCanvasHimenaWeb(_core.FigureCanvasWebAggCore):
    """Canvas that always sends full images (not the differences)."""

    def get_diff_image(self):
        # the browser replaces the whole image, so the diff mode cannot be used
        self._force_full = True
        return super().get_diff_image()


class FigureManagerHimenaWeb(_core.FigureManagerWebAgg):
    """Figure manager with the navigation toolbar of the WebAgg backend."""

    def __init__(self, canvas: FigureCanvasHimenaWeb, num: int):
        super().__init__(canvas, num)
        if self.toolbar is None:
            self.toolbar = _core.NavigationToolbar2WebAgg(canvas)


FigureCanvasHimenaWeb.manager_class = FigureManagerHimenaWeb


class _Socket:
    """Receives the messages of the figure manager (like a web socket)."""

    def __init__(self, element: MplCanvas):
        self._element = element

    def send_json(self, content: dict[str, Any]) -> None:
        self._element._on_manager_json(content)

    def send_binary(self, blob: bytes) -> None:
        self._element._on_manager_image(blob)


class MplCanvas(Element, component="mplcanvas.js"):
    """An element that shows a matplotlib figure and passes the mouse events to it."""

    def __init__(self, figure: Figure | None = None, *, tight_layout: bool = True):
        super().__init__()
        self._props["cursor"] = "default"
        self._props["drawRequest"] = 0
        self._tight_layout = tight_layout
        self._socket = _Socket(self)
        self._message = ""
        self._mode = ""
        self._history = (False, False)
        self._state_callbacks: list[Callable[[], Any]] = []
        self._canvas: FigureCanvasHimenaWeb | None = None
        self._manager: FigureManagerHimenaWeb | None = None
        self.classes("himena-mpl-canvas")
        self.on("mpl", self._on_message)
        self.set_figure(Figure() if figure is None else figure)

    @property
    def figure(self) -> Figure:
        """The matplotlib figure."""
        return self._canvas.figure

    @property
    def canvas(self) -> FigureCanvasHimenaWeb:
        """The matplotlib canvas."""
        return self._canvas

    @property
    def toolbar(self) -> _core.NavigationToolbar2WebAgg:
        """The matplotlib navigation toolbar (without its own GUI)."""
        return self._manager.toolbar

    @property
    def message(self) -> str:
        """The message of the toolbar (such as the cursor position)."""
        return self._message

    @property
    def mode(self) -> str:
        """The navigation mode, "PAN", "ZOOM" or "" (none)."""
        return self._mode

    @property
    def history(self) -> tuple[bool, bool]:
        """Whether the view can go back and forward."""
        return self._history

    def set_figure(self, figure: Figure) -> None:
        """Show another figure in this canvas."""
        if self._manager is not None:
            self._manager.remove_web_socket(self._socket)
        self._canvas = FigureCanvasHimenaWeb(figure)
        self._manager = FigureManagerHimenaWeb(self._canvas, next(_FIGURE_NUMBERS))
        self._manager.add_web_socket(self._socket)

    def on_state_change(self, callback: Callable[[], Any]) -> None:
        """Call `callback()` when the message, mode or history is changed."""
        self._state_callbacks.append(callback)

    def draw_idle(self) -> None:
        """Ask the browser to request a new image."""
        self._canvas.draw_idle()

    def apply_tight_layout(self) -> None:
        if self._tight_layout:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                self.figure.tight_layout(pad=TIGHT_LAYOUT_PAD)

    def to_png(self) -> bytes:
        """The figure as a PNG image."""
        with BytesIO() as buf:
            self.figure.savefig(buf, format="png")
            return buf.getvalue()

    def download(self, filename: str = "figure.png") -> None:
        """Let the browser download the figure as a PNG image."""
        ui.download(self.to_png(), filename)

    # ----------------------------------------------------------------- messages

    def _on_message(self, e: GenericEventArguments) -> None:
        """Handle a message from the browser."""
        content = e.args
        if not isinstance(content, dict) or "type" not in content:
            return
        kind = content["type"]
        self._manager.handle_json(content)
        if kind == "resize" or kind == "dblclick":
            self.apply_tight_layout()
            self.draw_idle()

    def _on_manager_json(self, content: dict[str, Any]) -> None:
        """Handle a message from matplotlib to the browser."""
        kind = content.get("type")
        if kind == "draw":
            self._props["drawRequest"] += 1
            self.update()
        elif kind == "refresh":
            self._canvas.handle_refresh(content)
        elif kind == "rubberband":
            box = [content["x0"], content["y0"], content["x1"], content["y1"]]
            self.run_method("rubberband", box)
        elif kind == "cursor":
            if self._props["cursor"] != content["cursor"]:
                self._props["cursor"] = content["cursor"]
                self.update()
        elif kind == "message":
            self._message = str(content.get("message", ""))
            self._emit_state()
        elif kind == "navigate_mode":
            mode = content.get("mode", "")
            self._mode = mode if mode in ("PAN", "ZOOM") else ""
            self._emit_state()
        elif kind == "history_buttons":
            self._history = (bool(content["Back"]), bool(content["Forward"]))
            self._emit_state()
        elif kind == "save":
            self.download()
        # "resize", "figure_label", "image_mode" and "capture_scroll" are not used

    def _on_manager_image(self, blob: bytes) -> None:
        url = "data:image/png;base64," + base64.b64encode(blob).decode()
        self.run_method("setImage", url)

    def _emit_state(self) -> None:
        for callback in self._state_callbacks:
            callback()


class MplToolbar(ui.element):
    """The navigation toolbar of a `MplCanvas`."""

    def __init__(self, canvas: MplCanvas):
        super().__init__()
        self._canvas = canvas
        self.classes("himena-mpl-toolbar")
        with self:
            self._message = ui.label("").classes("himena-mpl-message")
            with ui.element().classes("himena-table-tool-group"):
                icon_button(
                    MPL_ICON_PATH / "home.svg",
                    "Reset original view",
                    lambda: canvas.toolbar.home(),
                )
                self._back = icon_button(
                    MPL_ICON_PATH / "back.svg",
                    "Back to previous view",
                    lambda: canvas.toolbar.back(),
                )
                self._forward = icon_button(
                    MPL_ICON_PATH / "forward.svg",
                    "Forward to next view",
                    lambda: canvas.toolbar.forward(),
                )
            with ui.element().classes("himena-table-tool-group"):
                self._pan = icon_button(
                    MPL_ICON_PATH / "move.svg",
                    "Left button pans, right button zooms\n"
                    "x/y fixes axis, CTRL fixes aspect",
                    lambda: canvas.toolbar.pan(),
                )
                self._zoom = icon_button(
                    MPL_ICON_PATH / "zoom_to_rect.svg",
                    "Zoom to rectangle\nx/y fixes axis",
                    lambda: canvas.toolbar.zoom(),
                )
            with ui.element().classes("himena-table-tool-group"):
                icon_button(
                    MPL_ICON_PATH / "filesave.svg",
                    "Download the figure as a PNG image",
                    canvas.download,
                )
        canvas.on_state_change(self.sync)
        self.sync()

    def sync(self) -> None:
        canvas = self._canvas
        self._message.set_text(canvas.message)
        back, forward = canvas.history
        self._back.set_enabled(back)
        self._forward.set_enabled(forward)
        for button, mode in [(self._pan, "PAN"), (self._zoom, "ZOOM")]:
            if canvas.mode == mode:
                button.classes(add="himena-tool-active")
            else:
                button.classes(remove="himena-tool-active")


class _WebMplWidgetBase(ui.element):
    def __init__(self) -> None:
        super().__init__("div")
        self.classes("himena-mpl-widget")
        with self:
            self._canvas = MplCanvas()
        self._toolbar = MplToolbar(self._canvas)
        self._plot_models: Any = None
        self._modified = False
        self._cfg = MatplotlibCanvasConfigs()
        self._mode_initialized = False

    @property
    def figure(self) -> Figure:
        """The internal matplotlib figure object."""
        return self._canvas.figure

    @property
    def canvas(self) -> MplCanvas:
        """The canvas element."""
        return self._canvas

    @validate_protocol
    def control_widget(self) -> MplToolbar:
        return self._toolbar

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 320, 260

    @validate_protocol
    def is_modified(self) -> bool:
        return self._modified

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._modified = value

    def _figure_updated(self) -> None:
        if not self._mode_initialized:
            # start in the pan mode, except for 3D plots (dragging rotates them)
            self._mode_initialized = True
            if not any(ax.name == "3d" for ax in self.figure.axes):
                self._canvas.toolbar.pan()
        self._canvas.apply_tight_layout()
        self._canvas.draw_idle()


class WebMatplotlibCanvas(_WebMplWidgetBase):
    """A widget that displays a matplotlib figure itself.

    ## Basic Usage

    - Drag to pan (left button) or zoom (right button) the axes. The navigation mode
      can be changed in the toolbar.
    - Double-click the canvas to adjust the layout.
    """

    __himena_widget_id__ = "builtins:WebMatplotlibCanvas"
    __himena_display_name__ = "Matplotlib Canvas"

    @validate_protocol
    def update_model(self, model: WidgetDataModel) -> None:
        if not isinstance(model.value, Figure):
            raise ValueError(f"Unsupported model: {model.value!r}")
        if model.value is not self.figure:
            self._canvas.set_figure(model.value)
        self._figure_updated()

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(value=self.figure, type=self.model_type())

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.MPL_FIGURE


class WebModelMatplotlibCanvas(_WebMplWidgetBase):
    """A widget that displays himena standard plot models in a matplotlib figure.

    ## Basic Usage

    - Drag to pan (left button) or zoom (right button) the axes. The navigation mode
      can be changed in the toolbar.
    - Double-click the canvas to adjust the layout.
    """

    __himena_widget_id__ = "builtins:WebModelMatplotlibCanvas"
    __himena_display_name__ = "Built-in Plot Canvas"

    _plot_models: hplt.BaseLayoutModel | None

    @validate_protocol
    def update_model(self, model: WidgetDataModel) -> None:
        _assert_plot_model(model.value)
        with matplotlib.style.context(self._cfg.to_dict()):
            self._plot_models = convert_plot_layout(model.value, self.figure)
        self._figure_updated()

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        value = self._plot_models.model_copy()
        if isinstance(value, (hplt.SingleAxes, hplt.SingleAxes3D)):
            model_axes_ref = [value.axes]
        elif isinstance(value, hplt.layout.Layout1D):
            model_axes_ref = value.axes
        elif isinstance(value, hplt.layout.Grid):
            model_axes_ref = sum(value.axes, [])
        else:
            model_axes_ref = []  # not implemented
        for model_axes, mpl_axes in zip(model_axes_ref, self.figure.axes):
            update_model_axis_by_mpl(model_axes, mpl_axes)
        return WidgetDataModel(
            value=value,
            type=self.model_type(),
            extension_default=".plot.json",
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.PLOT

    @validate_protocol
    def update_configs(self, cfg: MatplotlibCanvasConfigs) -> None:
        self._cfg = cfg

    @validate_protocol
    def dropped_callback(self, model: WidgetDataModel) -> DropResult:
        if not (
            isinstance(model.value, hplt.BaseLayoutModel)
            and isinstance(self._plot_models, hplt.BaseLayoutModel)
        ):
            raise ValueError(
                f"Both models must be BaseLayoutModel, got {model.value!r} and "
                f"{self._plot_models!r}"
            )
        return DropResult(
            command_id="builtins:plot:concatenate-with", with_params={"others": [model]}
        )

    @validate_protocol
    def allowed_drop_types(self) -> list[str]:
        return [StandardType.PLOT]


class WebModelMatplotlibCanvasStack(_WebMplWidgetBase):
    """A widget that displays a stack of plots, switched by sliders.

    ## Basic Usage

    - Move the sliders under the canvas to switch the plot.
    - Drag to pan (left button) or zoom (right button) the axes.
    """

    __himena_widget_id__ = "builtins:WebModelMatplotlibCanvasStack"
    __himena_display_name__ = "Built-in Plot Canvas Stack"

    _plot_models: hplt.SingleStackedAxes | None

    def __init__(self) -> None:
        super().__init__()
        with self:
            self._dims = ui.element("div").classes("himena-mpl-dims")
        self._sliders: list[ui.slider] = []

    @validate_protocol
    def update_model(self, model: WidgetDataModel) -> None:
        if not isinstance(model.value, hplt.SingleStackedAxes):
            raise ValueError(
                f"Expected a SingleStackedAxes model, got {type(model.value)}"
            )
        self._set_dims(model.value.shape, model.value.axes.multi_dims)
        with matplotlib.style.context(self._cfg.to_dict()):
            self._plot_models = convert_plot_layout(model.value, self.figure)
        self._update_axes(auto_scale=True)
        self._figure_updated()

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        value = self._plot_models.model_copy()
        for model_axes, mpl_axes in zip([value.axes], self.figure.axes):
            update_model_axis_by_mpl(model_axes, mpl_axes)
        return WidgetDataModel(
            value=value,
            type=self.model_type(),
            extension_default=".plot.json",
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.PLOT_STACK

    @validate_protocol
    def update_configs(self, cfg: MatplotlibCanvasConfigs) -> None:
        self._cfg = cfg

    def current_index(self) -> tuple[int, ...]:
        """The index of the plot shown."""
        return tuple(int(slider.value) for slider in self._sliders)

    def set_current_index(self, index: tuple[int, ...]) -> None:
        """Show the plot at the index."""
        if len(index) != len(self._sliders):
            raise ValueError(f"Index must have {len(self._sliders)} elements.")
        for slider, i in zip(self._sliders, index):
            slider.set_value(int(i))  # calls _on_slider_changed

    def _set_dims(self, shape: tuple[int, ...], dims: list[DimAxis] | None) -> None:
        if len(shape) == len(self._sliders) and all(
            slider._props.get("max") == n - 1 for slider, n in zip(self._sliders, shape)
        ):
            return
        names = [d.name for d in dims] if dims else []
        names += [f"axis {i}" for i in range(len(names), len(shape))]
        self._dims.clear()
        self._sliders = []
        with self._dims:
            for name, n in zip(names, shape):
                with ui.element("div").classes("himena-mpl-dim-row"):
                    ui.label(name)
                    slider = ui.slider(min=0, max=max(n - 1, 0), step=1, value=0)
                    slider.props("label dense")
                    slider.on_value_change(lambda _: self._on_slider_changed())
                    self._sliders.append(slider)

    def _on_slider_changed(self) -> None:
        self._update_axes(auto_scale=False)
        self._canvas.draw_idle()

    def _update_axes(self, *, auto_scale: bool) -> None:
        if self._plot_models is None or not self.figure.axes:
            return
        ax_mpl = self.figure.axes[0]
        xlim = ax_mpl.get_xlim()
        ylim = ax_mpl.get_ylim()
        ax_mpl.clear()
        index = self.current_index()
        for model in self._plot_models.axes.models.get(index, []):
            convert_plot_model(model, ax_mpl)
        if not auto_scale:
            ax_mpl.set_xlim(xlim)
            ax_mpl.set_ylim(ylim)


def _assert_plot_model(val) -> None:
    if not isinstance(val, hplt.BaseLayoutModel):
        raise TypeError(f"Expected a plot model, got {type(val)}")


# ----- matplotlib backend
FigureCanvas = FigureCanvasHimenaWeb
FigureManager = FigureManagerHimenaWeb


def show(close=True, block=None):
    """Add all the pyplot figures to the current main window."""
    import matplotlib.pyplot as plt
    from matplotlib._pylab_helpers import Gcf

    from himena.widgets import current_instance

    ui = current_instance()
    try:
        for figure_manager in Gcf.get_all_fig_managers():
            ui.add_object(
                figure_manager.canvas.figure,
                type=StandardType.MPL_FIGURE,
                title="Plot",
            )
    finally:
        if close and Gcf.get_all_fig_managers():
            plt.close("all")
