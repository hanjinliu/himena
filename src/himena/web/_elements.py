"""NiceGUI elements that implement the parts of the himena main window."""

from __future__ import annotations

from typing import Any, Callable, Literal, get_args

from nicegui.element import Element
from nicegui.events import GenericEventArguments

# State of a chord reported by the menubar: waiting for the next key, the keys are not
# a keybinding, or the chord is cancelled.
ChordState = Literal["pending", "unmatched", "cancelled"]
_CHORD_STATES: frozenset[str] = frozenset(get_args(ChordState))


def _set_prop(element: Element, name: str, value: Any) -> None:
    """Update a prop only if it changed (to avoid unnecessary messages)."""
    if element._props.get(name) != value:
        element._props[name] = value
        element.update()


# JS library of the menu lists, shared by the menubar and the popup menus
_MENULIST_LIB = "components/himena_menulist.js"
# JS library of the drag of windows and models (see `himena.web._drag`)
_DRAG_LIB = "components/himena_drag.js"


class MenuBar(Element, component="components/menubar.js", dependencies=[_MENULIST_LIB]):
    """Menubar of app-model menus."""

    def __init__(self) -> None:
        super().__init__()
        self._props["menus"] = []
        self._props["state"] = {}
        self._props["keymap"] = []

    def set_menus(self, menus: list[dict]) -> None:
        _set_prop(self, "menus", menus)

    def set_state(self, state: dict[str, list[int]]) -> None:
        _set_prop(self, "state", state)

    def set_keymap(self, keys: list[str]) -> None:
        _set_prop(self, "keymap", keys)

    def on_command(self, callback: Callable[[int], Any]) -> None:
        self.on("command", lambda e: callback(int(e.args)))

    def on_shortcut(self, callback: Callable[[str], Any]) -> None:
        """Connect a callback of the keys of a keymap entry (e.g. "Ctrl+KeyO")."""
        self.on("shortcut", lambda e: callback(str(e.args)))

    def on_chord(self, callback: Callable[[str, ChordState], Any]) -> None:
        """Connect a callback of the keys and the state of a chord.

        The state is "pending" (waiting for the next key), "unmatched" (the keys are not
        a keybinding) or "cancelled". Events of any other state are ignored.
        """

        def _on_chord(e: GenericEventArguments) -> Any:
            args = e.args if isinstance(e.args, dict) else {}
            state = args.get("state")
            if state not in _CHORD_STATES:
                return None
            return callback(str(args.get("keys", "")), state)

        self.on("chord", _on_chord)


class ToolBar(Element, component="components/toolbar.js"):
    """Toolbar of app-model menu items."""

    def __init__(self) -> None:
        super().__init__()
        self._props["items"] = []
        self._props["state"] = {}

    def set_items(self, items: list[dict]) -> None:
        _set_prop(self, "items", items)

    def set_state(self, state: dict[str, list[int]]) -> None:
        _set_prop(self, "state", state)

    def on_command(self, callback: Callable[[int], Any]) -> None:
        self.on("command", lambda e: callback(int(e.args)))


class StartupPage(Element, component="components/startup.js"):
    """The page shown when no tab is opened (the ".welcome" tab of the Qt backend).

    The sections are built by `MenuTree.build_startup`, and the "command" event is
    emitted with the key of the clicked item.
    """

    def __init__(self, title: str = "", subtitle: str = "") -> None:
        super().__init__()
        self._props["title"] = title
        self._props["subtitle"] = subtitle
        self._props["sections"] = {}
        self._props["state"] = {}

    def set_sections(self, sections: dict[str, list[dict]]) -> None:
        _set_prop(self, "sections", sections)

    def set_state(self, state: dict[str, list[int]]) -> None:
        _set_prop(self, "state", state)

    def on_command(self, callback: Callable[[int], Any]) -> None:
        self.on("command", lambda e: callback(int(e.args)))


class TabBar(Element, component="components/tabbar.js", dependencies=[_DRAG_LIB]):
    """Tab bar of the main window."""

    def __init__(self) -> None:
        super().__init__()
        self._props["tabs"] = []
        self._props["current"] = -1

    def set_tabs(self, tabs: list[dict], current: int) -> None:
        _set_prop(self, "tabs", tabs)
        _set_prop(self, "current", current)


class CommandPalette(Element, component="components/commandpalette.js"):
    """Command palette: a search box with a list of commands (or choices).

    Each item is `[key, text, tooltip, enabled]`. The "execute" event is emitted with
    the key of the chosen item, and the "hidden" event when the palette is dismissed.
    """

    def __init__(self) -> None:
        super().__init__()
        self._props["items"] = []
        self._props["placeholder"] = ""
        self._props["title"] = ""
        self._props["message"] = ""
        self._props["token"] = 0

    def show(
        self,
        items: list[list[Any]],
        placeholder: str,
        title: str = "",
        message: str = "",
    ) -> None:
        """Open the palette with the items."""
        self._props["items"] = items
        self._props["placeholder"] = placeholder
        self._props["title"] = title
        self._props["message"] = message
        self._props["token"] += 1
        self.update()


class SizeObserver(Element, component="components/sizeobserver.js"):
    """A container that reports its size."""

    def __init__(self, callback: Callable[[int, int], Any]) -> None:
        super().__init__()
        self._size: tuple[int, int] | None = None
        self._callback = callback
        self.on("resized", self._on_resized)

    @property
    def size(self) -> tuple[int, int] | None:
        """The last reported (width, height)."""
        return self._size

    def _on_resized(self, e: GenericEventArguments) -> None:
        w, h = e.args
        self._size = (int(w), int(h))
        self._callback(*self._size)


class TabArea(Element, component="components/tabarea.js"):
    """The area of a tab that contains the sub-windows.

    It reports its size, and pans the sub-windows by dragging the empty space with the
    middle button.
    """

    def __init__(self, callback: Callable[[int, int], Any]) -> None:
        super().__init__()
        self._size: tuple[int, int] | None = None
        self._callback = callback
        self.on("resized", self._on_resized)

    @property
    def size(self) -> tuple[int, int] | None:
        """The last reported (width, height)."""
        return self._size

    def _on_resized(self, e: GenericEventArguments) -> None:
        w, h = e.args
        self._size = (int(w), int(h))
        self._callback(*self._size)


class SubWindowFrame(
    Element,
    component="components/subwindow.js",
    dependencies=[_MENULIST_LIB, _DRAG_LIB],
):
    """Frame of a sub-window (title bar, buttons and resize handles)."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self._props["title"] = title
        self._props["rect"] = [0, 0, 400, 300]
        self._props["state"] = "normal"
        self._props["active"] = False
        self._props["z"] = 0
        self._props["renamecount"] = 0
        self._props["titlebar"] = True
        self._props["preview"] = False
        self._props["modelmenu"] = False

    def set_title(self, title: str) -> None:
        _set_prop(self, "title", title)

    def set_rect(self, rect: tuple[int, int, int, int]) -> None:
        _set_prop(self, "rect", [int(v) for v in rect])

    def set_state(self, state: str) -> None:
        _set_prop(self, "state", state)

    def set_active(self, active: bool, z: int | None = None) -> None:
        _set_prop(self, "active", active)
        if z is not None:
            _set_prop(self, "z", z)

    def set_titlebar_visible(self, visible: bool) -> None:
        _set_prop(self, "titlebar", visible)

    def set_preview(self, preview: bool) -> None:
        _set_prop(self, "preview", preview)

    def set_model_menu_visible(self, visible: bool) -> None:
        """Show or hide the buttons of the model menu and the action hints."""
        _set_prop(self, "modelmenu", visible)

    def show_popup(
        self, kind: str, items: list[dict], state: dict[str, list[int]], popup_id: int
    ) -> None:
        """Open the popup menu of the button `kind` with the items."""
        self.run_method("showPopup", kind, items, state, popup_id)

    def start_rename(self) -> None:
        self._props["renamecount"] += 1
        self.update()
