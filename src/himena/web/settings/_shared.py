"""Small building blocks shared by the panels of the settings dialog."""

from __future__ import annotations

import asyncio

from nicegui import ui
from nicegui.element import Element


def instruction(text: str) -> ui.html:
    """A short instruction at the top of a panel (HTML)."""
    return ui.html(text, sanitize=False).classes("himena-settings-instruction")


def footer() -> Element:
    """A row at the bottom of a panel (put the buttons in it)."""
    return ui.element("div").classes("himena-settings-footer")


class MessageLabel(ui.label):
    """A label that shows a message, optionally for a limited time."""

    def __init__(self) -> None:
        super().__init__("")
        self.classes("himena-settings-message")
        self._token = 0

    def show(self, text: str, sec: float = 0.0) -> None:
        """Show the message (for `sec` seconds if positive)."""
        self._token += 1
        self.set_text(text)
        if sec <= 0:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # not in the event loop (e.g. tests)
            return
        token = self._token
        loop.call_later(sec, self._clear_if, token)

    def clear_message(self) -> None:
        self._token += 1
        self.set_text("")

    def _clear_if(self, token: int) -> None:
        if token == self._token and not self.is_deleted:
            self.set_text("")
