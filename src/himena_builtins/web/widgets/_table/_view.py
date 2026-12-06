"""The table view element shared by the table widgets of the web backend."""

from __future__ import annotations

import base64
from pathlib import Path
from functools import lru_cache
from typing import Any, Callable, Iterable, Sequence

from nicegui import ui
from nicegui.element import Element
from nicegui.events import GenericEventArguments

from himena_builtins._consts import ICON_PATH

Range = tuple[slice, slice]
CellGetter = Callable[[int, int, int, int], list[list[str]]]

# approximate width (px) of a character, used to fit the columns to their contents
_CHAR_WIDTH = 7.2
_AUTOFIT_MAX_ROWS = 1000


class TableView(Element, component="tableview.js"):
    """A virtual-scrolling table whose cell texts are given by a callback.

    The texts of the cells are requested by the browser only for the visible area, so
    that very large tables can be shown. `cell_getter(r0, r1, c0, c1)` must return the
    texts of the rows `r0:r1` and the columns `c0:c1` of the data.

    The browser reports user actions with these callbacks:

    - `on_edit(row, column, text)`: a cell was edited.
    - `on_command(key)`: a key command (such as "copy", "undo", "delete") or an item of
      the context menu (given by `set_menu`) was triggered.
    - `on_paste(text)`: text was pasted from the clipboard.
    """

    def __init__(
        self,
        cell_getter: CellGetter,
        *,
        row_height: int = 22,
        col_width: int = 75,
        monospace: bool = False,
    ) -> None:
        super().__init__()
        self._cell_getter = cell_getter
        self._props.update(
            shape=[0, 0],
            dataShape=[0, 0],
            rowHeight=row_height,
            colWidth=col_width,
            colWidths={},
            colLabels=None,
            rowLabels=None,
            colTooltips=None,
            colHeader=True,
            labelFormat="zero",
            align="left",
            monospace=monospace,
            editable=False,
            version=0,
            selection={"ranges": [], "current": [0, 0], "n": 0},
            menu=[],
            sort=None,
        )
        self.style("width: 100%; height: 100%; min-height: 0")
        self._ranges: list[Range] = []
        self._current: tuple[int, int] = (0, 0)
        self._edit_callback: Callable[[int, int, str], Any] | None = None
        self._command_callback: Callable[[str], Any] | None = None
        self._paste_callback: Callable[[str], Any] | None = None
        self._selection_callbacks: list[Callable[[], Any]] = []
        self.on("fetch", self._on_fetch)
        self.on("selection", self._on_selection)
        self.on("edit", self._on_edit)
        self.on("command", self._on_command)
        self.on("paste", self._on_paste)
        self.on("resize", self._on_resize)
        self.on("autofit", lambda e: self.autofit_columns([int(e.args)]))

    # ------------------------------------------------------------------ callbacks

    def on_edit(self, callback: Callable[[int, int, str], Any]) -> None:
        self._edit_callback = callback

    def on_command(self, callback: Callable[[str], Any]) -> None:
        self._command_callback = callback

    def on_paste(self, callback: Callable[[str], Any]) -> None:
        self._paste_callback = callback

    def on_selection_change(self, callback: Callable[[], Any]) -> None:
        self._selection_callbacks.append(callback)

    def _emit_selection_changed(self) -> None:
        for callback in self._selection_callbacks:
            callback()

    # ------------------------------------------------------------------ data

    def set_shape(
        self,
        grid_shape: tuple[int, int],
        data_shape: tuple[int, int] | None = None,
    ) -> None:
        """Set the shape of the grid and the data (cells outside are empty)."""
        if data_shape is None:
            data_shape = grid_shape
        self._props["shape"] = [int(grid_shape[0]), int(grid_shape[1])]
        self._props["dataShape"] = [int(data_shape[0]), int(data_shape[1])]
        self.update()

    @property
    def grid_shape(self) -> tuple[int, int]:
        nr, nc = self._props["shape"]
        return nr, nc

    @property
    def data_shape(self) -> tuple[int, int]:
        nr, nc = self._props["dataShape"]
        return nr, nc

    def refresh(self) -> None:
        """Let the browser fetch the cell texts again."""
        self._props["version"] += 1
        self.update()

    def set_editable(self, editable: bool) -> None:
        self._props["editable"] = bool(editable)
        self.update()

    @property
    def editable(self) -> bool:
        return self._props["editable"]

    def set_header(
        self,
        col_labels: Sequence[str] | None = None,
        *,
        row_labels: Sequence[str] | None = None,
        col_tooltips: Sequence[str] | None = None,
        label_format: str = "zero",
    ) -> None:
        """Set the header labels (numbers if None)."""
        self._props["colLabels"] = _as_str_list(col_labels)
        self._props["rowLabels"] = _as_str_list(row_labels)
        self._props["colTooltips"] = _as_str_list(col_tooltips)
        self._props["labelFormat"] = label_format
        self.update()

    def set_column_header_visible(self, visible: bool) -> None:
        """Show or hide the column header."""
        self._props["colHeader"] = bool(visible)
        self.update()

    def set_align(self, align: str | Sequence[str]) -> None:
        """Set "left", "right", or "l"/"r" for each column."""
        self._props["align"] = align if isinstance(align, str) else list(align)
        self.update()

    def set_sort_indicator(self, column: int | None, ascending: bool = True) -> None:
        self._props["sort"] = None if column is None else [int(column), ascending]
        self.update()

    def set_menu(self, items: list[dict[str, Any]]) -> None:
        """Set the context menu: [{"k": key, "title": title, "enabled": bool}, ...].

        A separator is {"t": "s"}.
        """
        self._props["menu"] = items
        self.update()

    def set_cell_size(self, row_height: int, col_width: int) -> None:
        self._props["rowHeight"] = int(row_height)
        self._props["colWidth"] = int(col_width)
        self.update()

    def set_column_widths(self, widths: dict[int, int]) -> None:
        self._props["colWidths"] = {str(c): int(w) for c, w in widths.items()}
        self.update()

    def column_widths(self) -> dict[int, int]:
        return {int(c): w for c, w in self._props["colWidths"].items()}

    def autofit_columns(self, columns: Iterable[int] | None = None) -> None:
        """Resize the columns to fit their contents (the first rows are checked)."""
        nr, nc = self.data_shape
        if columns is None:
            columns = range(nc)
        widths = self.column_widths()
        labels = self._props["colLabels"]
        nrows = min(nr, _AUTOFIT_MAX_ROWS)
        for c in columns:
            if not 0 <= c < nc:
                continue
            texts = [row[0] for row in self._cell_getter(0, nrows, c, c + 1)]
            if labels is not None and c < len(labels):
                texts.append(labels[c] + "  ")  # room for the sort indicator
            nchars = max((len(t) for t in texts), default=0)
            widths[c] = int(min(max(nchars * _CHAR_WIDTH + 14, 32), 480))
        self.set_column_widths(widths)

    # ------------------------------------------------------------------ selection

    @property
    def ranges(self) -> list[Range]:
        """The selected ranges."""
        return list(self._ranges)

    @property
    def current_index(self) -> tuple[int, int]:
        """The current (row, column)."""
        return self._current

    @property
    def current_range(self) -> Range | None:
        return self._ranges[-1] if self._ranges else None

    def get_single_range(self) -> Range:
        """Return the only selected range (the current cell if nothing selected)."""
        if len(self._ranges) == 0:
            r, c = self._current
            return slice(r, r + 1), slice(c, c + 1)
        elif len(self._ranges) == 1:
            return self._ranges[0]
        raise ValueError("Multiple ranges are selected.")

    def selections_as_tuples(self) -> list[tuple[tuple[int, int], tuple[int, int]]]:
        return [((r.start, r.stop), (c.start, c.stop)) for r, c in self._ranges]

    def selected_rows(self) -> set[int]:
        out: set[int] = set()
        for r, _ in self._ranges:
            out.update(range(r.start, r.stop))
        return out

    def selected_columns(self) -> set[int]:
        out: set[int] = set()
        for _, c in self._ranges:
            out.update(range(c.start, c.stop))
        return out

    def set_selections(
        self,
        ranges: Iterable[Range],
        current: tuple[int, int] | None = None,
    ) -> None:
        """Set the selections (and the current cell) and show them in the browser."""
        self._ranges = [
            (slice(r.start, r.stop), slice(c.start, c.stop)) for r, c in ranges
        ]
        if current is not None:
            self._current = (int(current[0]), int(current[1]))
        elif self._ranges:
            self._current = (self._ranges[-1][0].start, self._ranges[-1][1].start)
        sel = self._props["selection"]
        self._props["selection"] = {
            "ranges": [[r.start, r.stop, c.start, c.stop] for r, c in self._ranges],
            "current": list(self._current),
            "n": sel["n"] + 1,
        }
        self.update()
        self._emit_selection_changed()

    def select_all(self) -> None:
        nr, nc = self.grid_shape
        if nr * nc > 0:
            self.set_selections([(slice(0, nr), slice(0, nc))])

    # ------------------------------------------------------------------ events

    def _on_fetch(self, e: GenericEventArguments) -> None:
        args = e.args
        version = args["v"]
        if version != self._props["version"]:
            return
        nr, nc = self.data_shape
        r0, r1 = max(int(args["r0"]), 0), min(int(args["r1"]), nr)
        c0, c1 = max(int(args["c0"]), 0), min(int(args["c1"]), nc)
        if r0 >= r1 or c0 >= c1:
            return
        cells = self._cell_getter(r0, r1, c0, c1)
        self.run_method("setBlock", {"v": version, "r0": r0, "c0": c0, "cells": cells})

    def _on_selection(self, e: GenericEventArguments) -> None:
        args = e.args
        self._ranges = [
            (slice(int(r0), int(r1)), slice(int(c0), int(c1)))
            for r0, r1, c0, c1 in args.get("ranges", [])
        ]
        r, c = args.get("current", [0, 0])
        self._current = (int(r), int(c))
        # keep the selection if the browser renders the element again
        self._props["selection"] = {
            "ranges": [[r.start, r.stop, c.start, c.stop] for r, c in self._ranges],
            "current": list(self._current),
            "n": self._props["selection"]["n"],
        }
        self._emit_selection_changed()

    def _on_edit(self, e: GenericEventArguments) -> None:
        r, c, text = e.args
        if self._edit_callback is not None and self.editable:
            self._edit_callback(int(r), int(c), str(text))

    def _on_command(self, e: GenericEventArguments) -> None:
        if self._command_callback is not None:
            self._command_callback(str(e.args))

    def _on_paste(self, e: GenericEventArguments) -> None:
        if self._paste_callback is not None:
            self._paste_callback(str(e.args))

    def _on_resize(self, e: GenericEventArguments) -> None:
        c, w = e.args
        # the browser already shows the new width
        self._props["colWidths"][str(int(c))] = int(w)


def menu_item(key: str, title: str, enabled: bool = True) -> dict[str, Any]:
    return {"k": key, "title": title, "enabled": enabled}


MENU_SEPARATOR = {"t": "s"}


@lru_cache(maxsize=64)
def _icon_data_uri(icon: str | Path) -> str:
    path = icon if isinstance(icon, Path) else ICON_PATH / f"{icon}.svg"
    svg = path.read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(svg).decode()


def icon_button(
    icon: str | Path, tooltip: str, callback: Callable[[], Any]
) -> ui.button:
    """A flat button with an icon (drawn in the text color, as the Qt tool buttons).

    `icon` is the name of a builtin icon, or the path to a monochrome SVG file.
    """
    uri = _icon_data_uri(icon)
    with ui.button(on_click=callback, color=None).props("flat dense size=sm") as btn:
        icon_el = ui.element("span").classes("himena-toolbar-icon")
        # set the style dict directly: the ";" in the data URI breaks `.style()`
        icon_el._style["mask-image"] = f'url("{uri}")'
        icon_el._style["-webkit-mask-image"] = f'url("{uri}")'
    btn.classes("himena-table-tool").tooltip(tooltip)
    return btn


class SelectionRangeEdit(ui.input):
    """An input that shows and edits the selected range as "r0:r1, c0:c1"."""

    def __init__(self, table: TableView) -> None:
        super().__init__(placeholder="rows, columns")
        self._table = table
        self.props("dense borderless input-class=text-right")
        self.classes("himena-selection-range")
        self.tooltip("Selected range (rows, columns). Edit and press Enter to select.")
        self.on("keydown.enter", self._on_enter)
        table.on_selection_change(self.sync)
        self.sync()

    def sync(self) -> None:
        rng = self._table.current_range
        if rng is None:
            r, c = self._table.current_index
            rng = (slice(r, r + 1), slice(c, c + 1))
        rsl, csl = rng
        self.value = f"{rsl.start}:{rsl.stop}, {csl.start}:{csl.stop}"

    def _on_enter(self) -> None:
        try:
            rsl, csl = _parse_range(str(self.value), self._table.grid_shape)
        except ValueError:
            self.sync()
            return
        self._table.set_selections([(rsl, csl)])


def _parse_range(text: str, shape: tuple[int, int]) -> Range:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        raise ValueError(f"Invalid range: {text!r}")
    return _parse_slice(parts[0], shape[0]), _parse_slice(parts[1], shape[1])


def _parse_slice(text: str, size: int) -> slice:
    if ":" in text:
        start_str, stop_str = text.split(":", 1)
        start = int(start_str) if start_str.strip() else 0
        stop = int(stop_str) if stop_str.strip() else size
    else:
        start = int(text)
        stop = start + 1
    start = min(max(start, 0), size)
    stop = min(max(stop, start), size)
    if start == stop:
        raise ValueError("Empty range.")
    return slice(start, stop)


def _as_str_list(values: Sequence[Any] | None) -> list[str] | None:
    if values is None:
        return None
    return [str(v) for v in values]
