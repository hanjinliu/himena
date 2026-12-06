from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Callable

from nicegui import ui

from himena.profile import WarningFilter
from himena.web.settings._shared import MessageLabel, footer, instruction

if TYPE_CHECKING:
    from himena.widgets import MainWindow

# Categories that are likely to be used (any other category can be typed in).
COMMON_CATEGORIES = [
    "Warning",
    "UserWarning",
    "DeprecationWarning",
    "PendingDeprecationWarning",
    "FutureWarning",
    "RuntimeWarning",
    "SyntaxWarning",
    "ImportWarning",
    "ResourceWarning",
    "EncodingWarning",
]


class WarningFilterPanel(ui.element):
    """Panel to edit the warning filters of the current profile."""

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        self._rows: list[WarningFilterRow] = []
        with self:
            instruction(
                "Warnings listed here are not shown as a notification popup<br>"
                "(they are still sent to the standard error)."
            )
            with ui.element("div").classes("himena-warning-filter-row text-bold"):
                ui.label("Category")
                ui.label("Message")
                ui.label("Module")
                ui.element("div").classes("himena-warning-filter-spacer")
            self._rows_box = ui.element("div").classes("himena-settings-scroll")
            with footer():
                add = ui.button("Add", on_click=self.add_filter)
                add.props("no-caps dense flat").tooltip("Add a new warning filter.")
                ui.space()
                self._msg = MessageLabel()
                self._apply_btn = ui.button("Apply", on_click=self.apply_changes)
                self._apply_btn.props("no-caps dense unelevated")
        for filt in main.app_profile.warning_filters:
            self._append_row(filt)
        self._apply_btn.disable()

    @property
    def rows(self) -> list[WarningFilterRow]:
        return list(self._rows)

    def filters(self) -> list[WarningFilter]:
        return [row.to_filter() for row in self._rows]

    def add_filter(self) -> WarningFilterRow:
        row = self._append_row(WarningFilter())
        self._on_changed()
        return row

    def remove_row(self, row: WarningFilterRow) -> None:
        self._rows.remove(row)
        row.delete()
        self._on_changed()

    def apply_changes(self) -> None:
        filters = self.filters()
        if invalid := _invalid_patterns(filters):
            self._msg.show(f"Invalid regular expression: {', '.join(invalid)}")
            return
        self._main.app_profile.with_warning_filters(filters).save()
        self._apply_btn.disable()
        self._msg.show("Changes applied.", 3.0)

    def _append_row(self, filt: WarningFilter) -> WarningFilterRow:
        with self._rows_box:
            row = WarningFilterRow(filt, self._on_changed, self.remove_row)
        self._rows.append(row)
        return row

    def _on_changed(self, *_: Any) -> None:
        self._msg.clear_message()
        self._apply_btn.enable()


class WarningFilterRow(ui.element):
    """A row of the inputs of a warning filter."""

    def __init__(
        self,
        filt: WarningFilter,
        on_change: Callable[..., Any],
        on_remove: Callable[[WarningFilterRow], Any],
    ) -> None:
        super().__init__("div")
        self.classes("himena-warning-filter-row")
        with self:
            self.category = _field(filt.category, "Any category", on_change)
            self.category.set_autocomplete(COMMON_CATEGORIES)
            self.category.tooltip(
                "Name of the warning category, such as 'DeprecationWarning'. "
                "Subclasses of the category also match."
            )
            self.message = _field(filt.message, "Any message", on_change)
            self.message.tooltip("Regular expression searched in the warning message.")
            self.module = _field(filt.module, "Any module", on_change)
            self.module.tooltip(
                "Regular expression searched in the path of the file that raised the "
                "warning, such as 'skimage'."
            )
            remove = ui.button(
                icon="close", on_click=lambda: on_remove(self), color=None
            )
            remove.props("flat dense round size=sm").tooltip("Remove this filter.")

    def to_filter(self) -> WarningFilter:
        return WarningFilter(
            category=(self.category.value or "").strip(),
            message=(self.message.value or "").strip(),
            module=(self.module.value or "").strip(),
        )


def _field(value: str, placeholder: str, on_change: Callable[..., Any]) -> ui.input:
    field = ui.input(value=value, placeholder=placeholder, on_change=on_change)
    field.props("dense outlined").classes(
        "himena-settings-monospace himena-compact-field"
    )
    return field


def _invalid_patterns(filters: list[WarningFilter]) -> list[str]:
    """Return the patterns that are not valid regular expressions."""
    invalid: list[str] = []
    for filt in filters:
        for pattern in [filt.message, filt.module]:
            if not pattern:
                continue
            try:
                re.compile(pattern)
            except re.error:
                invalid.append(pattern)
    return invalid
