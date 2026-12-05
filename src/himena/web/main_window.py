from __future__ import annotations

from typing import TYPE_CHECKING

from nicegui.element import Element

from himena.widgets import MainWindow
from himena.web._main_window import WebMainWindow

if TYPE_CHECKING:
    from app_model import Application
    from himena.style import Theme


class MainWindowWeb(MainWindow[Element]):
    """Main window with the web (NiceGUI) backend."""

    _backend_main_window: WebMainWindow

    def __init__(self, app: Application, theme: Theme) -> None:
        backend = WebMainWindow(app=app)
        super().__init__(backend, app, theme)
        backend._himena_main_window = self
        backend._update_context()

    @property
    def url(self) -> str:
        """URL of the page that shows this main window."""
        return self._backend_main_window.url
