from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from nicegui import ui
from nicegui.element import Element

from himena.web._dialogs import dialog_title_row
from himena.web.settings._configs import PluginConfigs
from himena.web.settings._keybind_edit import KeybindEdit
from himena.web.settings._plugins import PluginListEditor
from himena.web.settings._startup_commands import StartupCommandsPanel
from himena.web.settings._theme import ThemePanel
from himena.web.settings._warning_filters import WarningFilterPanel

if TYPE_CHECKING:
    from himena.widgets import MainWindow

# (name in the list, title of the panel, panel factory)
_PANELS: list[tuple[str, str, Callable[[MainWindow], Element]]] = [
    ("Appearance", "Color Theme", ThemePanel),
    ("Plugins", "Plugins", PluginListEditor),
    ("Startup", "Startup Commands", StartupCommandsPanel),
    ("Keybindings", "Keybindings", KeybindEdit),
    ("Configurations", "Plugin Configurations", PluginConfigs),
    ("Warnings", "Warning Filters", WarningFilterPanel),
]


class SettingsDialog(ui.dialog):
    """The dialog to edit the application profile.

    The panels are listed at the left. Each panel is built when it is opened for the
    first time.
    """

    def __init__(self, main: MainWindow) -> None:
        super().__init__()
        self._main = main
        self._slots: dict[str, Element] = {}
        self._panels: dict[str, Element] = {}
        first = _PANELS[0][0]
        with self, ui.card().classes("himena-dialog-card himena-settings-card"):
            dialog_title_row("Settings", self.close)
            with ui.element("div").classes("himena-settings-body"):
                with ui.element("div").classes("himena-settings-side"):
                    self._tabs = ui.tabs(value=first, on_change=self._on_tab_changed)
                    self._tabs.props("vertical dense no-caps align=left")
                    self._tabs.classes("himena-settings-tabs")
                    with self._tabs:
                        for name, _, _ in _PANELS:
                            ui.tab(name)
                    ui.space()
                    open_json = ui.button("Open JSON", on_click=self.open_json)
                    open_json.props("flat dense no-caps")
                    open_json.tooltip("Open the profile file in a new window.")
                with ui.tab_panels(self._tabs, value=first, animated=False) as panels:
                    panels.props("vertical").classes("himena-settings-panels")
                    for name, title, _ in _PANELS:
                        with ui.tab_panel(name) as slot:
                            ui.label(title).classes("himena-settings-title")
                        self._slots[name] = slot
        self._build_panel(first)
        self.on("hide", self.delete)

    @property
    def tab_names(self) -> list[str]:
        return [name for name, _, _ in _PANELS]

    def panel(self, name: str) -> Any:
        """Return the panel of the given name (built if not yet)."""
        return self._build_panel(name)

    def select(self, name: str) -> Any:
        """Open the panel of the given name."""
        self._tabs.set_value(name)
        return self.panel(name)

    def open_json(self) -> None:
        """Open the profile JSON file in the main window and close the dialog."""
        main = self._main
        path = main.app_profile.profile_path()
        backend = main._backend_main_window
        self.close()
        backend._call_reporting_errors(lambda: main.read_file(path))

    def _on_tab_changed(self, e) -> None:
        if isinstance(e.value, str):
            self._build_panel(e.value)

    def _build_panel(self, name: str) -> Element:
        if (panel := self._panels.get(name)) is not None:
            return panel
        factory = next(f for n, _, f in _PANELS if n == name)
        with self._slots[name]:
            panel = factory(self._main)
        self._panels[name] = panel
        return panel


def show_settings_dialog(main: MainWindow) -> SettingsDialog:
    """Open the settings dialog in the web main window."""
    backend = main._backend_main_window
    with backend._client, backend._dialog_host:
        dialog = SettingsDialog(main)
    dialog.open()
    return dialog
