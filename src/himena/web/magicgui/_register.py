"""Type map of the web backend and the translation of Qt widget types."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Annotated, Any, get_args, get_origin

from cmap import Color, Colormap
from magicgui.type_map import TypeMap

import himena.magicgui
from himena.types import WidgetDataModel
from himena.web.magicgui import _widgets as _w
from himena.widgets import SubWindow

TYPE_MAP = TypeMap()


def _register_types() -> None:
    TYPE_MAP.register_type(WidgetDataModel, widget_type=_w.ModelDrop)
    TYPE_MAP.register_type(list[WidgetDataModel], widget_type=_w.ModelListDrop)
    TYPE_MAP.register_type(SubWindow, widget_type=_w.SubWindowDrop)
    TYPE_MAP.register_type(list[SubWindow], widget_type=_w.SubWindowListDrop)
    TYPE_MAP.register_type(bool, widget_type=_w.ToggleSwitch)
    TYPE_MAP.register_type(int, widget_type=_w.IntEdit)
    TYPE_MAP.register_type(float, widget_type=_w.FloatEdit)
    TYPE_MAP.register_type(list[int], widget_type=_w.IntListEdit)
    TYPE_MAP.register_type(list[float], widget_type=_w.FloatListEdit)
    TYPE_MAP.register_type(Color, widget_type=_w.ColorEdit)
    TYPE_MAP.register_type(Colormap, widget_type=_w.ColormapEdit)
    TYPE_MAP.register_type(Path, widget_type=_w.FileEdit)
    TYPE_MAP.register_type(tuple, widget_type=_w.TupleEdit)

    # remove non-serializable types from the magicgui type map
    TYPE_MAP._simple_types.pop(range, None)
    TYPE_MAP._simple_types.pop(slice, None)


_register_types()


def get_type_map() -> TypeMap:
    """Get the magicgui type map of the web backend."""
    return TYPE_MAP


# Widgets in `himena.qt.magicgui` and their web versions.
WEB_WIDGETS: dict[str, type] = {
    cls.__name__: cls
    for cls in [
        _w.IntEdit,
        _w.FloatEdit,
        _w.IntListEdit,
        _w.FloatListEdit,
        _w.ToggleSwitch,
        _w.ModelDrop,
        _w.ModelListDrop,
        _w.SubWindowDrop,
        _w.SubWindowListDrop,
        _w.ColorEdit,
        _w.ColormapEdit,
        _w.FileEdit,
        _w.TupleEdit,
        _w.ToggleButtons,
        _w.NumericDTypeEdit,
    ]
}


def to_web_widget_type(widget_type: Any) -> Any:
    """Convert a widget type of `himena.qt.magicgui` to the one for the web backend.

    Other widget types are returned as is. The backend-independent widgets, which are
    re-exported by `himena.qt.magicgui`, are converted to those of `himena.magicgui`.
    """
    if isinstance(widget_type, str):
        if not widget_type.startswith("himena.qt."):
            return widget_type
        module, _, name = widget_type.rpartition(".")
    elif isinstance(widget_type, type):
        module, name = widget_type.__module__, widget_type.__name__
        if not module.startswith("himena.qt."):
            return widget_type
    else:
        return widget_type
    if (web_type := WEB_WIDGETS.get(name)) is not None:
        return web_type
    if name in himena.magicgui.__all__:
        return getattr(himena.magicgui, name)
    raise TypeError(
        f"Widget type {module}.{name} is a Qt widget, which cannot be used in the web "
        "backend."
    )


def translate_signature(sig: inspect.Signature) -> inspect.Signature:
    """Replace the Qt widget types in the `Annotated` options with the web ones."""
    params = []
    for param in sig.parameters.values():
        annotation = param.annotation
        if get_origin(annotation) is Annotated:
            typ, *metadata = get_args(annotation)
            if metadata and isinstance(opts := metadata[0], dict):
                new_opts = _translate_options(opts)
                if new_opts is not opts:
                    annotation = Annotated[(typ, new_opts, *metadata[1:])]
                    param = param.replace(annotation=annotation)
        params.append(param)
    return sig.replace(parameters=params)


def _translate_options(opts: dict[str, Any]) -> dict[str, Any]:
    if "widget_type" not in opts:
        return opts
    widget_type = to_web_widget_type(opts["widget_type"])
    if widget_type is opts["widget_type"]:
        return opts
    return {**opts, "widget_type": widget_type}
