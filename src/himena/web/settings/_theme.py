from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from nicegui import ui

from himena.style import Theme, get_global_styles

if TYPE_CHECKING:
    from himena.widgets import MainWindow


class ThemePanel(ui.element):
    """Panel to choose the color theme (applied immediately)."""

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        self._swatches: dict[str, ui.element] = {}
        with self:
            with ui.element("div").classes("himena-theme-grid"):
                for name, theme in get_global_styles().items():
                    swatch = ui.element("div").classes("himena-theme-swatch")
                    swatch.style(_swatch_style(theme))
                    with swatch:
                        ui.label("A")
                    swatch.tooltip(name)
                    swatch.on("click", partial(self.set_theme, name))
                    self._swatches[name] = swatch
            self._current_label = ui.label("").classes("himena-settings-instruction")
        self._update_check_state(main.theme.name)

    def set_theme(self, name: str) -> None:
        """Set the theme of the application and save it to the profile."""
        prof = self._main.app_profile
        prof.theme = name
        prof.save()
        self._update_check_state(name)
        self._main.theme = name

    def _update_check_state(self, name: str) -> None:
        for key, swatch in self._swatches.items():
            if key == name:
                swatch.classes(add="himena-theme-swatch-checked")
            else:
                swatch.classes(remove="himena-theme-swatch-checked")
        self._current_label.set_text(f"Current theme: {name}")


def _swatch_style(theme: Theme) -> str:
    # the upper-left half is the background and the lower-right half is the highlight
    # color, as in the Qt backend
    gradient = (
        f"linear-gradient(135deg, {theme.background_dim} 0%, "
        f"{theme.background_strong} 50%, {theme.highlight_dim} 50%, "
        f"{theme.highlight_strong} 100%)"
    )
    return f"background: {gradient}; color: {theme.foreground}"
