"""The web backend of himena, built on NiceGUI.

Install with `pip install himena[web]`. Widgets for the web backend are NiceGUI
elements; register them with `himena.plugins.register_widget_class` just like Qt
widgets.
"""

from himena.web.main_window import MainWindowWeb
from himena.web.registry import register_widget_class

__all__ = ["MainWindowWeb", "register_widget_class"]
