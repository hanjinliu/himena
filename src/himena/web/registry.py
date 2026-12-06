"""Registry of the web (NiceGUI) widget classes."""

from __future__ import annotations

from typing import Callable, TypeVar, overload

from himena.types import WidgetClassTuple
from himena.utils.misc import is_subtype

# NOTE: Different applications may use different widgets for the same data type.
_APP_TYPE_TO_WEB_WIDGET: dict[str | None, list[WidgetClassTuple]] = {}

_F = TypeVar("_F", bound=type)


@overload
def register_widget_class(
    type_: str, widget_class: _F, app: str | None = None, priority: int = 100
) -> _F: ...
@overload
def register_widget_class(
    type_: str, widget_class: None = None, app: str | None = None, priority: int = 100
) -> Callable[[_F], _F]: ...


def register_widget_class(type_, widget_class=None, app=None, priority=100):
    """Register a web widget class for the given model type.

    Plugin developers usually use `himena.plugins.register_widget_class`, which calls
    this function if the class is a web widget (a subclass of a NiceGUI element, or
    a class with `__himena_backend__ = "web"`).
    """
    if app is not None and not isinstance(app, str):
        raise TypeError(f"App name must be a string, got {app!r}")
    if not isinstance(type_, str):
        raise TypeError(f"Type must be a string, got {type_!r}")

    def _inner(wdt_class):
        _APP_TYPE_TO_WEB_WIDGET.setdefault(app, []).append(
            WidgetClassTuple(type_, wdt_class, priority)
        )
        return wdt_class

    return _inner if widget_class is None else _inner(widget_class)


def list_widget_class(
    app_name: str,
    type: str,
) -> tuple[list[WidgetClassTuple], type]:
    """List registered web widget classes for the given app and super-type."""
    from himena.web._fallback import WebFallbackWidget

    widget_list = _APP_TYPE_TO_WEB_WIDGET.get(None, [])
    if app_name in _APP_TYPE_TO_WEB_WIDGET:
        widget_list = _APP_TYPE_TO_WEB_WIDGET[app_name] + widget_list
    return [
        item for item in widget_list if is_subtype(type, item.type)
    ], WebFallbackWidget


def iter_widget_classes():
    """Iterate over all the registered (type, widget class) pairs."""
    for widget_list in _APP_TYPE_TO_WEB_WIDGET.values():
        for item in widget_list:
            yield item.type, item.widget_class
