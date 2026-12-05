"""Convert app-model menus to JSON-serializable trees for the web frontend."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any, Iterable, Mapping

from app_model.expressions import Expr
from app_model.types import MenuItem, SubmenuItem, ToggleRule

if TYPE_CHECKING:
    from app_model.types import KeyBinding
    from himena._app_model import HimenaApplication

_LOGGER = logging.getLogger(__name__)

_KEY_NAME_TO_JS = {
    "UpArrow": "ArrowUp",
    "DownArrow": "ArrowDown",
    "LeftArrow": "ArrowLeft",
    "RightArrow": "ArrowRight",
    "PauseBreak": "Pause",
}


@dataclass
class _Entry:
    """A menu entry whose state depends on the application context."""

    command_id: str | None
    when: Expr | None
    enablement: Expr | None
    toggled: Expr | ToggleRule | None


class MenuTree:
    """JSON-serializable menu tree with the context-dependent states.

    Each command or submenu item in the tree has a unique integer key "k". The state of
    the items (disabled, hidden or checked) is sent as lists of keys, so that the large
    tree itself does not have to be sent again when the context changes.
    """

    def __init__(self, app: HimenaApplication):
        self._app = app
        self._entries: list[_Entry] = []
        self._n_separators = 0
        self._shortcuts = _shortcut_map(app)

    def command_id(self, key: int) -> str | None:
        """Return the command ID of the given key."""
        if 0 <= key < len(self._entries):
            return self._entries[key].command_id
        return None

    def build_menubar(self, roots: Mapping[str, str]) -> list[dict[str, Any]]:
        """Build the tree for the menubar from the root menu IDs and their titles."""
        self._entries.clear()
        out = []
        for menu_id, title in roots.items():
            key = self._add_entry(None, None, None, None)
            out.append(
                {"k": key, "title": title, "children": self._build_items(menu_id)}
            )
        return out

    def build_flat(self, menu_id: str) -> list[dict[str, Any]]:
        """Build a flat list of items (for toolbars)."""
        self._entries.clear()
        out = []
        groups = list(self._app.menus.iter_menu_groups(menu_id))
        for i_group, group in enumerate(groups):
            for item in group:
                if not isinstance(item, MenuItem):
                    continue
                cmd = item.command
                key = self._add_entry(cmd.id, item.when, cmd.enablement, cmd.toggled)
                out.append(
                    {
                        "k": key,
                        "t": "c",
                        "title": cmd.title,
                        "tooltip": cmd.tooltip or cmd.title,
                        "icon": _icon_data_uri(cmd.icon),
                    }
                )
            if i_group < len(groups) - 1:
                out.append(self._separator())
        return out

    def evaluate(self, ctx: Mapping[str, object]) -> dict[str, list[int]]:
        """Evaluate the states of all the entries in the context."""
        disabled: list[int] = []
        hidden: list[int] = []
        checked: list[int] = []
        for key, entry in enumerate(self._entries):
            if entry.when is not None and not _safe_eval(entry.when, ctx):
                hidden.append(key)
                continue
            if entry.enablement is not None and not _safe_eval(entry.enablement, ctx):
                disabled.append(key)
            if entry.toggled is not None and self._is_checked(entry.toggled, ctx):
                checked.append(key)
        return {"disabled": disabled, "hidden": hidden, "checked": checked}

    def _is_checked(self, toggled: Expr | ToggleRule, ctx) -> bool:
        if isinstance(toggled, Expr):
            return _safe_eval(toggled, ctx)
        if toggled.condition is not None:
            return _safe_eval(toggled.condition, ctx)
        if toggled.get_current is not None:
            try:
                get_current = self._app.injection_store.inject(
                    toggled.get_current, on_unresolved_required_args="ignore"
                )
                return bool(get_current())
            except Exception:
                _LOGGER.debug("Failed to get the toggle state", exc_info=True)
        return False

    def _build_items(self, menu_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        groups = list(self._app.menus.iter_menu_groups(menu_id))
        for i_group, group in enumerate(groups):
            for item in group:
                if isinstance(item, SubmenuItem):
                    key = self._add_entry(None, item.when, item.enablement, None)
                    out.append(
                        {
                            "k": key,
                            "t": "m",
                            "title": item.title,
                            "children": self._build_items(item.submenu),
                        }
                    )
                elif isinstance(item, MenuItem):
                    cmd = item.command
                    key = self._add_entry(
                        cmd.id, item.when, cmd.enablement, cmd.toggled
                    )
                    out.append(
                        {
                            "k": key,
                            "t": "c",
                            "title": cmd.title,
                            "shortcut": self._shortcuts.get(cmd.id),
                        }
                    )
            if i_group < len(groups) - 1:
                out.append(self._separator())
        return out

    def _add_entry(self, command_id, when, enablement, toggled) -> int:
        self._entries.append(_Entry(command_id, when, enablement, toggled))
        return len(self._entries) - 1

    def _separator(self) -> dict[str, Any]:
        self._n_separators += 1
        return {"k": -self._n_separators, "t": "s"}


def _safe_eval(expr: Expr, ctx: Mapping[str, object]) -> bool:
    try:
        return bool(expr.eval(ctx))
    except Exception:
        _LOGGER.debug("Failed to evaluate %r", expr, exc_info=True)
        return False


def _shortcut_map(app: HimenaApplication) -> dict[str, str]:
    """Map command IDs to the text of their first keybinding."""
    out: dict[str, str] = {}
    for kb in app.keybindings:
        if kb.command_id not in out:
            out[kb.command_id] = str(kb.keybinding)
    return out


def keybinding_to_js(kb: KeyBinding) -> str | None:
    """Convert a keybinding to the string that the frontend builds from a key event.

    The format is "Ctrl+Shift+Alt+Meta+<KeyboardEvent.code>", for example "Ctrl+KeyS".
    Multi-part keybindings (chords) are not supported.
    """
    if len(kb.parts) != 1:
        return None
    part = kb.parts[0]
    if part.key is None:
        return None
    name = part.key.name
    out = []
    if part.ctrl:
        out.append("Ctrl")
    if part.shift:
        out.append("Shift")
    if part.alt:
        out.append("Alt")
    if part.meta:
        out.append("Meta")
    out.append(_KEY_NAME_TO_JS.get(name, name))
    return "+".join(out)


def keymap_for_app(app: HimenaApplication) -> dict[str, list[tuple[str, Expr | None]]]:
    """Map the frontend key strings to (command ID, when) pairs."""
    out: dict[str, list[tuple[str, Expr | None]]] = {}
    for kb in app.keybindings:
        if (key := keybinding_to_js(kb.keybinding)) is None:
            continue
        out.setdefault(key, []).append((kb.command_id, kb.when))
    return out


def _icon_data_uri(icon) -> str | None:
    """Convert an app-model icon to a data URI of SVG (None if not available)."""
    if icon is None:
        return None
    key = icon.light or icon.dark
    if not key:
        return None
    return iconify_data_uri(key)


_ICON_CACHE: dict[str, str | None] = {}


def iconify_data_uri(key: str) -> str | None:
    """Get the data URI of an iconify icon.

    The SVG is fetched (and cached locally) by `pyconify`, which is also used by the Qt
    backend through `superqt`.
    """
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    try:
        from pyconify import svg

        data = svg(key)
    except Exception:
        _LOGGER.debug("Failed to fetch icon %r", key, exc_info=True)
        out = None
    else:
        out = "data:image/svg+xml;base64," + base64.b64encode(data).decode()
    _ICON_CACHE[key] = out
    return out


def iter_entry_keys(tree: Iterable[dict[str, Any]]) -> Iterable[int]:
    """Iterate over all the keys in a tree (for testing)."""
    for item in tree:
        if item.get("k", -1) >= 0:
            yield item["k"]
        if children := item.get("children"):
            yield from iter_entry_keys(children)
