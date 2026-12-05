"""Modal dialogs of the web backend that wait for the user.

Each function must be awaited in the event loop thread, in the context of the client
(and the slot where the dialog element is created).
"""

from __future__ import annotations

from functools import partial
from typing import Any, Callable

from nicegui import ui
from nicegui.element import Element

# Enter in a text field (but not in a text area or during IME composition) accepts
_JS_ENTER = (
    "(e) => { if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229 "
    "&& e.target.tagName !== 'TEXTAREA') { e.preventDefault(); emit(); } }"
)


def dialog_title_row(title: str, on_close: Callable[[], Any]) -> Element:
    """Create the title row of a dialog, with a close button at the right."""
    with ui.element("div").classes("himena-dialog-titlebar") as row:
        ui.label(title).classes("himena-dialog-title")
        ui.button(icon="close", color=None, on_click=on_close).props(
            'flat dense round size="sm" title="Close"'
        ).classes("himena-dialog-close")
    return row


async def exec_widget_dialog(
    element: Element,
    title: str,
    message: str = "",
) -> bool:
    """Show the element in a dialog with OK and Cancel buttons.

    Return True if OK is clicked. After the dialog is closed, the element is moved back
    to where it was, so that its values can still be read.
    """
    origin = element.parent_slot
    index = origin.children.index(element) if origin is not None else -1
    with (
        ui.dialog() as dialog,
        ui.card().classes("himena-dialog-card himena-widget-dialog-card") as card,
    ):
        if title:
            ui.label(title).classes("text-bold")
        if message:
            ui.html(message).classes("himena-dialog-message")
        body = ui.element("div").classes("himena-widget-dialog-body")
        with ui.row().classes("w-full justify-end gap-1 no-wrap"):
            ui.button("OK", on_click=lambda: dialog.submit(True)).props(
                "flat no-caps"
            ).classes("himena-dialog-ok")
            ui.button("Cancel", on_click=lambda: dialog.submit(False)).props(
                "flat no-caps"
            )
    card.on("keydown", lambda: dialog.submit(True), js_handler=_JS_ENTER)
    element.move(body)
    dialog.open()
    try:
        return bool(await dialog)
    finally:
        if origin is not None and not origin.parent.is_deleted:
            element.move(origin.parent, target_index=index, target_slot=origin.name)
        dialog.delete()


async def exec_string_input_dialog(
    title: str,
    message: str,
    choices: list[tuple[str, Any]],
    default: str = "",
) -> tuple[str, Any | None]:
    """Ask the user for a string and one of the choices.

    Return the input string and the value of the clicked choice (None if canceled).
    Pressing Enter in the text field selects the first choice.
    """
    with (
        ui.dialog() as dialog,
        ui.card().classes("himena-dialog-card himena-string-input-card"),
    ):
        if title:
            ui.label(title).classes("text-bold")
        line = ui.input(value=default, placeholder=message).props(
            "dense outlined autofocus hide-bottom-space"
        )
        line.classes("w-full himena-mgui-field")
        with ui.column().classes("w-full gap-0"):
            for i, (text, _) in enumerate(choices):
                btn = ui.button(text, on_click=partial(dialog.submit, i))
                btn.props("flat no-caps dense align=left").classes(
                    "w-full himena-string-input-choice"
                )
    if choices:
        line.on("keydown", lambda: dialog.submit(0), js_handler=_JS_ENTER)
    # select the default text so that the user can type over it
    line.on("focus", js_handler="(e) => e.target.select()")
    dialog.open()
    try:
        index = await dialog
    finally:
        dialog.delete()
    text = line.value or ""
    if index is None:
        return text, None
    return text, choices[index][1]
