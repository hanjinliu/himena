"""The output dock widget, shared by all the backends.

The command is registered only once, here, because the actions are registered in the
registry shared by all the main windows (a Qt and a web main window can exist in the
same process). The widget of the backend of the main window is created when the
command is executed.
"""

from __future__ import annotations

from dataclasses import dataclass
import sys
from typing import TYPE_CHECKING

from himena.consts import MenuId
from himena.plugins import config_field, register_dock_widget_action

if TYPE_CHECKING:
    from himena.widgets import MainWindow

LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


@dataclass
class OutputConfig:
    """Configuration for the output widget."""

    format: str = config_field(
        default="[%(asctime)s %(name)s %(levelname)s]\n%(message)s",
        tooltip="The logger format",
        label="Log Format",
    )
    date_format: str = config_field(
        default="%Y-%m-%d %H:%M:%S",
        tooltip="The logger date format",
        label="Log Date Format",
    )


@register_dock_widget_action(
    title="Output",
    area="right",
    menus=[MenuId.TOOLS_DOCK, MenuId.CORNER],
    keybindings=["Ctrl+Shift+U"],
    singleton=True,
    command_id="builtins:output",
    plugin_configs=OutputConfig(),
    icon="icon-park-outline:log",
)
def install_output_widget(ui: MainWindow):
    """Standard output widget."""
    if _is_web_window(ui):
        from himena_builtins.web.output._widget import get_widget
    else:
        from himena_builtins.qt.output._widget import get_widget

    return get_widget(ui.model_app.name)


def _is_web_window(ui: MainWindow) -> bool:
    # NOTE: a web main window exists only if himena.web is already imported
    mod = sys.modules.get("himena.web.main_window")
    return mod is not None and isinstance(ui, mod.MainWindowWeb)
