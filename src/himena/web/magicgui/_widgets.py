"""Web versions of the backend-specific magicgui widgets of `himena.qt.magicgui`."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable
import uuid

import numpy as np
from cmap import Color, Colormap
from magicgui.types import FileDialogMode, Undefined
from magicgui.widgets import LineEdit, PushButton
from magicgui.widgets import protocols
from magicgui.widgets.bases import (
    BaseValueWidget,
    ButtonWidget,
    CategoricalWidget,
    ValuedContainerWidget,
    ValueWidget,
)
from magicgui.widgets.bases._mixins import _OrientationMixin
from nicegui import ui
from nicegui.events import GenericEventArguments

from himena.magicgui import BaseTupleEdit, float_to_str, get_colormaps
from himena.types import WidgetDataModel
from himena.utils.misc import is_subtype
from himena.web.magicgui import _backend as _bk

if TYPE_CHECKING:
    from magicgui.type_map import TypeMap

    from himena.web._drag import DragSource
    from himena.widgets import SubWindow

_JS_ARROW_KEYS = (
    "(e) => { if (e.key === 'ArrowUp' || e.key === 'ArrowDown') "
    "{ e.preventDefault(); emit(e.key === 'ArrowUp' ? 1 : -1); } }"
)

# ------------------------------------------------------------------------------
# Numbers
# ------------------------------------------------------------------------------


class _NumberLineEdit(_bk.NiceGUIValueWidget):
    """Line edit of a number without the limit of digits.

    Up/Down arrow keys increase/decrease the last digit.
    """

    _is_int = False

    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = _bk.dense_field(ui.input(value=""))
        super().__init__(el, parent=parent)
        self._min: float | None = None
        self._max: float | None = None
        # NiceGUI validates the value on change and shows the message below the field
        el.validation = self._validation_error
        el.on("keydown", self._on_arrow_key, js_handler=_JS_ARROW_KEYS)

    def _parse(self, text: str) -> int | float | None:
        text = text.strip()
        if text == "":
            return None
        value = int(text) if self._is_int else float(text)
        if self._min is not None and value < self._min:
            raise ValueError(f"{value} is smaller than the minimum {self._min}.")
        if self._max is not None and value > self._max:
            raise ValueError(f"{value} is larger than the maximum {self._max}.")
        return value

    def _validation_error(self, text: str | None) -> str | None:
        try:
            self._parse(text or "")
        except ValueError as e:
            if self._is_int and "invalid literal" in str(e):
                return "Not an integer."
            if "could not convert" in str(e):
                return "Not a number."
            return str(e)
        return None

    def _on_arrow_key(self, e: GenericEventArguments) -> None:
        text = (self._value_el.value or "").strip()
        direction = 1 if e.args == 1 else -1
        try:
            if self._is_int:
                value: Any = int(text or "0") + direction
            else:
                dec = Decimal(text or "0")
                step = Decimal(1).scaleb(min(dec.as_tuple().exponent, 0))
                value = dec + direction * step
        except (ValueError, InvalidOperation):
            return
        if self._min is not None and value < self._min:
            return
        if self._max is not None and value > self._max:
            return
        self._value_el.value = str(value)

    def _mgui_get_value(self) -> Any:
        return self._parse(self._value_el.value or "")

    def _mgui_set_value(self, value: Any) -> None:
        if value is None or value == "":
            text = ""
        elif isinstance(value, str):
            text = value
        else:
            text = float_to_str(int(value) if self._is_int else value)
        self._value_el.value = text

    def _mgui_get_min(self) -> float | None:
        return self._min

    def _mgui_set_min(self, value: float | None) -> None:
        self._min = value
        self._value_el.validate(return_result=False)

    def _mgui_get_max(self) -> float | None:
        return self._max

    def _mgui_set_max(self, value: float | None) -> None:
        self._max = value
        self._value_el.validate(return_result=False)


class _IntLineEdit(_NumberLineEdit):
    _is_int = True


class _RangedLineEdit(ValueWidget):
    # `None` is shown as empty, so magicgui>=0.11 must not wrap this widget in an
    # `OptionalEdit` (older magicgui ignores this attribute)
    supports_none = True

    _backend_type: type[_NumberLineEdit] = _NumberLineEdit

    def __init__(self, value=Undefined, min=Undefined, max=Undefined, **kwargs):
        kwargs.pop("widget_type", None)
        ValueWidget.__init__(self, widget_type=self._backend_type, **kwargs)
        if min is not Undefined:
            self.min = min
        if max is not Undefined:
            self.max = max
        if value is not Undefined:
            self.value = value

    @property
    def min(self):
        return self._widget._mgui_get_min()

    @min.setter
    def min(self, value):
        self._widget._mgui_set_min(value)

    @property
    def max(self):
        return self._widget._mgui_get_max()

    @max.setter
    def max(self, value):
        self._widget._mgui_set_max(value)

    def get_value(self):
        val = super().get_value()
        if val is None and not self._nullable:
            raise ValueError(f"Must specify a value for {self.label!r}")
        return val

    def set_value(self, value):
        if value is None and not self._nullable:
            raise ValueError(f"Value for {self.label!r} cannot be None")
        super().set_value(value)


class IntEdit(_RangedLineEdit):
    """Line edit for integer values."""

    _backend_type = _IntLineEdit


class FloatEdit(_RangedLineEdit):
    """Line edit for float values."""

    _backend_type = _NumberLineEdit


class _ListEdit(ValueWidget):
    _item_type: type = int

    def __init__(self, value=Undefined, **kwargs):
        kwargs.pop("widget_type", None)
        ValueWidget.__init__(self, value=value, widget_type=_bk.LineEdit, **kwargs)

    def get_value(self) -> list:
        text = super().get_value()
        if text.strip() == "":
            return []
        return [self._item_type(part) for part in text.split(",")]

    def set_value(self, value):
        if value is None:
            if not self._nullable:
                raise ValueError(f"Value for {self.label!r} cannot be None")
            text = ""
        else:
            text = ", ".join(float_to_str(self._item_type(v)) for v in value)
        super().set_value(text)


class IntListEdit(_ListEdit):
    """Line edit for comma-separated integers."""

    _item_type = int


class FloatListEdit(_ListEdit):
    """Line edit for comma-separated floats."""

    _item_type = float


# ------------------------------------------------------------------------------
# Booleans
# ------------------------------------------------------------------------------


class _Switch(_bk.ButtonMixin, _bk.NiceGUIValueWidget, protocols.ButtonWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        super().__init__(ui.switch("", value=False).props("dense"), parent=parent)

    def _post_get_hook(self, value: Any) -> bool:
        return bool(value)

    def _pre_set_hook(self, value: Any) -> bool:
        return bool(value)


class ToggleSwitch(ButtonWidget):
    """A toggle switch widget behaves like a check box."""

    def __init__(self, **kwargs):
        kwargs.pop("widget_type", None)
        super().__init__(widget_type=_Switch, **kwargs)


# ------------------------------------------------------------------------------
# Windows and models
# ------------------------------------------------------------------------------


def _norm_types(types: str | Iterable[str] | None) -> list[str] | None:
    if types is None:
        return None
    if isinstance(types, str):
        types = [types]
    out = list(types)
    for t in out:
        if not isinstance(t, str):
            raise TypeError(f"types must be a str or a list of str, got {t!r}")
    return out


def list_windows(types: list[str] | None = None) -> list[tuple[str, SubWindow]]:
    """List the (unique title, window) of the current main window.

    The current window comes first. Parametric windows are excluded.
    """
    from himena.widgets import ParametricWindow, current_instance

    try:
        main = current_instance()
    except Exception:
        return []
    windows: list[SubWindow] = []
    if (current := main.current_window) is not None:
        windows.append(current)
    for win in main.iter_windows():
        if all(win is not each for each in windows):
            windows.append(win)
    out: list[tuple[str, SubWindow]] = []
    names: set[str] = set()
    for win in windows:
        if isinstance(win, ParametricWindow) or not win.is_alive:
            continue
        if types is not None:
            try:
                model_type = win.model_type()
            except Exception:
                model_type = None
            if model_type is None or not any(is_subtype(model_type, t) for t in types):
                continue
        name = win.title
        count = 2
        while name in names:
            name = f"{win.title} ({count})"
            count += 1
        names.add(name)
        out.append((name, win))
    return out


def _to_window(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        from himena.widgets import current_instance

        if (win := current_instance().window_for_id(value)) is None:
            raise ValueError(f"No window with ID {value}.")
        return win
    return value


def _types_match(types: list[str] | None, source: DragSource) -> bool:
    if types is None:
        return True
    model_type = source.type
    return model_type is not None and any(is_subtype(model_type, t) for t in types)


def _is_droppable_window(source: DragSource) -> bool:
    from himena.widgets import ParametricWindow

    return (
        source.is_window
        and source.window is not None
        and not isinstance(source.window, ParametricWindow)
    )


def _set_drop_handler(widget: Any) -> None:
    from himena.web._drag import set_drop_handler

    set_drop_handler(
        _bk.root_element(widget), widget._accepts_drop, widget._drop_source
    )


class SubWindowDrop(CategoricalWidget):
    """Choose a window of the main window (the drop area in the Qt backend).

    The list of windows is updated when the dropdown is opened. A window can also be
    dropped here by dragging its title bar with the middle button (or Ctrl + left
    button).
    """

    def __init__(self, value=Undefined, *, types=None, layout=None, **kwargs):
        self._types = _norm_types(types)
        kwargs.pop("choices", None)
        kwargs.pop("widget_type", None)
        super().__init__(
            value=value,
            choices=self._list_windows,
            widget_type=_bk.ComboBox,
            **kwargs,
        )
        _set_drop_handler(self)

    def _list_windows(self, *_) -> list[tuple[str, Any]]:
        return list_windows(self._types)

    def _accepts_drop(self, source: DragSource) -> bool:
        return (
            self.enabled
            and _is_droppable_window(source)
            and _types_match(self._types, source)
        )

    def _drop_source(self, source: DragSource) -> None:
        self.value = source.window

    @property
    def value(self):
        return BaseValueWidget.value.fget(self)

    @value.setter
    def value(self, value):
        self.set_value(value)

    def set_value(self, value: Any) -> None:
        value = self._normalize_value(value)
        if value is not None and all(value is not c for c in self.choices):
            self.reset_choices()
            if all(value is not c for c in self.choices):
                raise ValueError(f"{value!r} is not a valid choice.")
        super().set_value(value)

    def _normalize_value(self, value: Any) -> Any:
        return _to_window(value)

    def _get_window(self) -> Any:
        out = super().get_value()
        if out is None and not self._nullable:
            raise ValueError(f"No window is specified to {self.label!r}.")
        return out

    def get_value(self) -> SubWindow:
        return self._get_window()


class ModelDrop(SubWindowDrop):
    """Choose a window and get its model (the drop area in the Qt backend)."""

    def __init__(self, value=Undefined, **kwargs):
        # models given as the value, which are not of any window
        self._models: list[tuple[str, WidgetDataModel]] = []
        super().__init__(value=value, **kwargs)

    def _list_windows(self, *_) -> list[tuple[str, Any]]:
        return [*super()._list_windows(), *self._models]

    def _normalize_value(self, value: Any) -> Any:
        if isinstance(value, WidgetDataModel):
            if all(value is not model for _, model in self._models):
                self._models.append((f"✓ {value.title or 'model'}", value))
                self.reset_choices()
            return value
        return _to_window(value)

    def get_value(self) -> WidgetDataModel:
        out = self._get_window()
        if out is None or isinstance(out, WidgetDataModel):
            return out
        return out.to_model()

    def _accepts_drop(self, source: DragSource) -> bool:
        if not self.enabled or source.model is None:
            return False
        if source.is_window and not _is_droppable_window(source):
            return False
        return _types_match(self._types, source)

    def _drop_source(self, source: DragSource) -> None:
        self.value = source.window if source.is_window else source.data_model()


class SubWindowListDrop(CategoricalWidget):
    """Choose windows of the main window (the drop list in the Qt backend)."""

    _allow_multiple = True
    # No selection is `[]`, not `None`, unlike the other categorical widgets
    supports_none = False

    def __init__(self, value=Undefined, *, types=None, layout=None, **kwargs):
        self._types = _norm_types(types)
        kwargs.pop("choices", None)
        kwargs.pop("widget_type", None)
        super().__init__(
            value=value,
            choices=self._list_windows,
            widget_type=_bk.Select,
            **kwargs,
        )
        _set_drop_handler(self)

    def _list_windows(self, *_) -> list[tuple[str, Any]]:
        return list_windows(self._types)

    def _accepts_drop(self, source: DragSource) -> bool:
        return (
            self.enabled
            and _is_droppable_window(source)
            and _types_match(self._types, source)
        )

    def _drop_source(self, source: DragSource) -> None:
        windows = SubWindowListDrop.get_value(self)
        if all(win is not source.window for win in windows):
            self.value = [*windows, source.window]

    @property
    def value(self):
        return BaseValueWidget.value.fget(self)

    @value.setter
    def value(self, value):
        self.set_value(value)

    def set_value(self, value: Any) -> None:
        windows = [_to_window(v) for v in (value or [])]
        if any(all(w is not c for c in self.choices) for w in windows):
            self.reset_choices()
        super().set_value(windows)

    def get_value(self) -> list[SubWindow]:
        return list(super().get_value())


class ModelListDrop(SubWindowListDrop):
    """Choose windows and get their models (the drop list in the Qt backend)."""

    def get_value(self) -> list[WidgetDataModel]:
        return [win.to_model() for win in super().get_value()]


# ------------------------------------------------------------------------------
# Colors
# ------------------------------------------------------------------------------


class _ColorInput(_bk.NiceGUIValueWidget):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = _bk.dense_field(ui.color_input(value="#000000", preview=True))
        super().__init__(el, parent=parent)

    def _post_get_hook(self, value: Any) -> Color:
        return Color(value or "black")

    def _pre_set_hook(self, value: Any) -> str:
        return Color(value).hex


class ColorEdit(ValueWidget[Color]):
    """Edit a color (`cmap.Color`)."""

    def __init__(self, value=Undefined, **kwargs):
        kwargs.pop("widget_type", None)
        super().__init__(value=value, widget_type=_ColorInput, **kwargs)


_DEFAULT_COLORMAPS = [
    "gray",
    "viridis",
    "magma",
    "inferno",
    "plasma",
    "cividis",
    "turbo",
    "hot",
    "coolwarm",
    "twilight",
]


def colormap_gradient(cmap: Colormap, n: int = 16) -> str:
    """CSS gradient of the colormap."""
    lut = np.asarray(cmap.lut(n))
    stops = ", ".join(
        f"rgba({r * 255:.0f}, {g * 255:.0f}, {b * 255:.0f}, {a:.3g}) "
        f"{i / (n - 1) * 100:.1f}%"
        for i, (r, g, b, a) in enumerate(lut)
    )
    return f"linear-gradient(90deg, {stops})"


class _ColormapSelect(_bk.NiceGUIValueWidget):
    def __init__(
        self,
        parent: Any = None,
        category: str | None = None,
        defaults: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        names = [str(name) for name in (defaults or [])]
        if category:
            names.extend(n for n in get_colormaps(category) if n not in names)
        if not names:
            names = list(_DEFAULT_COLORMAPS)
        root = ui.element("div").classes("himena-mgui-colormap")
        with root:
            select = _bk.dense_field(
                ui.select(
                    names,
                    value=names[0],
                    with_input=True,
                    new_value_mode="add-unique",
                )
            ).props("options-dense")
            self._swatch = ui.element("div").classes("himena-mgui-colormap-swatch")
        super().__init__(root, value_element=select, parent=parent)
        select.on_value_change(self._update_swatch)
        self._update_swatch()

    def _disableable_elements(self):
        return [self._value_el]

    def _update_swatch(self) -> None:
        try:
            css = colormap_gradient(self._mgui_get_value())
        except Exception:
            css = "transparent"
        self._swatch._style["background"] = css
        self._swatch.update()

    def _post_get_hook(self, value: Any) -> Colormap:
        return Colormap(value)

    def _mgui_set_value(self, value: Any) -> None:
        if isinstance(value, Colormap):
            name = value.name
        else:
            name = str(Colormap(value).name) if not isinstance(value, str) else value
        select = self._value_el
        if name not in select.options:
            select.set_options([*select.options, name])
        select.value = name


class ColormapEdit(ValueWidget[Colormap]):
    """Choose a colormap (`cmap.Colormap`)."""

    def __init__(self, value=Undefined, **kwargs):
        if category := kwargs.pop("category", None):
            backend_kwargs = {"category": category}
        elif defaults := kwargs.pop("defaults", None):
            backend_kwargs = {"defaults": defaults}
        else:
            backend_kwargs = {}
        kwargs.pop("widget_type", None)
        super().__init__(
            value=value,
            widget_type=_ColormapSelect,
            backend_kwargs=backend_kwargs,
            **kwargs,
        )


# ------------------------------------------------------------------------------
# Paths
# ------------------------------------------------------------------------------

_MULTI_FILE_SEPARATOR = ";"


class FileEdit(ValuedContainerWidget["Path | list[Path] | None"]):
    """Enter a path, or choose one in the file dialog of himena."""

    # `None` is shown as empty, so magicgui>=0.11 must not wrap this widget in an
    # `OptionalEdit` (older magicgui ignores this attribute)
    supports_none = True

    def __init__(
        self,
        mode: FileDialogMode | str = FileDialogMode.EXISTING_FILE,
        filter: str | None = None,
        value=Undefined,
        **kwargs,
    ):
        self._mode = FileDialogMode(mode)
        self._filter = filter
        self._line_edit = LineEdit()
        self._line_edit.native.props('placeholder="Enter or select file(s)"')
        self._browse_btn = PushButton(text="...", tooltip="Browse file(s) ...")
        kwargs.pop("widget_type", None)
        kwargs.setdefault("layout", "horizontal")
        kwargs.setdefault("labels", False)
        super().__init__(
            value=value, widgets=[self._line_edit, self._browse_btn], **kwargs
        )
        self.margins = (0, 0, 0, 0)
        self._line_edit.changed.connect(self._on_text_changed)
        self._browse_btn.changed.connect(self._on_browse)

    @property
    def mode(self) -> FileDialogMode:
        return self._mode

    @mode.setter
    def mode(self, value: FileDialogMode | str) -> None:
        self._mode = FileDialogMode(value)

    @property
    def filter(self) -> str | None:
        return self._filter

    @filter.setter
    def filter(self, value: str | None) -> None:
        self._filter = value

    def _on_text_changed(self) -> None:
        try:
            value = self.get_value()
        except Exception:
            return
        self.changed.emit(value)

    def _on_browse(self) -> None:
        start = self._line_edit.value.split(_MULTI_FILE_SEPARATOR)[0].strip()
        result = _bk.show_file_dialog(
            self._mode,
            caption=self._browse_btn.tooltip or None,
            start_path=start or None,
            filter=self._filter,
        )
        if result:
            self.set_value(result if isinstance(result, str) else list(result))

    def get_value(self) -> Path | list[Path] | None:
        text = self._line_edit.value.strip()
        if not text:
            return None
        parts = [p.strip() for p in text.split(_MULTI_FILE_SEPARATOR) if p.strip()]
        paths = [Path(p).expanduser().absolute() for p in parts]
        if self._mode is FileDialogMode.EXISTING_FILES:
            return paths
        return paths[0]

    def set_value(self, value: Any) -> None:
        if value is None:
            text = ""
        elif isinstance(value, (list, tuple)):
            if self._mode is not FileDialogMode.EXISTING_FILES:
                raise ValueError("Cannot set multiple files in this file mode")
            text = _MULTI_FILE_SEPARATOR.join(str(p) for p in value)
        else:
            text = str(value)
        self._line_edit.value = text


# ------------------------------------------------------------------------------
# Others
# ------------------------------------------------------------------------------


class TupleEdit(BaseTupleEdit):
    """Tuple of widgets, which are created by the type map of the web backend."""

    @classmethod
    def _get_type_map(cls) -> TypeMap:
        from himena.web.magicgui._register import get_type_map

        return get_type_map()


class _ToggleButtonGroup(_bk.CategoricalBase, protocols.SupportsOrientation):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        el = ui.toggle({}, value=None).props("dense no-caps unelevated")
        el.classes("himena-mgui-toggle-buttons")
        super().__init__(el, parent=parent)
        self._orientation = "horizontal"

    def _mgui_set_orientation(self, value: str) -> None:
        self._orientation = value
        if value == "vertical":
            self._el.classes(add="himena-mgui-vertical")
        else:
            self._el.classes(remove="himena-mgui-vertical")

    def _mgui_get_orientation(self) -> str:
        return self._orientation


class ToggleButtons(CategoricalWidget, _OrientationMixin):
    """Buttons to choose one of the choices."""

    def __init__(self, choices=(), orientation: str = "horizontal", **kwargs):
        kwargs["widget_type"] = _ToggleButtonGroup
        super().__init__(choices=choices, **kwargs)
        self.orientation = orientation
        if (
            kwargs.get("value", Undefined) is Undefined
            and choices
            and not self._nullable
        ):
            self.value = self.choices[0]


_DTYPE_KINDS = {"i": "int", "u": "uint", "f": "float", "c": "complex", "b": "bool"}
_DTYPE_DEPTHS = {
    "int": [8, 16, 32, 64],
    "uint": [8, 16, 32, 64],
    "float": [16, 32, 64, 128],
    "complex": [64, 128, 256],
    "bool": [],
}


def _available_depths(kind: str) -> list[str]:
    out = []
    for depth in _DTYPE_DEPTHS[kind]:
        try:
            np.dtype(f"{kind}{depth}")
        except TypeError:
            continue
        out.append(str(depth))
    return out


class _DTypeEdit(_bk.NiceGUIWidget, protocols.ValueWidgetProtocol):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        root = ui.element("div").classes("himena-mgui-dtype")
        with root:
            self._kind = _bk.dense_field(ui.select(list(_DTYPE_KINDS.values())))
            self._depth = _bk.dense_field(ui.select([]))
        self._kind.props("options-dense")
        self._depth.props("options-dense")
        super().__init__(root, parent)
        self._callbacks: list[Callable[[Any], Any]] = []
        self._blocked = False
        self._kind.on_value_change(self._on_kind_changed)
        self._depth.on_value_change(self._emit)
        self._set_dtype(np.dtype("float64"))

    def _disableable_elements(self):
        return [self._kind, self._depth]

    def _on_kind_changed(self) -> None:
        depths = _available_depths(self._kind.value or "float")
        self._depth.set_options(depths, value=depths[0] if depths else None)
        self._depth.set_visibility(bool(depths))
        self._emit()

    def _emit(self) -> None:
        if self._blocked:
            return
        value = self._mgui_get_value()
        for callback in self._callbacks:
            callback(value)

    def _set_dtype(self, dtype: np.dtype) -> None:
        kind = _DTYPE_KINDS[dtype.kind]
        depths = _available_depths(kind)
        self._blocked = True
        try:
            self._kind.value = kind
            depth = str(dtype.itemsize * 8) if depths else None
            self._depth.set_options(depths, value=depth)
            self._depth.set_visibility(bool(depths))
        finally:
            self._blocked = False

    def _mgui_get_value(self) -> np.dtype:
        kind = self._kind.value or "float"
        if kind == "bool":
            return np.dtype("bool")
        return np.dtype(f"{kind}{self._depth.value}")

    def _mgui_set_value(self, value: Any) -> None:
        self._set_dtype(np.dtype(value))
        self._emit()

    def _mgui_bind_change_callback(self, callback: Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)


class NumericDTypeEdit(ValueWidget[str]):
    """Choose a numeric data type."""

    def __init__(self, value=Undefined, **kwargs):
        if value is Undefined:
            value = "float64"
        elif isinstance(value, np.dtype):
            value = str(value)
        kwargs.pop("widget_type", None)
        super().__init__(value=value, widget_type=_DTypeEdit, **kwargs)
