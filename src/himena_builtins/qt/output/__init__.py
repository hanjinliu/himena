"""Builtin standard output plugin."""

from typing import TYPE_CHECKING
from himena.plugins import register_dock_widget_action
from himena.consts import MenuId
from himena_builtins._output import OutputConfig

if TYPE_CHECKING:
    from himena.widgets import MainWindow

__all__ = ["OutputConfig"]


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
def install_output_widget(ui: "MainWindow"):
    """Standard output widget."""
    from himena_builtins.qt.output._widget import get_widget

    return get_widget(ui.model_app.name)
