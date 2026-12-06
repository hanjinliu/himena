"""The magicgui application object of the NiceGUI backend.

magicgui creates the backend widgets of the application given by
`magicgui.application.use_app()`. The web backend of himena makes the NiceGUI
application current while a web main window is open.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from magicgui.application import Application


class NiceGUIApplication(Application):
    """magicgui application of the NiceGUI backend."""

    def _use(self, backend_name: str | None = None) -> None:
        from himena.web.magicgui import _backend

        self._backend_module = _backend
        self._backend = _backend.ApplicationBackend()


_APP: NiceGUIApplication | None = None
_ACTIVE_COUNT = 0
_PREVIOUS: Application | None = None


def get_app() -> NiceGUIApplication:
    """Return the magicgui application of the NiceGUI backend."""
    global _APP
    if _APP is None:
        _APP = NiceGUIApplication()
    return _APP


@contextmanager
def use_nicegui_app() -> Iterator[NiceGUIApplication]:
    """Create the magicgui widgets with the NiceGUI backend in this context."""
    app = get_app()
    previous = Application._instance
    Application._instance = app
    try:
        yield app
    finally:
        Application._instance = previous


def activate() -> None:
    """Make the NiceGUI backend the default of magicgui (until `deactivate`)."""
    global _ACTIVE_COUNT, _PREVIOUS
    if _ACTIVE_COUNT == 0:
        _PREVIOUS = Application._instance
    _ACTIVE_COUNT += 1
    Application._instance = get_app()


def deactivate() -> None:
    """Undo `activate`; the previous default comes back after the last call."""
    global _ACTIVE_COUNT, _PREVIOUS
    if _ACTIVE_COUNT == 0:
        return
    _ACTIVE_COUNT -= 1
    if _ACTIVE_COUNT == 0:
        if Application._instance is _APP:
            Application._instance = _PREVIOUS
        _PREVIOUS = None
