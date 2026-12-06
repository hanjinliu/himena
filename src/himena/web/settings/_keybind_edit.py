from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app_model.types import KeyBinding
from nicegui import ui
from nicegui.events import GenericEventArguments

from himena.plugins.install import (
    find_conflicting_commands,
    restore_default_keybindings,
    update_keybinding,
)
from himena.web._menus import js_to_simple_keybinding
from himena.web.settings._shared import MessageLabel, footer

if TYPE_CHECKING:
    from himena._app_model import HimenaApplication
    from himena.widgets import MainWindow

_COLUMNS = [
    {"name": "title", "label": "Command", "field": "title", "sortable": True},
    {"name": "keybinding", "label": "Keybinding", "field": "keybinding"},
    {"name": "when", "label": "When", "field": "when"},
    {"name": "source", "label": "Source", "field": "source", "sortable": True},
    {"name": "id", "label": "ID", "field": "id"},
]

# Keys pressed in the recorder are sent to the server instead of typed. Tab and Escape
# keep their usual behavior (moving the focus and closing the dialog). Auto-repeated
# keys are ignored. `time` (in milliseconds) is used to record chords.
_JS_RECORD_KEY = (
    "(e) => { if (e.isComposing || e.keyCode === 229) return; "
    "if (['Tab', 'Escape'].includes(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey) "
    "return; e.preventDefault(); e.stopPropagation(); if (e.repeat) return; "
    "emit({code: e.code, ctrl: e.ctrlKey, shift: e.shiftKey, alt: e.altKey, "
    "meta: e.metaKey, time: e.timeStamp}); }"
)
_MODIFIER_CODES = {
    f"{key}{side}"
    for key in ("Control", "Shift", "Alt", "Meta", "OS")
    for side in ("", "Left", "Right")
}
# A key pressed within this interval (in milliseconds) after the previous key is
# recorded as the second part of a chord, as `QKeySequenceEdit` of the Qt backend.
CHORD_INTERVAL_MS = 1000.0


class KeybindEdit(ui.element):
    """Panel to edit the keybindings of the commands.

    Select a command in the table, press the keys in the recorder, then click "Set".
    """

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        self._app = main.model_app
        self._pending: str | None = None
        # time of the last key pressed in the recorder (None if a chord cannot follow)
        self._last_key_time: float | None = None
        with self:
            self._search = ui.input(placeholder="Type to search keybindings ...")
            self._search.props("dense outlined clearable").classes(
                "w-full himena-compact-field"
            )
            self._search.tooltip(
                "Search keybindings by command title, keybinding, or command ID."
            )
            self._table = ui.table(
                rows=keybinding_rows(self._app),
                columns=_COLUMNS,
                column_defaults={"align": "left"},
                row_key="id",
                selection="single",
                pagination=0,
                pagination_controls=False,
                on_select=self._on_selection_changed,
            )
            self._table.props(
                "dense flat bordered virtual-scroll hide-selected-banner"
            ).classes("himena-settings-keybind-table")
            with ui.element("div").classes("himena-settings-footer"):
                self._command_label = ui.label("").classes("himena-settings-command")
                self._recorder = ui.input(placeholder="Press keys ...")
                self._recorder.props("dense outlined readonly").classes(
                    "himena-keybind-recorder himena-compact-field"
                )
                self._recorder.tooltip(
                    "Click here and press the new keybinding. For a chord such as "
                    '"Ctrl+K Ctrl+O", press the second keys within a second. '
                    "Backspace to clear."
                )
                self._set_btn = ui.button("Set", on_click=self.apply_pending)
                self._set_btn.props("no-caps dense unelevated")
                self._remove_btn = ui.button("Remove", on_click=self.remove_keybinding)
                self._remove_btn.props("no-caps dense flat")
            with footer():
                self._msg = MessageLabel()
                restore = ui.button("Restore", on_click=self.restore_default)
                restore.props("no-caps dense flat")
                restore.tooltip("Restore the default keybindings.")
        self._table.bind_filter_from(self._search, "value")
        self._table.on("rowClick", self._on_row_click)
        self._recorder.on("keydown", self._on_key, js_handler=_JS_RECORD_KEY)
        self._update_editor()

    # ------------------------------------------------------------------ public

    def selected_command_id(self) -> str | None:
        if selected := self._table.selected:
            return selected[0]["id"]
        return None

    def select_command(self, command_id: str | None) -> None:
        """Select the row of the command (None to deselect)."""
        rows = [row for row in self._table.rows if row["id"] == command_id]
        self._table.selected = rows[:1]
        self._table.update()
        self._update_editor()

    def record(self, keybinding: str) -> None:
        """Record the keybinding as if it was pressed (applied by `apply_pending`)."""
        self._pending = keybinding
        self._recorder.set_value(keybinding)
        self._check_conflicts()

    def apply_pending(self) -> None:
        """Set the recorded keybinding to the selected command."""
        if self._pending is None:
            self._msg.show("Press the keys in the field first.", 3.0)
            return
        self._set_keybinding(self._pending)

    def remove_keybinding(self) -> None:
        """Remove the keybinding of the selected command."""
        self._set_keybinding("")

    def restore_default(self) -> None:
        restore_default_keybindings(self._app, self._main.app_profile)
        self._refresh()
        self._msg.show("Keybindings restored.", 3.0)

    # ------------------------------------------------------------------ private

    def _set_keybinding(self, keybinding: str) -> None:
        if (command_id := self.selected_command_id()) is None:
            return
        if update_keybinding(self._app, command_id, keybinding):
            # NOTE: only the original command ID is stored in the profile. The
            # keybindings of its aliases are restored from it on startup.
            self._main.app_profile.with_keybinding_override(
                keybinding, command_id
            ).save()
            self._refresh()
            self._msg.show("Keybinding updated.", 3.0)

    def _refresh(self) -> None:
        """Update the table and the shortcuts of the main window."""
        command_id = self.selected_command_id()
        self._table.rows = keybinding_rows(self._app)
        self._table.update()
        self.select_command(command_id)
        backend = self._main._backend_main_window
        if hasattr(backend, "_rebuild_menus"):
            backend._rebuild_menus()

    def _on_selection_changed(self, *_: Any) -> None:
        self._update_editor()

    def _on_row_click(self, e: GenericEventArguments) -> None:
        # args: [event, row, index]
        if isinstance(e.args, list) and len(e.args) > 1 and isinstance(e.args[1], dict):
            self.select_command(e.args[1].get("id"))

    def _update_editor(self) -> None:
        self._pending = None
        self._last_key_time = None
        self._msg.clear_message()
        if (command_id := self.selected_command_id()) is None:
            self._command_label.set_text("Select a command to edit its keybinding.")
            self._recorder.set_value("")
            for el in (self._recorder, self._set_btn, self._remove_btn):
                el.disable()
            return
        row = next(r for r in self._table.rows if r["id"] == command_id)
        self._command_label.set_text(row["title"])
        self._recorder.set_value(row["keybinding"])
        for el in (self._recorder, self._set_btn, self._remove_btn):
            el.enable()

    def _on_key(self, e: GenericEventArguments) -> None:
        args = e.args if isinstance(e.args, dict) else {}
        code = str(args.get("code") or "")
        mods = {k: bool(args.get(k)) for k in ("ctrl", "shift", "alt", "meta")}
        time = args.get("time")
        time = float(time) if isinstance(time, (int, float)) else None
        # the keys continue a chord if pressed soon after the first part
        chord_head = self._pending if self._continues_chord(time) else None
        if not code or code in _MODIFIER_CODES:
            # only modifiers are pressed so far
            names = [n.capitalize() for n, on in mods.items() if on]
            text = "+".join(names) + ("+" if names else "")
            if chord_head is not None:
                text = f"{chord_head} {text}"
                self._last_key_time = time  # keep waiting for the second part
            self._recorder.set_value(text)
            return
        if code in ("Backspace", "Delete") and not any(mods.values()):
            self._pending = ""
            self._last_key_time = None
            self._recorder.set_value("")
            self._msg.show("Click 'Set' to remove the keybinding.")
            return
        if (text := js_key_to_keybinding(code, **mods)) is None:
            self._msg.show(f"Key {code!r} is not supported.", 3.0)
            return
        if chord_head is not None:
            # chords of app-model have at most two parts
            self.record(f"{chord_head} {text}")
            self._last_key_time = None
        else:
            self.record(text)
            self._last_key_time = time

    def _continues_chord(self, time: float | None) -> bool:
        """True if a key pressed at `time` is the second part of a chord."""
        if not self._pending or " " in self._pending:
            return False
        if time is None or self._last_key_time is None:
            return False
        return 0 <= time - self._last_key_time <= CHORD_INTERVAL_MS

    def _check_conflicts(self) -> None:
        command_id = self.selected_command_id()
        if not self._pending or command_id is None:
            self._msg.clear_message()
            return
        conflicts = find_conflicting_commands(self._app, self._pending, command_id)
        if conflicts:
            self._msg.show(f"Conflicts with: {', '.join(conflicts)}")
        else:
            self._msg.show("Click 'Set' to apply.")


def js_key_to_keybinding(
    code: str,
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    meta: bool = False,
) -> str | None:
    """Convert a key of KeyboardEvent.code to the text of an app-model keybinding."""
    part = js_to_simple_keybinding(code, ctrl=ctrl, shift=shift, alt=alt, meta=meta)
    if part is None:
        return None
    return KeyBinding(parts=[part]).to_text()


def keybinding_rows(app: HimenaApplication) -> list[dict[str, str]]:
    """Rows of the keybinding table, sorted by the command titles."""
    # Alias commands are duplicates of their original command, thus should not be
    # listed here. Their keybindings are updated along with the original one.
    to_skip = app._dynamic_command_ids | app._command_aliases.keys()
    commands = sorted(
        (cmd[1] for cmd in app.commands if cmd[1].id not in to_skip),
        key=lambda cmd: cmd.title,
    )
    rows = []
    for cmd in commands:
        source = cmd.id.split(":", maxsplit=1)[0] if ":" in cmd.id else ""
        if kbd := app.keybindings.get_keybinding(cmd.id):
            key_seq = kbd.keybinding.to_text()
            when = str(kbd.when) if kbd.when is not None else ""
        else:
            key_seq = when = ""
        rows.append(
            {
                "id": cmd.id,
                "title": cmd.title,
                "keybinding": key_seq,
                "when": when,
                "source": source,
            }
        )
    return rows
