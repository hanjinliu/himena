"""The magicgui backend built on NiceGUI.

Each backend widget wraps NiceGUI (Quasar) elements. Like any NiceGUI element, they
must be created where NiceGUI can place new elements: in a page, or while a himena
main window of the web backend exists (new elements then go to its staging area).

Callbacks of clicked buttons run in a worker thread (see `himena.web._modal`), so that
they can open a dialog and wait for the result, as they do in the Qt backend.
"""

from __future__ import annotations

import datetime
from functools import partial
import re
import unicodedata
from typing import TYPE_CHECKING, Any, Callable, Iterable

from magicgui.types import FileDialogMode, Separator
from magicgui.widgets import protocols
from nicegui import ui
from nicegui.element import Element
from nicegui.elements.mixins.disableable_element import DisableableElement
from nicegui.elements.mixins.value_element import ValueElement

from himena.web import _modal

if TYPE_CHECKING:
    from magicgui.widgets import Widget

MAX_SIZE = 16777215  # same as Qt's QWIDGETSIZE_MAX
_DISABLED_CLASS = "himena-mgui-disabled"


# ------------------------------------------------------------------------------
# Helper functions
# ------------------------------------------------------------------------------


def root_element(widget: Widget) -> Element:
    """The outermost element of a magicgui widget."""
    backend = widget._widget
    if isinstance(backend, NiceGUIWidget):
        return backend._mgui_get_root_native_widget()
    native = widget.native
    if not isinstance(native, Element):
        raise TypeError(
            f"{widget!r} is not a widget of the NiceGUI backend (native widget is "
            f"{type(native)!r})."
        )
    return native


def _parent_element(element: Element) -> Element | None:
    slot = element.parent_slot
    return slot.parent if slot is not None else None


def _safe_equal(a: Any, b: Any) -> bool:
    if a is b:
        return True
    try:
        return bool(a == b)
    except Exception:
        return False


def run_callback(callback: Callable[..., Any], *args: Any) -> Any:
    """Run the callback of a browser event so that it can wait for dialogs.

    In the event loop thread, the callback runs in a worker thread (awaitable is
    returned). Elsewhere (in a worker or outside the server), it is called directly.
    """
    if _modal.can_wait_for_dialog() or not _in_event_loop():
        return callback(*args)
    return _modal.run_with_dialogs(partial(callback, *args))


def _in_event_loop() -> bool:
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


# ------------------------------------------------------------------------------
# Base classes
# ------------------------------------------------------------------------------


class NiceGUIWidget(protocols.WidgetProtocol):
    """Base class of the NiceGUI backend widgets."""

    def __init__(self, element: Element, parent: Any = None) -> None:
        self._el = element
        element.classes("himena-mgui")
        self._width: int | None = None
        self._height: int | None = None
        self._min_width = 0
        self._max_width = MAX_SIZE
        self._min_height = 0
        self._max_height = MAX_SIZE
        self._tooltip: str | None = None
        self._enabled = True
        self._parent_callbacks: list[Callable[[Any], Any]] = []
        if isinstance(parent, Element):
            element.move(parent)

    def _mgui_close_widget(self) -> None:
        self._mgui_get_root_native_widget().set_visibility(False)

    def _mgui_get_visible(self) -> bool:
        return self._mgui_get_root_native_widget().visible

    def _mgui_set_visible(self, value: bool) -> None:
        self._mgui_get_root_native_widget().set_visibility(bool(value))

    def _mgui_get_enabled(self) -> bool:
        return self._enabled

    def _mgui_set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        for el in self._disableable_elements():
            if isinstance(el, DisableableElement):
                el.set_enabled(self._enabled)
            elif self._enabled:
                el.classes(remove=_DISABLED_CLASS)
            else:
                el.classes(add=_DISABLED_CLASS)

    def _disableable_elements(self) -> list[Element]:
        """Elements to be disabled by `_mgui_set_enabled`."""
        return [self._el]

    def _mgui_get_parent(self) -> Widget | None:
        from magicgui.widgets import Widget
        from magicgui.widgets._concrete import _LabeledWidget

        el = _parent_element(self._mgui_get_root_native_widget())
        while el is not None:
            if getattr(el, "_himena_mgui_limbo", False):
                return None
            mgui_widget = getattr(el, "_magic_widget", None)
            # the labeled widget is considered as a "hidden" layer.
            if isinstance(mgui_widget, Widget) and not isinstance(
                mgui_widget, _LabeledWidget
            ):
                return mgui_widget
            el = _parent_element(el)
        return None

    def _mgui_set_parent(self, widget: Widget | None) -> None:
        if widget is None:
            return  # NiceGUI elements cannot exist without a parent
        native = getattr(widget, "native", widget)
        if isinstance(native, Element):
            self._mgui_get_root_native_widget().move(native)
            self._emit_parent_changed()

    def _mgui_get_native_widget(self) -> Element:
        return self._el

    def _mgui_get_root_native_widget(self) -> Element:
        return self._el

    def _mgui_bind_parent_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._parent_callbacks.append(callback)

    def _emit_parent_changed(self) -> None:
        parent = _parent_element(self._mgui_get_root_native_widget())
        for callback in self._parent_callbacks:
            callback(parent)

    def _mgui_render(self):
        raise NotImplementedError("Rendering is not supported in the NiceGUI backend.")

    # sizes

    def _update_size_style(self) -> None:
        el = self._mgui_get_root_native_widget()
        style = el._style
        for key, value, default in [
            ("width", self._width, None),
            ("height", self._height, None),
            ("min-width", self._min_width, 0),
            ("max-width", self._max_width, MAX_SIZE),
            ("min-height", self._min_height, 0),
            ("max-height", self._max_height, MAX_SIZE),
        ]:
            if value is None or value == default:
                style.pop(key, None)
            else:
                style[key] = f"{int(value)}px"
        el.update()

    def _mgui_get_width(self) -> int:
        return self._width if self._width is not None else self._min_width

    def _mgui_set_width(self, value: int) -> None:
        self._width = int(value)
        self._update_size_style()

    def _mgui_get_min_width(self) -> int:
        return self._min_width

    def _mgui_set_min_width(self, value: int) -> None:
        self._min_width = int(value)
        self._update_size_style()

    def _mgui_get_max_width(self) -> int:
        return self._max_width

    def _mgui_set_max_width(self, value: int) -> None:
        self._max_width = int(value)
        self._update_size_style()

    def _mgui_get_height(self) -> int:
        return self._height if self._height is not None else self._min_height

    def _mgui_set_height(self, value: int) -> None:
        self._height = int(value)
        self._update_size_style()

    def _mgui_get_min_height(self) -> int:
        return self._min_height

    def _mgui_set_min_height(self, value: int) -> None:
        self._min_height = int(value)
        self._update_size_style()

    def _mgui_get_max_height(self) -> int:
        return self._max_height

    def _mgui_set_max_height(self, value: int) -> None:
        self._max_height = int(value)
        self._update_size_style()

    def _mgui_get_tooltip(self) -> str:
        return self._tooltip or ""

    def _mgui_set_tooltip(self, value: str | None) -> None:
        self._tooltip = value or None
        el = self._mgui_get_root_native_widget()
        if self._tooltip:
            el._props["title"] = self._tooltip
        else:
            el._props.pop("title", None)
        el.update()


class NiceGUIValueWidget(NiceGUIWidget, protocols.ValueWidgetProtocol):
    """Base class of the widgets whose value is the value of a NiceGUI element."""

    def __init__(
        self,
        element: Element,
        value_element: ValueElement | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(element, parent)
        if value_element is None:
            if not isinstance(element, ValueElement):
                raise TypeError(f"{element!r} does not have a value.")
            value_element = element
        self._value_el = value_element
        self._callbacks: list[Callable[[Any], Any]] = []
        self._emit_blocked = False
        value_element.on_value_change(self._on_element_value_change)

    def _post_get_hook(self, value: Any) -> Any:
        return value

    def _pre_set_hook(self, value: Any) -> Any:
        return value

    def _mgui_get_value(self) -> Any:
        return self._post_get_hook(self._value_el.value)

    def _mgui_set_value(self, value: Any) -> None:
        self._value_el.value = self._pre_set_hook(value)

    def _mgui_bind_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)

    def _on_element_value_change(self) -> None:
        if not self._emit_blocked:
            self._emit_value()

    def _emit_value(self) -> None:
        try:
            value = self._mgui_get_value()
        except Exception:
            return  # the input is invalid now (e.g. while typing)
        for callback in self._callbacks:
            callback(value)


def dense_field(element: Element) -> Element:
    return element.props("dense outlined hide-bottom-space no-error-icon").classes(
        "himena-mgui-field"
    )


# ------------------------------------------------------------------------------
# Strings
# ------------------------------------------------------------------------------


class Label(NiceGUIWidget, protocols.ValueWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        super().__init__(ui.label("").classes("himena-mgui-label"), parent)
        self._callbacks: list[Callable[[Any], Any]] = []

    def _mgui_get_value(self) -> str:
        return self._el.text

    def _mgui_set_value(self, value: Any) -> None:
        text = "" if value is None else str(value)
        if text != self._el.text:
            self._el.set_text(text)
            for callback in self._callbacks:
                callback(text)

    def _mgui_bind_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)


class LineEdit(NiceGUIValueWidget):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        super().__init__(dense_field(ui.input(value="")), parent=parent)

    def _post_get_hook(self, value: Any) -> str:
        return "" if value is None else str(value)

    def _pre_set_hook(self, value: Any) -> str:
        return "" if value is None else str(value)


class TextEdit(NiceGUIValueWidget, protocols.SupportsReadOnly):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = dense_field(ui.textarea(value="")).props("autogrow")
        super().__init__(el, parent=parent)
        self._read_only = False

    def _post_get_hook(self, value: Any) -> str:
        return "" if value is None else str(value)

    def _pre_set_hook(self, value: Any) -> str:
        return "" if value is None else str(value)

    def _mgui_set_read_only(self, value: bool) -> None:
        self._read_only = bool(value)
        if self._read_only:
            self._el.props("readonly")
        else:
            self._el.props(remove="readonly")

    def _mgui_get_read_only(self) -> bool:
        return self._read_only


# ------------------------------------------------------------------------------
# Dates and times
# ------------------------------------------------------------------------------


class _DateTimeBase(NiceGUIValueWidget):
    _input_type = "date"

    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = dense_field(ui.input(value="")).props(f"type={self._input_type} step=1")
        super().__init__(el, parent=parent)

    def _post_get_hook(self, value: Any) -> Any:
        return self._parse(value) if value else None

    def _pre_set_hook(self, value: Any) -> str:
        return "" if value is None else self._format(value)

    def _parse(self, text: str) -> Any:
        raise NotImplementedError

    def _format(self, value: Any) -> str:
        raise NotImplementedError


class DateEdit(_DateTimeBase):
    _input_type = "date"

    def _parse(self, text: str) -> datetime.date:
        return datetime.date.fromisoformat(text)

    def _format(self, value: Any) -> str:
        if isinstance(value, datetime.datetime):
            value = value.date()
        return value.isoformat()


class TimeEdit(_DateTimeBase):
    _input_type = "time"

    def _parse(self, text: str) -> datetime.time:
        return datetime.time.fromisoformat(text)

    def _format(self, value: Any) -> str:
        if isinstance(value, datetime.timedelta):
            total = int(value.total_seconds())
            value = datetime.time(total // 3600 % 24, total // 60 % 60, total % 60)
        return value.strftime("%H:%M:%S")


class DateTimeEdit(_DateTimeBase):
    _input_type = "datetime-local"

    def _parse(self, text: str) -> datetime.datetime:
        return datetime.datetime.fromisoformat(text)

    def _format(self, value: Any) -> str:
        return value.strftime("%Y-%m-%dT%H:%M:%S")


# ------------------------------------------------------------------------------
# Numbers
# ------------------------------------------------------------------------------


class _RangedMixin(protocols.RangedWidgetProtocol):
    """Range of a NiceGUI element that has "min", "max" and "step" props."""

    _is_int = False
    _range_el: Element

    def _cast(self, value: Any) -> float:
        return int(round(value)) if self._is_int else float(value)

    def _mgui_get_min(self) -> float:
        return self._cast(self._range_el._props.get("min", 0))

    def _mgui_set_min(self, value: float) -> None:
        self._range_el._props["min"] = value
        self._range_el.update()

    def _mgui_get_max(self) -> float:
        return self._cast(self._range_el._props.get("max", 100))

    def _mgui_set_max(self, value: float) -> None:
        self._range_el._props["max"] = value
        self._range_el.update()

    def _mgui_get_step(self) -> float:
        return self._cast(self._range_el._props.get("step", 1))

    def _mgui_set_step(self, value: float) -> None:
        self._range_el._props["step"] = value
        self._range_el.update()

    def _mgui_get_adaptive_step(self) -> bool:
        return False

    def _mgui_set_adaptive_step(self, value: bool) -> None:
        """Adaptive step is not supported."""


class SpinBox(_RangedMixin, NiceGUIValueWidget):
    _is_int = True

    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = dense_field(ui.number(value=0, min=0, max=999, step=1))
        self._range_el = el
        super().__init__(el, parent=parent)

    def _post_get_hook(self, value: Any) -> Any:
        if value is None:
            return self._mgui_get_min()
        return self._cast(value)


class FloatSpinBox(SpinBox):
    _is_int = False


class Slider(_RangedMixin, NiceGUIValueWidget, protocols.SliderWidgetProtocol):
    _is_int = True

    def __init__(
        self,
        parent: Any = None,
        readout: bool = True,
        orientation: str = "horizontal",
        **kwargs: Any,
    ) -> None:
        root = ui.element("div").classes("himena-mgui-slider")
        with root:
            slider = self._make_slider()
            readout_el = dense_field(ui.number(value=None))
            readout_el.classes("himena-mgui-slider-readout")
        self._range_el = slider
        self._slider = slider
        self._readout = readout_el
        self._tracking = True
        super().__init__(root, value_element=slider, parent=parent)
        self._sync_readout()
        readout_el.on_value_change(self._on_readout_changed)
        slider.on_value_change(self._sync_readout)
        self._mgui_set_readout_visibility(readout)
        self._mgui_set_orientation(orientation)

    def _make_slider(self) -> ValueElement:
        return ui.slider(min=0, max=99, step=1, value=0)

    def _disableable_elements(self) -> list[Element]:
        return [self._slider, self._readout]

    def _sync_readout(self) -> None:
        self._readout.value = self._slider.value

    def _on_readout_changed(self) -> None:
        value = self._readout.value
        if value is None:
            return
        value = min(max(value, self._mgui_get_min()), self._mgui_get_max())
        self._slider.value = self._cast(value)

    def _post_get_hook(self, value: Any) -> Any:
        if value is None:
            return self._mgui_get_min()
        return self._cast(value)

    def _mgui_set_min(self, value: float) -> None:
        super()._mgui_set_min(value)
        self._readout.min = value

    def _mgui_set_max(self, value: float) -> None:
        super()._mgui_set_max(value)
        self._readout.max = value

    def _mgui_set_step(self, value: float) -> None:
        super()._mgui_set_step(value)
        self._readout._props["step"] = value
        self._readout.update()

    def _mgui_set_orientation(self, value: str) -> None:
        self._orientation = value
        if value == "vertical":
            self._slider.props("vertical reverse")
            self._el.classes(add="himena-mgui-vertical")
        else:
            self._slider.props(remove="vertical reverse")
            self._el.classes(remove="himena-mgui-vertical")

    def _mgui_get_orientation(self) -> str:
        return self._orientation

    def _mgui_set_readout_visibility(self, visible: bool) -> None:
        self._readout.set_visibility(bool(visible))

    def _mgui_get_tracking(self) -> bool:
        return self._tracking

    def _mgui_set_tracking(self, tracking: bool) -> None:
        # The value is always updated while the slider is dragged.
        self._tracking = bool(tracking)


class FloatSlider(Slider):
    _is_int = False

    def _make_slider(self) -> ValueElement:
        return ui.slider(min=0, max=99, step=0.01, value=0)


class RangeSlider(Slider):
    def _make_slider(self) -> ValueElement:
        return ui.range(min=0, max=99, step=1, value={"min": 0, "max": 99})

    def _mgui_set_readout_visibility(self, visible: bool) -> None:
        self._readout.set_visibility(False)
        if visible:
            self._slider.props("label")
        else:
            self._slider.props(remove="label")

    def _sync_readout(self) -> None:
        pass

    def _post_get_hook(self, value: Any) -> Any:
        if not value:
            return (self._mgui_get_min(), self._mgui_get_max())
        return (self._cast(value["min"]), self._cast(value["max"]))

    def _pre_set_hook(self, value: Any) -> Any:
        low, high = value
        return {"min": low, "max": high}


class FloatRangeSlider(RangeSlider):
    _is_int = False

    def _make_slider(self) -> ValueElement:
        return ui.range(min=0, max=99, step=0.01, value={"min": 0, "max": 99})


class ProgressBar(NiceGUIWidget, protocols.SliderWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        root = ui.element("div").classes("himena-mgui-progress")
        with root:
            self._bar = ui.linear_progress(value=0, show_value=False, size="8px")
            self._bar.props("instant-feedback")
            self._label = ui.label("0%").classes("himena-mgui-progress-label")
        super().__init__(root, parent)
        self._value = 0.0
        self._min = 0.0
        self._max = 100.0
        self._step = 1.0
        self._orientation = "horizontal"
        self._callbacks: list[Callable[[Any], Any]] = []

    def _refresh(self) -> None:
        span = self._max - self._min
        frac = 0.0 if span <= 0 else (self._value - self._min) / span
        frac = min(max(frac, 0.0), 1.0)
        self._bar.value = frac
        self._label.set_text(f"{frac:.0%}")

    def _mgui_get_value(self) -> float:
        return self._value

    def _mgui_set_value(self, value: Any) -> None:
        self._value = float(value)
        self._refresh()
        for callback in self._callbacks:
            callback(value)

    def _mgui_bind_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)

    def _mgui_get_min(self) -> float:
        return self._min

    def _mgui_set_min(self, value: float) -> None:
        self._min = float(value)
        self._refresh()

    def _mgui_get_max(self) -> float:
        return self._max

    def _mgui_set_max(self, value: float) -> None:
        self._max = float(value)
        self._refresh()

    def _mgui_get_step(self) -> float:
        return self._step

    def _mgui_set_step(self, value: float) -> None:
        self._step = float(value)

    def _mgui_get_adaptive_step(self) -> bool:
        return False

    def _mgui_set_adaptive_step(self, value: bool) -> None:
        """Adaptive step is not supported."""

    def _mgui_set_orientation(self, value: str) -> None:
        self._orientation = value

    def _mgui_get_orientation(self) -> str:
        return self._orientation

    def _mgui_set_readout_visibility(self, visible: bool) -> None:
        self._label.set_visibility(bool(visible))

    def _mgui_get_tracking(self) -> bool:
        return True

    def _mgui_set_tracking(self, tracking: bool) -> None:
        """Progress bars are not interactive."""


# ------------------------------------------------------------------------------
# Buttons
# ------------------------------------------------------------------------------


class ButtonMixin(protocols.SupportsText, protocols.SupportsIcon):
    _el: Element

    def _mgui_set_text(self, value: str) -> None:
        self._el.set_text(str(value))

    def _mgui_get_text(self) -> str:
        return self._el.text

    def _mgui_set_icon(self, value: str | None, color: str | None) -> None:
        # Only the names of Material Icons are supported ("prefix:name" of iconify is
        # ignored because the icons are not bundled).
        if value and ":" not in value:
            self._el._props["icon"] = value
        else:
            self._el._props.pop("icon", None)
        self._el.update()


class CheckBox(ButtonMixin, NiceGUIValueWidget, protocols.ButtonWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        super().__init__(ui.checkbox("", value=False).props("dense"), parent=parent)

    def _post_get_hook(self, value: Any) -> bool:
        return bool(value)

    def _pre_set_hook(self, value: Any) -> bool:
        return bool(value)


class RadioButton(CheckBox):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        super().__init__(parent=parent)
        self._el.props(
            "checked-icon=radio_button_checked unchecked-icon=radio_button_unchecked"
        )


class PushButton(ButtonMixin, NiceGUIWidget, protocols.ButtonWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = ui.button("").props("dense no-caps unelevated")
        el.classes("himena-mgui-button")
        super().__init__(el, parent)
        self._checked = False
        self._checkable = False
        self._callbacks: list[Callable[[Any], Any]] = []
        el.on("click", self._on_click)

    def _on_click(self):
        if self._checkable:
            self._set_checked(not self._checked)
        return run_callback(self._emit, self._checked)

    def _emit(self, value: bool) -> None:
        for callback in self._callbacks:
            callback(value)

    def _set_checked(self, checked: bool) -> None:
        self._checked = bool(checked)
        if self._checked:
            self._el.classes(add="himena-mgui-checked")
        else:
            self._el.classes(remove="himena-mgui-checked")

    def _mgui_get_value(self) -> bool:
        return self._checked

    def _mgui_set_value(self, value: Any) -> None:
        if value:
            self._checkable = True
        self._set_checked(bool(value))

    def _mgui_bind_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)


# ------------------------------------------------------------------------------
# Choices
# ------------------------------------------------------------------------------


class CategoricalBase(NiceGUIValueWidget, protocols.CategoricalWidgetProtocol):
    """Base class of the widgets that select from (name, data) choices.

    The NiceGUI element only knows the indices of the choices, so that any Python
    object can be a choice.
    """

    def __init__(self, element: Element, parent: Any = None) -> None:
        self._choices: list[tuple[str, Any]] = []
        super().__init__(element, parent=parent)

    def _index_of_name(self, name: str) -> int | None:
        for i, (each, _) in enumerate(self._choices):
            if each == name:
                return i
        return None

    def _index_of_data(self, data: Any) -> int | None:
        for i, (_, each) in enumerate(self._choices):
            if _safe_equal(each, data):
                return i
        return None

    def _options(self) -> dict[int, str]:
        return {i: name for i, (name, _) in enumerate(self._choices)}

    def _current_index(self) -> int | None:
        index = self._value_el.value
        if isinstance(index, int) and 0 <= index < len(self._choices):
            return index
        return None

    def _set_options(self, index: Any) -> None:
        self._emit_blocked = True
        try:
            self._value_el.set_options(self._options(), value=index)
        finally:
            self._emit_blocked = False

    def _mgui_get_value(self) -> Any:
        index = self._current_index()
        return None if index is None else self._choices[index][1]

    def _mgui_set_value(self, value: Any) -> None:
        self._value_el.value = self._index_of_data(value)

    def _mgui_get_choices(self) -> tuple[tuple[str, Any], ...]:
        return tuple(self._choices)

    def _mgui_set_choices(self, choices: Iterable[tuple[str, Any]]) -> None:
        current = self._mgui_get_current_choice()
        self._choices = [(str(n), d) for n, d in choices if d is not Separator]
        index = self._index_of_name(current)
        changed = index is None and len(self._choices) > 0
        if changed:
            index = 0
        self._set_options(index)
        if changed:
            self._emit_value()

    def _mgui_get_current_choice(self) -> str:
        index = self._current_index()
        return "" if index is None else self._choices[index][0]

    def _mgui_get_choice(self, choice_name: str) -> Any:
        index = self._index_of_name(choice_name)
        return None if index is None else self._choices[index][1]

    def _mgui_set_choice(self, choice_name: str, data: Any) -> None:
        if data is Separator:
            return
        index = self._index_of_name(choice_name)
        if index is None:
            self._choices.append((choice_name, data))
        else:
            self._choices[index] = (choice_name, data)
        self._set_options(self._current_index())

    def _mgui_del_choice(self, choice_name: str) -> None:
        index = self._index_of_name(choice_name)
        if index is None:
            return
        current = self._current_index()
        self._choices.pop(index)
        if current is None or current == index:
            new_index = 0 if self._choices else None
        else:
            new_index = current if current < index else current - 1
        self._set_options(new_index)
        if current == index:
            self._emit_value()

    def _mgui_get_count(self) -> int:
        return len(self._choices)


class ComboBox(CategoricalBase):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = dense_field(ui.select({}, value=None)).props("options-dense")
        super().__init__(el, parent=parent)
        el.on("popup-show", self._on_popup_show)

    def _on_popup_show(self) -> None:
        # update the choices given by a callable, such as the list of windows
        mgui_widget = getattr(self._el, "_magic_widget", None)
        if mgui_widget is not None and callable(
            getattr(mgui_widget, "_default_choices", None)
        ):
            mgui_widget.reset_choices()


class Select(CategoricalBase):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = dense_field(ui.select({}, value=[], multiple=True))
        el.props("options-dense use-chips")
        super().__init__(el, parent=parent)

    def _current_indices(self) -> list[int]:
        indices = self._value_el.value or []
        n = len(self._choices)
        return [i for i in indices if isinstance(i, int) and 0 <= i < n]

    def _mgui_get_value(self) -> list[Any]:
        return [self._choices[i][1] for i in self._current_indices()]

    def _mgui_set_value(self, value: Any) -> None:
        if value is None:
            values = []
        elif isinstance(value, (list, tuple, set)):
            values = list(value)
        else:
            values = [value]
        indices = [self._index_of_data(v) for v in values]
        self._value_el.value = [i for i in indices if i is not None]

    def _mgui_get_current_choice(self) -> str:
        return ", ".join(self._choices[i][0] for i in self._current_indices())

    def _mgui_set_choices(self, choices: Iterable[tuple[str, Any]]) -> None:
        names = [self._choices[i][0] for i in self._current_indices()]
        self._choices = [(str(n), d) for n, d in choices if d is not Separator]
        indices = [self._index_of_name(name) for name in names]
        new = [i for i in indices if i is not None]
        self._set_options(new)
        if len(new) != len(names):
            self._emit_value()

    def _mgui_set_choice(self, choice_name: str, data: Any) -> None:
        if data is Separator:
            return
        index = self._index_of_name(choice_name)
        if index is None:
            self._choices.append((choice_name, data))
        else:
            self._choices[index] = (choice_name, data)
        self._set_options(self._current_indices())

    def _mgui_del_choice(self, choice_name: str) -> None:
        index = self._index_of_name(choice_name)
        if index is None:
            return
        current = self._current_indices()
        self._choices.pop(index)
        new = [i if i < index else i - 1 for i in current if i != index]
        self._set_options(new)
        if index in current:
            self._emit_value()


class RadioButtons(CategoricalBase, protocols.SupportsOrientation):
    def __init__(
        self, parent: Any = None, orientation: str = "vertical", **kwargs: Any
    ) -> None:
        el = ui.radio({}, value=None).props("dense")
        super().__init__(el, parent=parent)
        self._mgui_set_orientation(orientation)

    def _mgui_set_orientation(self, value: str) -> None:
        self._orientation = value
        if value == "horizontal":
            self._el.props("inline")
        else:
            self._el.props(remove="inline")

    def _mgui_get_orientation(self) -> str:
        return self._orientation


# ------------------------------------------------------------------------------
# Containers
# ------------------------------------------------------------------------------


class Container(NiceGUIWidget, protocols.ContainerProtocol):
    """A flex box of the widgets.

    Removed widgets are kept in a hidden element ("limbo") so that they can be added
    to a container again.
    """

    def __init__(
        self,
        parent: Any = None,
        layout: str = "vertical",
        scrollable: bool = False,
        **kwargs: Any,
    ) -> None:
        el = ui.element("div").classes("himena-mgui-container")
        with el:
            self._limbo = ui.element("div").classes("hidden")
            self._limbo._himena_mgui_limbo = True
        if scrollable:
            el.classes("himena-mgui-scrollable")
        super().__init__(el, parent)
        self._layout = "vertical"
        self._margins = (0, 0, 0, 0)
        self._mgui_set_orientation(layout)
        self._mgui_set_margins((4, 4, 4, 4))

    def _mgui_insert_widget(self, position: int, widget: Widget) -> None:
        # the limbo is always the last child, so the index is the same as magicgui's
        el = root_element(widget)
        el.move(self._el, target_index=position)
        if isinstance(backend := widget._widget, NiceGUIWidget):
            backend._emit_parent_changed()

    def _mgui_remove_widget(self, widget: Widget) -> None:
        root_element(widget).move(self._limbo)

    def _mgui_get_margins(self) -> tuple[int, int, int, int]:
        return self._margins

    def _mgui_set_margins(self, margins: tuple[int, int, int, int]) -> None:
        left, top, right, bottom = (int(m) for m in margins)
        self._margins = (left, top, right, bottom)
        self._el._style["padding"] = f"{top}px {right}px {bottom}px {left}px"
        self._el.update()

    def _mgui_set_orientation(self, value: str) -> None:
        self._layout = "horizontal" if value == "horizontal" else "vertical"
        if self._layout == "horizontal":
            self._el.classes(add="himena-mgui-hbox", remove="himena-mgui-vbox")
        else:
            self._el.classes(add="himena-mgui-vbox", remove="himena-mgui-hbox")

    def _mgui_get_orientation(self) -> str:
        return self._layout


# ------------------------------------------------------------------------------
# Functions
# ------------------------------------------------------------------------------


def keep_natural_width(native: Element) -> None:
    """Don't let the element grow in a horizontal container.

    This function is used by `OptionalEdit` of magicgui>=0.11.
    """
    native.style("flex: 0 0 auto")


def get_text_width(text: str) -> int:
    """Estimate the width of the text in pixels (13px sans-serif font)."""
    plain = re.sub(r"<[^>]+>", "", text)
    return round(sum(_char_width(c) for c in plain)) + 5


def _char_width(char: str) -> float:
    if unicodedata.east_asian_width(char) in ("W", "F"):
        return 13.0
    if char in "il.,:;'|!`I[]()":
        return 3.5
    if char in "mwMW@%":
        return 10.5
    if char.isupper() or char.isdigit():
        return 8.0
    return 7.0


_HIMENA_FILE_MODE = {
    FileDialogMode.EXISTING_FILE: "r",
    FileDialogMode.EXISTING_FILES: "rm",
    FileDialogMode.OPTIONAL_FILE: "w",
    FileDialogMode.EXISTING_DIRECTORY: "d",
}


def show_file_dialog(
    mode: str | FileDialogMode = FileDialogMode.EXISTING_FILE,
    caption: str | None = None,
    start_path: str | None = None,
    filter: str | None = None,
    parent: Any = None,
) -> str | list[str] | None:
    """Show the file dialog of himena and wait for the result.

    The dialog can only be waited for in a command or a callback of a button.
    """
    from himena.web._file_dialog import exec_file_dialog

    if not _modal.can_wait_for_dialog():
        raise RuntimeError(
            "In the web backend, a file dialog can only be opened in a command or a "
            "callback of a button."
        )
    himena_mode = _HIMENA_FILE_MODE[FileDialogMode(mode)]

    async def _show():
        return await exec_file_dialog(
            himena_mode,
            caption=caption,
            start_path=start_path,
            allowed_extensions=parse_file_filter(filter),
        )

    result = _modal.wait_for_dialog(_show)
    if result is None:
        return None
    if isinstance(result, list):
        return [str(p) for p in result]
    return str(result)


def parse_file_filter(filter: str | None) -> list[str] | None:
    """Extensions in a Qt file filter, such as "Images (*.png *.jpg);;All (*)"."""
    if not filter:
        return None
    exts: list[str] = []
    for pattern in re.findall(r"\*(\.[\w.]+)", filter):
        if pattern not in exts:
            exts.append(pattern)
    return exts or None


class ApplicationBackend(protocols.BaseApplicationBackend):
    """The NiceGUI event loop is run by the NiceGUI server, not by magicgui."""

    def __init__(self) -> None:
        self._timer: Any = None

    def _mgui_get_backend_name(self) -> str:
        return "nicegui"

    def _mgui_process_events(self) -> None:
        """Events are processed by the NiceGUI server."""

    def _mgui_run(self) -> None:
        """The event loop is run by the NiceGUI server."""

    def _mgui_quit(self) -> None:
        """The event loop is run by the NiceGUI server."""

    def _mgui_get_native_app(self) -> Any:
        return self

    def _mgui_start_timer(
        self,
        interval: int = 0,
        on_timeout: Callable[[], None] | None = None,
        single: bool = False,
    ) -> None:
        self._mgui_stop_timer()
        self._timer = ui.timer(
            interval / 1000, on_timeout or (lambda: None), once=single
        )

    def _mgui_stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
