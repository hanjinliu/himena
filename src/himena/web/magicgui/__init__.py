"""magicgui for the web backend.

This package implements a NiceGUI backend of magicgui, so that GUIs generated from
function signatures (parametric widgets, `magicgui` decorated functions, etc.) work in
the web backend. The widgets of `himena.qt.magicgui` have their web versions here.
"""

from himena.web.magicgui._app import (
    NiceGUIApplication,
    get_app,
    use_nicegui_app,
)
from himena.web.magicgui._register import (
    get_type_map,
    to_web_widget_type,
    translate_signature,
)
from himena.web.magicgui._widgets import (
    ColorEdit,
    ColormapEdit,
    FileEdit,
    FloatEdit,
    FloatListEdit,
    IntEdit,
    IntListEdit,
    ModelDrop,
    ModelListDrop,
    NumericDTypeEdit,
    SubWindowDrop,
    SubWindowListDrop,
    ToggleButtons,
    ToggleSwitch,
    TupleEdit,
)

__all__ = [
    "NiceGUIApplication",
    "get_app",
    "use_nicegui_app",
    "get_type_map",
    "to_web_widget_type",
    "translate_signature",
    "ColorEdit",
    "ColormapEdit",
    "FileEdit",
    "FloatEdit",
    "FloatListEdit",
    "IntEdit",
    "IntListEdit",
    "ModelDrop",
    "ModelListDrop",
    "NumericDTypeEdit",
    "SubWindowDrop",
    "SubWindowListDrop",
    "ToggleButtons",
    "ToggleSwitch",
    "TupleEdit",
]
