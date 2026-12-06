from functools import wraps
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Callable, overload, TypeVar, TYPE_CHECKING
import warnings
from app_model.types import Action
from himena._descriptors import NoNeedToSave, SaveToPath
from himena._utils import get_display_name, get_widget_class_id
from himena._app_model import AppContext as ctx
from himena.plugins.actions import AppActionRegistry, PluginConfigTuple
from himena.plugins._utils import type_to_expression

from himena.types import WidgetDataModel

if TYPE_CHECKING:
    from himena.plugins.actions import PluginConfigType

_T = TypeVar("_T")
_WIDGET_ID_TO_WIDGET_CLASS: dict[str, type] = {}
_TO_ASSIGN = ("__module__", "__name__", "__qualname__", "__doc__", "__type_params__")


def get_widget_class(id: str) -> type | None:
    return _WIDGET_ID_TO_WIDGET_CLASS.get(id)


@overload
def register_widget_class(
    type_: str,
    widget_class: _T,
    priority: int = 100,
    plugin_configs: "PluginConfigType | None" = None,
) -> _T: ...


@overload
def register_widget_class(
    type_: str,
    widget_class: None,
    priority: int = 100,
    plugin_configs: "PluginConfigType | None" = None,
) -> Callable[[_T], _T]: ...


def register_widget_class(type_, widget_class=None, priority=100, plugin_configs=None):
    """Register a frontend widget class for the given model type.

    The `__init__` method of the registered class must not take any argument. The class
    must implement `update_model` method to update the widget state from a
    WidgetDataModel.

    ``` python
    @register_widget("text")
    class MyTextEdit(QtW.QPlainTextEdit):
        def update_model(self, model: WidgetDataModel):
            self.setPlainText(model.value)
    ```

    There are other method names that can be implemented to make the widget more
    functional.

    - `to_model(self) -> WidgetDataModel`:
    - `model_type(self) -> str`:
    - `control_widget(self) -> <widget>`:
    - `is_modified(self) -> bool`:
    - `set_modified(self, modified: bool)`:
    - `size_hint(self) -> tuple[int, int]`:
    - `is_editable(self) -> bool`:
    - `set_editable(self, editable: bool)`:
    - `dropped_callback(self, other: WidgetDataModel)`:
    - `allowed_drop_types(self) -> list[str]`:
    - `display_name(cls) -> str`:
    - `theme_changed_callback(self, theme: Theme)`:
    - `widget_activated_callback(self)`:
    - `widget_closed_callback(self)`:
    - `widget_resized_callback(self, size_old, size_new)`:

    The widget class is registered to the backend it is written for: classes that
    inherit a NiceGUI element are registered to the web backend, others to the Qt
    backend. Set `__himena_backend__ = "web"` (or `"qt"`) to specify it explicitly.
    """

    def inner(wcls):
        backend = _infer_backend(wcls)
        widget_id = get_widget_class_id(wcls)
        is_multi_registration = False
        if existing_class := _WIDGET_ID_TO_WIDGET_CLASS.get(widget_id):
            if existing_class is wcls:
                is_multi_registration = True
            else:
                raise ValueError(
                    f"Widget class with ID {widget_id!r} already assigned for "
                    f"{existing_class}; you must assign a unique ID for each class."
                )
        _WIDGET_ID_TO_WIDGET_CLASS[widget_id] = wcls
        if backend.split(".")[0] == "web":
            from himena.web.registry import register_widget_class as _register
        else:
            from himena.qt import register_widget_class as _register
        _register(type_, wcls, priority=priority)
        fn = OpenDataInFunction(type_, wcls)
        reg = AppActionRegistry.instance()
        reg.add_action(fn.to_action(), is_dynamic=True)
        if not is_multi_registration:
            wcls.__himena_model_type__ = type_

        if plugin_configs:
            cfg_type = type(plugin_configs)
            if widget_id in reg._plugin_default_configs:
                warnings.warn(
                    f"Plugin config for {widget_id!r} already registered; "
                    f"overwriting with new config {plugin_configs}.",
                    UserWarning,
                    stacklevel=2,
                )
            reg._plugin_default_configs[widget_id] = PluginConfigTuple(
                get_display_name(wcls, sep=" ", class_id=False),
                plugin_configs,
                cfg_type,
            )
        return wcls

    return inner if widget_class is None else inner(widget_class)


def widget_classes() -> MappingProxyType[str, type]:
    """Get the mapping of widget ID to widget class."""
    out = {}
    # only look into the registries of the backends already in use
    if (qt_api := sys.modules.get("himena.qt.registry._api")) is not None:
        for widget_list in qt_api._APP_TYPE_TO_QWIDGET.values():
            for item in widget_list:
                out[item.type] = item.widget_class
    if (web_reg := sys.modules.get("himena.web.registry")) is not None:
        for type_, widget_class in web_reg.iter_widget_classes():
            out[type_] = widget_class
    return MappingProxyType(out)


def _infer_backend(wcls: type | Callable) -> str:
    """Infer the GUI backend that the widget class (or factory) is written for."""
    if (backend := getattr(wcls, "__himena_backend__", None)) is not None:
        if backend not in ("qt", "web"):
            raise ValueError(
                f"`__himena_backend__` must be 'qt' or 'web', got {backend!r}."
            )
        return backend
    # a factory function is regarded as a Qt widget unless specified
    for base in getattr(wcls, "__mro__", ()):
        if (base.__module__ or "").split(".")[0] == "nicegui":
            return "web"
    return "qt"


class OpenDataInFunction:
    """Callable class for 'open this data in ...' action."""

    def __init__(self, type_: str, widget_class: type):
        self._display_name = get_display_name(widget_class)
        self._plugin_id = get_widget_class_id(widget_class)
        self._type = type_
        self._enablement = (
            # disable action if the model data type is different
            type_to_expression(self._type)
            # disable action that open the same data in the same widget
            & (ctx.active_window_widget_id != self._plugin_id)
        )

    def __call__(self, model: WidgetDataModel) -> WidgetDataModel:
        if model.save_behavior_override is not None:
            save_behavior_override = model.save_behavior_override
        elif isinstance(model.source, Path):
            save_behavior_override = SaveToPath(path=model.source, ask_overwrite=True)
        else:
            save_behavior_override = NoNeedToSave()
        return model.with_open_plugin(
            self._plugin_id, save_behavior_override=save_behavior_override
        )

    def menu_id(self) -> str:
        return f"/open-in/{self._type}"

    def to_action(self) -> Action:
        @wraps(self, assigned=_TO_ASSIGN)
        def self_func(model: WidgetDataModel) -> WidgetDataModel:
            return self(model)

        return Action(
            id=f"open-in:{self._plugin_id}:{self._type}",
            title=self._display_name,
            tooltip=f"Open this data in {self._display_name}",
            callback=self_func,
            enablement=self._enablement,
            menus=[{"id": self.menu_id(), "group": "open-in"}],
        )
