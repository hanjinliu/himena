"""Backend-independent matplotlib support of himena standard plot models.

The conversion from the plot models to matplotlib artists is shared by the Qt and web
canvases. Importing this package does not select a matplotlib backend.
"""

from himena_builtins._mpl._config import MatplotlibCanvasConfigs
from himena_builtins._mpl._conversion import (
    convert_plot_layout,
    update_model_axis_by_mpl,
)
from himena_builtins._mpl._register import convert_plot_model, register_plot_model

TIGHT_LAYOUT_PAD = 1.02

__all__ = [
    "TIGHT_LAYOUT_PAD",
    "MatplotlibCanvasConfigs",
    "convert_plot_layout",
    "convert_plot_model",
    "register_plot_model",
    "update_model_axis_by_mpl",
]
