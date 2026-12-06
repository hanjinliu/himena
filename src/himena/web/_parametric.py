"""The widget of parametric windows in the web backend."""

from __future__ import annotations

from typing import Any, Callable

from magicgui import widgets as mgw
from nicegui import ui
from nicegui.element import Element

from himena.consts import ParametricWidgetProtocolNames as PWPN
from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.types import ModelTrack, WidgetDataModel

# Enter in a field (not in a text area, on a button or during IME composition) runs
_JS_ENTER = (
    "(e) => { if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229 "
    "&& !e.defaultPrevented && !['TEXTAREA', 'BUTTON'].includes(e.target.tagName)) "
    "{ e.preventDefault(); emit(); } }"
)
_ROW_HEIGHT = 30
_MAX_HEIGHT = 400


def _central_element(central: Any) -> Element:
    if isinstance(central, mgw.Widget):
        from himena.web.magicgui._backend import root_element

        return root_element(central)
    if hasattr(central, "native_widget"):
        central = central.native_widget()
    if not isinstance(central, Element):
        raise TypeError(
            f"A parametric widget of the web backend must be a magicgui widget or a "
            f"NiceGUI element, got {type(central)!r}."
        )
    return central


class WebParametricWidget(ui.element):
    """A widget with the parameters (magicgui widgets) and a button to run."""

    __himena_display_name__ = "Parametric Widget"

    def __init__(self, central: Any) -> None:
        super().__init__("div")
        self.classes("himena-parametric")
        self._central_widget = central
        with self:
            self._scroll = ui.element("div").classes("himena-parametric-scroll")
            with self._scroll:
                self._central_slot = ui.element("div").classes(
                    "himena-parametric-central"
                )
                self._call_btn = ui.button("Run").props("no-caps unelevated dense")
                self._call_btn.classes("himena-parametric-run")
            # removed result widgets are kept here until they are added elsewhere
            self._holder = ui.element("div").classes("hidden")
        _central_element(central).move(self._central_slot)
        self._control = ui.element("div").classes("himena-control")
        self._result_widget: Element | None = None
        self._result_control: Element | None = None
        self._run_callbacks: list[Callable[[], Any]] = []
        self._param_callbacks: list[Callable[[], Any]] = []
        self._call_btn.on("click", self._emit_run)
        self.on("keydown", self._emit_run, js_handler=_JS_ENTER)
        if connector := getattr(central, PWPN.CONNECT_CHANGED_SIGNAL, None):
            connector(self._emit_param_changed)
        if tracker := ModelTrack.get(central):
            tracker.set(self)

    # callbacks

    def on_run(self, callback: Callable[[], Any]) -> None:
        """Add a callback for the "Run" button (and Enter key)."""
        self._run_callbacks.append(callback)

    def on_param_changed(self, callback: Callable[[], Any]) -> None:
        """Add a callback for the change of any parameter."""
        self._param_callbacks.append(callback)

    async def _emit_run(self) -> None:
        if not self._call_btn.enabled or not self._call_btn.visible:
            return
        for callback in self._run_callbacks:
            result = callback()
            if hasattr(result, "__await__"):
                await result

    def _emit_param_changed(self, *_) -> None:
        for callback in self._param_callbacks:
            callback()

    # himena protocols

    def get_params(self) -> dict[str, Any]:
        return getattr(self._central_widget, PWPN.GET_PARAMS)()

    def update_params(self, params: dict[str, Any]) -> None:
        """Update the parameters of the central widget."""
        getattr(self._central_widget, PWPN.UPDATE_PARAMS)(**params)

    def is_preview_enabled(self) -> bool:
        if isfunc := getattr(self._central_widget, PWPN.IS_PREVIEW_ENABLED, None):
            return isfunc()
        return False

    @validate_protocol
    def to_model(self) -> WidgetDataModel[dict[str, Any]]:
        return WidgetDataModel(value=self.get_params(), type=StandardType.DICT)

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.DICT

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        width, height = self._base_size_hint()
        if self._result_widget is not None:
            hint = getattr(self._result_widget, "size_hint", lambda: None)()
            w0, h0 = hint if hint else (400, 300)
            if self._result_widget.parent_slot is self._scroll.default_slot:
                width, height = max(width, w0), height + h0
            else:
                width, height = width + w0, max(height, h0)
        return width, min(height, _MAX_HEIGHT)

    @validate_protocol
    def control_widget(self) -> Element:
        return self._control

    def _base_size_hint(self) -> tuple[int, int]:
        central = self._central_widget
        if isinstance(central, mgw.Container):
            rows = max(len(central), 1)
            label_width = 0
            if central.labels:
                from himena.web.magicgui._backend import get_text_width

                label_width = max((get_text_width(w.label) for w in central), default=0)
            width = max(label_width + 200, 280)
            height = rows * _ROW_HEIGHT + 8
        else:
            width, height = 320, 120
        height += 48  # the call button and the margins
        return width, height

    # results of preview

    def add_widget_below(self, widget: Element) -> None:
        widget.move(self._scroll)
        self._set_result_widget(widget)

    def add_widget_right(self, widget: Element) -> None:
        widget.move(self)
        self._set_result_widget(widget)

    def _set_result_widget(self, widget: Element) -> None:
        widget.classes("himena-parametric-result")
        self._result_widget = widget
        if control := getattr(widget, "control_widget", lambda: None)():
            if isinstance(control, Element):
                control.move(self._control)
                self._result_control = control

    def remove_result_widget(self) -> None:
        # The removed widget may be added to a new window (when the preview result is
        # accepted). Delete the ones removed before, which were not.
        self._holder.clear()
        if self._result_widget is not None:
            self._result_widget.classes(remove="himena-parametric-result")
            self._result_widget.move(self._holder)
            self._result_widget = None
        if self._result_control is not None:
            self._result_control.move(self._holder)
            self._result_control = None

    def hide_call_button(self) -> None:
        self._call_btn.set_visibility(False)

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._call_btn.set_text("Running ...")
            self._call_btn.disable()
        else:
            self._call_btn.set_text("Run")
            self._call_btn.enable()
