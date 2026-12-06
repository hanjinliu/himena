"""magicgui widgets and utilities of himena that do not depend on the GUI backend.

The widgets here are made of the standard magicgui widgets, so they work with any
magicgui backend (Qt and the web). The backend-specific widgets are in
`himena.qt.magicgui` and `himena.web.magicgui`.
"""

from himena.magicgui._selection import SelectionEdit
from himena.magicgui._sequences import BaseTupleEdit
from himena.magicgui._utils import float_to_str, get_colormaps
from himena.magicgui._value_getter import SliderRangeGetter
from himena.magicgui._utils import get_magicgui_type_map, get_magicgui_widget_class
from himena.magicgui._plot_elements import (
    ColorOrColorCycleEdit,
    FacePropertyEdit,
    EdgePropertyEdit,
    AxisPropertyEdit,
    DictEdit,
)

__all__ = [
    "SelectionEdit",
    "SliderRangeGetter",
    "BaseTupleEdit",
    "float_to_str",
    "get_colormaps",
    "get_magicgui_type_map",
    "ColorOrColorCycleEdit",
    "FacePropertyEdit",
    "EdgePropertyEdit",
    "AxisPropertyEdit",
    "DictEdit",
    "get_magicgui_widget_class",
]
