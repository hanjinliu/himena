from __future__ import annotations

from typing import TYPE_CHECKING

from nicegui import ui

from himena.web.settings._shared import MessageLabel, footer, instruction

if TYPE_CHECKING:
    from himena.widgets import MainWindow


class StartupCommandsPanel(ui.element):
    """Panel to edit the commands executed at startup."""

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        commands = main.app_profile.startup_commands
        with self:
            instruction("List command IDs to be executed at startup (one per line).")
            # NOTE: not `self._text`, which is the text content of NiceGUI elements
            self._editor = ui.textarea(value="\n".join(cmd for cmd, _ in commands))
            self._editor.props("dense outlined rows=10").classes(
                "w-full himena-settings-monospace"
            )
            with footer():
                self._msg = MessageLabel()
                ui.button("Apply", on_click=self.apply_changes).props(
                    "no-caps dense unelevated"
                )
        self._editor.on_value_change(self._msg.clear_message)

    @property
    def text(self) -> str:
        """The text of the command IDs (one per line)."""
        return self._editor.value or ""

    def set_text(self, text: str) -> None:
        self._editor.set_value(text)

    def apply_changes(self) -> None:
        app = self._main.model_app
        lines = self.text.splitlines()
        commands = [line.strip() for line in lines if line.strip()]
        unknown = [cmd for cmd in commands if cmd not in app.commands]
        # the parameters of the commands are kept
        self._main.app_profile.with_startup_commands(commands).save()
        if unknown:
            self._msg.show(f"Saved, but unknown commands: {', '.join(unknown)}")
        else:
            self._msg.show("Changes applied.", 3.0)
