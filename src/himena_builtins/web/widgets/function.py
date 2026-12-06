"""Function viewer of the web backend."""

from __future__ import annotations

from functools import partial
import inspect
from inspect import getsource
from types import FunctionType
from typing import TYPE_CHECKING, Any, Callable

from nicegui import ui

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards.model_meta import FunctionMeta
from himena.types import WidgetDataModel

if TYPE_CHECKING:
    from himena.style import Theme


class WebFunctionEdit(ui.element):
    """Widget for a Python function.

    The source code of the function is shown if available. For a `functools.partial`
    object, the bound arguments are also shown.
    """

    __himena_widget_id__ = "builtins:WebFunctionEdit"
    __himena_display_name__ = "Built-in Function Editor"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-function-edit")
        self._code_theme = "basicLight"
        with self:
            ui.label("f(x) =").classes("himena-function-label")
            self._code = ui.codemirror("", theme=self._code_theme).classes(
                "himena-function-code"
            )
            self._parameter_edit = ui.element("div").classes("himena-function-params")
        self._code.set_enabled(False)  # read-only
        self._editable = True
        self._parameter_widgets: list[WebPythonLiteralLineEdit] = []
        self._model_type = StandardType.FUNCTION
        self._func_orig: Callable | None = None
        self._has_source_code = False
        self._control: WebFunctionEditControl | None = None

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        if not callable(func := model.value):
            raise TypeError(f"Input value must be callable, got {type(func)}.")
        if isinstance(func, partial):
            _func = func.func
            self._set_parameters(_bound_arguments(func))
        else:
            _func = func
            self._set_parameters({})
        # try to get the source
        code_text: str | None = None
        if isinstance(meta := model.metadata, FunctionMeta):
            code_text = meta.source_code
        if code_text is None and isinstance(_func, FunctionType):
            try:
                code_text = getsource(_func)
            except Exception:
                # local function etc.
                code_text = None
        self._func_orig = func
        if code_text:
            self._code.set_value(code_text)
            self._code.set_language("Python")
            self._has_source_code = True
        else:
            self._code.set_value(repr(_func))
            self._code.set_language(None)
            self._has_source_code = False
        self._update_control_repr()

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=self._func_orig,
            type=self.model_type(),
            metadata=FunctionMeta(
                source_code=self._code.value if self._has_source_code else None
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def control_widget(self) -> WebFunctionEditControl:
        if self._control is None:
            self._control = WebFunctionEditControl()
            self._update_control_repr()
        return self._control

    @validate_protocol
    def is_editable(self) -> bool:
        return self._editable

    @validate_protocol
    def set_editable(self, editable: bool):
        self._editable = editable
        for widget in self._parameter_widgets:
            widget.set_enabled(editable)

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 280, 200 + 28 * len(self._parameter_widgets)

    @validate_protocol
    def theme_changed_callback(self, theme: Theme):
        if theme.is_light_background():
            self._code_theme = "basicLight"
        else:
            self._code_theme = "basicDark"
        self._code.set_theme(self._code_theme)

    def _set_parameters(self, arguments: dict[str, Any]) -> None:
        self._parameter_edit.clear()
        self._parameter_widgets.clear()
        with self._parameter_edit:
            for key, value in arguments.items():
                edit = WebPythonLiteralLineEdit(key, value)
                edit.set_enabled(self._editable)
                self._parameter_widgets.append(edit)

    def _update_control_repr(self):
        if self._control is not None:
            self._control.set_text(_function_type_repr(self._func_orig))


class WebFunctionEditControl(ui.element):
    def __init__(self):
        super().__init__("div")
        self.classes("himena-control")
        with self:
            self._type_label = ui.label("")

    def set_text(self, text: str) -> None:
        self._type_label.set_text(text)


class WebPythonLiteralLineEdit(ui.element):
    """Line edit in "param_name = XYZ" format"""

    def __init__(self, label: str, value: Any | None = None):
        super().__init__("div")
        self.classes("himena-function-param")
        with self:
            self._label = ui.label(f"{label} = ").classes("himena-function-param-label")
            self._value_edit = ui.input().props("dense borderless")
        self._value_edit.classes("himena-function-param-value")
        self.set_value(value)

    def value(self) -> Any | None:
        import ast

        text = self._value_edit.value.strip()
        if text == "":
            return None
        return ast.literal_eval(text)

    def set_value(self, value: Any | None):
        self._value_edit.set_value("" if value is None else repr(value))

    def label(self) -> str:
        return self._label.text.removesuffix(" = ")

    def set_enabled(self, enabled: bool) -> None:
        self._value_edit.set_enabled(enabled)


def _bound_arguments(func: partial) -> dict[str, Any]:
    """The arguments bound to the partial function."""
    try:
        sig = inspect.signature(func.func)
        return dict(sig.bind_partial(*func.args, **func.keywords).arguments)
    except (TypeError, ValueError):
        # not inspectable, or the arguments do not match the signature
        args = {f"args[{i}]": arg for i, arg in enumerate(func.args)}
        return {**args, **func.keywords}


def _function_type_repr(f) -> str:
    if isinstance(f, partial):
        return f"functools.partial of {_function_type_repr(f.func)}"
    ftype = type(f)
    return f"{ftype.__module__}.{ftype.__name__}"
