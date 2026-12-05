import importlib.util
import os

from himena.consts import StandardType
from himena.plugins import register_widget_class

BACKEND_HIMENA_WEB = "module://himena_builtins.web.plot._canvas"


def register_mpl_widget():
    if importlib.util.find_spec("matplotlib") is None:
        return
    # `plt.show()` adds the figures to the main window
    os.environ["MPLBACKEND"] = BACKEND_HIMENA_WEB

    from himena_builtins._mpl import MatplotlibCanvasConfigs
    from himena_builtins.web.plot._canvas import (
        WebMatplotlibCanvas,
        WebModelMatplotlibCanvas,
        WebModelMatplotlibCanvasStack,
    )

    register_widget_class(
        StandardType.PLOT,
        WebModelMatplotlibCanvas,
        priority=0,
        plugin_configs=MatplotlibCanvasConfigs(),
    )
    register_widget_class(
        StandardType.PLOT_STACK,
        WebModelMatplotlibCanvasStack,
        priority=0,
        plugin_configs=MatplotlibCanvasConfigs(),
    )
    register_widget_class(StandardType.MPL_FIGURE, WebMatplotlibCanvas, priority=0)


register_mpl_widget()
