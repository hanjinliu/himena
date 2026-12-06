"""Convert app-model menus to JSON-serializable trees for the web frontend."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

from app_model.expressions import Expr
from app_model.types import KeyCode, MenuItem, SimpleKeyBinding, SubmenuItem, ToggleRule

from himena.consts import ActionGroup, MenuId

if TYPE_CHECKING:
    from app_model.types import KeyBinding
    from himena._app_model import HimenaApplication

_LOGGER = logging.getLogger(__name__)

# Supertype menus are put in submenus if the model menu would have more items than this.
_MAX_INLINE_MODEL_MENU_ITEMS = 16

# app-model KeyCode name -> KeyboardEvent.code (if different)
_KEY_NAME_TO_JS = {
    "UpArrow": "ArrowUp",
    "DownArrow": "ArrowDown",
    "LeftArrow": "ArrowLeft",
    "RightArrow": "ArrowRight",
    "PauseBreak": "Pause",
}
# KeyboardEvent.code -> app-model KeyCode name (if different)
_JS_TO_KEY_NAME = {
    **{js: name for name, js in _KEY_NAME_TO_JS.items()},
    "NumpadEnter": "Enter",
}
_MODIFIERS = {"ctrl", "shift", "alt", "meta"}


@dataclass
class _Entry:
    """A menu entry whose state depends on the application context."""

    command_id: str | None
    when: Expr | None
    enablement: Expr | None
    toggled: Expr | ToggleRule | None
    callback: Callable[[], Any] | None = None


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

    def refresh_shortcuts(self) -> None:
        """Update the shortcut texts (after the keybindings are changed)."""
        self._shortcuts = _shortcut_map(self._app)

    def command_id(self, key: int) -> str | None:
        """Return the command ID of the given key."""
        if 0 <= key < len(self._entries):
            return self._entries[key].command_id
        return None

    def callback(self, key: int) -> Callable[[], Any] | None:
        """Return the callback of the given key (for the items added by callbacks)."""
        if 0 <= key < len(self._entries):
            return self._entries[key].callback
        return None

    def build_menu(self, menu_id: str) -> list[dict[str, Any]]:
        """Build the items of a menu (for popup menus)."""
        self._entries.clear()
        return _tidy_separators(self._build_items(menu_id))

    def build_model_menu(
        self, model_type: str, ctx: Mapping[str, object]
    ) -> list[dict[str, Any]]:
        """Build the menu of the model type, as the model menu of the Qt sub-windows.

        The menu is made of the "Open in ..." submenu, the items of the model type and
        those of its supertypes (e.g. "array" for "array.image").
        """
        self._entries.clear()
        subtypes = model_type.split(".")
        out = self._build_items(f"/model_menu:{model_type}")

        open_in: list[dict[str, Any]] = []
        n_enabled = 0
        for i in range(1, len(subtypes) + 1):
            typ = ".".join(subtypes[:i])
            for group in self._app.menus.iter_menu_groups(f"/open-in/{typ}"):
                for item in group:
                    if not isinstance(item, MenuItem):
                        continue
                    cmd = item.command
                    key = self._add_entry(cmd.id, None, cmd.enablement, None)
                    open_in.append({"k": key, "t": "c", "title": cmd.title})
                    if cmd.enablement is None or _safe_eval(cmd.enablement, ctx):
                        n_enabled += 1
        if n_enabled > 0:
            key = self._add_entry(None, None, None, None)
            submenu = {"k": key, "t": "m", "title": "Open in ...", "children": open_in}
            out.insert(0, submenu)

        supertype_menus: list[tuple[str, list[dict[str, Any]]]] = []
        for num in range(1, len(subtypes)):
            typ = ".".join(subtypes[:num])
            if items := self._build_items(f"/model_menu:{typ}"):
                supertype_menus.append((typ, items))
        if supertype_menus:
            out.append(self._separator())
        for typ, items in supertype_menus:
            if _num_items(out) + _num_items(items) > _MAX_INLINE_MODEL_MENU_ITEMS:
                key = self._add_entry(None, None, None, None)
                out.append(
                    {"k": key, "t": "m", "title": f'"{typ}" menu', "children": items}
                )
            else:
                out.extend(items)
                out.append(self._separator())
        return _tidy_separators(out)

    def build_callbacks(
        self, items: Iterable[tuple[str, str | None, Callable[[], Any]]]
    ) -> list[dict[str, Any]]:
        """Build a menu of (title, tooltip, callback) items."""
        self._entries.clear()
        out = []
        for title, tooltip, callback in items:
            key = self._add_entry(None, None, None, None, callback=callback)
            out.append({"k": key, "t": "c", "title": title, "tooltip": tooltip})
        return out

    def build_placeholder(self, text: str) -> list[dict[str, Any]]:
        """Build a menu with a disabled item (e.g. "No action hints available")."""
        self._entries.clear()
        key = self._add_entry(None, None, _FALSE, None)
        return [{"k": key, "t": "c", "title": text}]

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

    def build_startup(self) -> dict[str, Any]:
        """Build the sections of the startup page (shown when no tab is opened).

        Same as the startup tab of the Qt backend, "start" are the commands in the
        startup menu, and "files" and "sessions" are the recent files and sessions in
        the "Open Recent" menu. The other commands in the "Open Recent" menu (such as
        "Open Recent ...") are in "recent_others".
        """
        self._entries.clear()
        start = [
            self._command_item(item) for item in self._iter_menu_items(MenuId.STARTUP)
        ]
        files: list[dict[str, Any]] = []
        sessions: list[dict[str, Any]] = []
        others: list[dict[str, Any]] = []
        for item in self._iter_menu_items(MenuId.FILE_RECENT):
            if item.group == ActionGroup.RECENT_FILE:
                files.append(self._recent_item(item))
            elif item.group == ActionGroup.RECENT_SESSION:
                sessions.append(self._recent_item(item))
            else:
                others.append(self._command_item(item))
        return {
            "start": start,
            "files": files,
            "sessions": sessions,
            "recent_others": others,
        }

    def _iter_menu_items(self, menu_id: str) -> Iterable[MenuItem]:
        for group in self._app.menus.iter_menu_groups(menu_id):
            for item in group:
                if isinstance(item, MenuItem):
                    yield item

    def _command_item(self, item: MenuItem) -> dict[str, Any]:
        cmd = item.command
        key = self._add_entry(cmd.id, item.when, cmd.enablement, None)
        return {
            "k": key,
            "title": cmd.title,
            "tooltip": cmd.tooltip or "",
            "shortcut": self._shortcuts.get(cmd.id),
        }

    def _recent_item(self, item: MenuItem) -> dict[str, Any]:
        cmd = item.command
        key = self._add_entry(cmd.id, item.when, cmd.enablement, None)
        try:
            file = getattr(self._app.commands[cmd.id].callback, "file", None)
        except KeyError:
            file = None
        name, folder, tooltip = _describe_recent_file(file, cmd.title)
        return {"k": key, "name": name, "dir": folder, "tooltip": tooltip}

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

    def _add_entry(self, command_id, when, enablement, toggled, callback=None) -> int:
        self._entries.append(_Entry(command_id, when, enablement, toggled, callback))
        return len(self._entries) - 1

    def _separator(self) -> dict[str, Any]:
        self._n_separators += 1
        return {"k": -self._n_separators, "t": "s"}


_FALSE = Expr.parse("False")


def _num_items(items: list[dict[str, Any]]) -> int:
    """Number of the items (not separators) at the top level."""
    return sum(1 for item in items if item.get("t") != "s")


def _tidy_separators(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove the leading, trailing and consecutive separators."""
    out: list[dict[str, Any]] = []
    for item in items:
        if item.get("t") == "s" and (not out or out[-1].get("t") == "s"):
            continue
        out.append(item)
    while out and out[-1].get("t") == "s":
        out.pop()
    return out


def _describe_recent_file(file: Any, title: str) -> tuple[str, str, str]:
    """Return (name, directory, tooltip) of a recent file shown in the startup page.

    `file` is the path (or the list of paths) the command opens, or None if unknown,
    in which case the command title is shown as is.
    """
    from himena._open_recent import _title_for_file

    if isinstance(file, Path):
        name = file.name or file.as_posix()
        return name, _title_for_file(file.parent), file.as_posix()
    if isinstance(file, list) and file and all(isinstance(f, Path) for f in file):
        name = file[0].name
        if len(file) > 1:
            name += f" (+{len(file) - 1} more)"
        tooltip = "\n".join(f.as_posix() for f in file)
        return name, _title_for_file(file[0].parent), tooltip
    return title, "", title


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
    """Convert a keybinding to the string that the frontend builds from key events.

    The format of each part is "Ctrl+Shift+Alt+Meta+<KeyboardEvent.code>", for example
    "Ctrl+KeyS". The parts of a chord are joined by a space, for example
    "Ctrl+KeyK Ctrl+KeyO". None is returned if any part has no key.
    """
    out: list[str] = []
    for part in kb.parts:
        if part.key is None or part.key == KeyCode.UNKNOWN:
            return None
        name = part.key.name
        mods = [
            mod
            for mod, on in [
                ("Ctrl", part.ctrl),
                ("Shift", part.shift),
                ("Alt", part.alt),
                ("Meta", part.meta),
            ]
            if on
        ]
        out.append("+".join([*mods, _KEY_NAME_TO_JS.get(name, name)]))
    return " ".join(out) or None


def js_to_simple_keybinding(
    code: str,
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    meta: bool = False,
) -> SimpleKeyBinding | None:
    """Convert a key of KeyboardEvent.code to an app-model keybinding (one part)."""
    try:
        key = KeyCode[_JS_TO_KEY_NAME.get(code, code)]
    except KeyError:
        return None
    return SimpleKeyBinding(ctrl=ctrl, shift=shift, alt=alt, meta=meta, key=key)


def js_key_text(keys: str) -> str:
    """The text of a key string of the frontend to show to the user.

    For example, "Ctrl+KeyK Ctrl+KeyO" -> "Ctrl+K Ctrl+O", the same text as the
    shortcuts in the menus. The parts not supported by app-model are left as they are.
    """
    out: list[str] = []
    for part in keys.split(" "):
        *mods, code = part.split("+")
        flags = {mod.lower(): True for mod in mods}
        if set(flags) <= _MODIFIERS and (
            simple := js_to_simple_keybinding(code, **flags)
        ):
            out.append(str(simple))
        else:
            out.append(part)
    return " ".join(out)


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
