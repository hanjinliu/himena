"""Spreadsheet widget of the web backend."""

from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from typing import TYPE_CHECKING, Any, Iterable, Literal, Mapping

import numpy as np
from nicegui import ui

from himena.consts import StandardType
from himena.plugins import config_field, validate_protocol
from himena.standards.model_meta import TableMeta
from himena.types import WidgetDataModel
from himena.utils import proxy
from himena.utils.collections import UndoRedoStack
from himena_builtins._table_utils import (
    array_like_to_array,
    dict_to_array,
    size_to_shrink,
)
from himena_builtins.web.widgets._table import (
    MENU_SEPARATOR,
    SelectionRangeEdit,
    TableView,
    icon_button,
    menu_item,
)

if TYPE_CHECKING:
    from numpy.typing import NDArray
    from himena.widgets import MainWindow

    _Index = int | slice | NDArray[np.integer]

SEP_NAMES = {"\t": "Tab", " ": "Space", ",": "Comma", ";": "Semicolon"}


@dataclass
class SpreadsheetConfigs:
    default_cell_width: int = config_field(
        default=75,
        tooltip="Default width (pixel) of cells.",
    )
    default_cell_height: int = config_field(
        default=22,
        tooltip="Default height (pixel) of cells.",
    )
    separator_on_copy: str = config_field(
        default="\\t",
        tooltip="Separator used when the content of table is copied to the clipboard.",
    )


class WebSpreadsheet(ui.element):
    """Table widget for editing a 2D string array.

    ## Basic Usage

    Moving, selecting, editing and copying/pasting cells are supported like many other
    spreadsheet applications. Table can be sorted without changing the underlying data;
    click the sort button in the control widget to enable sorting on the current column.

    ## Keyboard Shortcuts

    - `↑`, `↓`, `←`, `→`: Move the current cell.
    - `PgUp`, `PgDn`, `Home`, `End`: Move the current cell by a page or to the edge.
    - `Ctrl+↑`, `Ctrl+↓`, `Ctrl+←`, `Ctrl+→`: Move the current cell to the edge.
    - `Shift` with the above keys: Extend the selection.
    - `Ctrl+X`: Cut the selected cells.
    - `Ctrl+C`: Copy the selected cells to the clipboard.
    - `Ctrl+V`: Paste the clipboard content to the selected cells.
    - `Ctrl+Z`: Undo the last action.
    - `Ctrl+Y`: Redo the last undone action.
    - `Ctrl+A`: Select all cells.
    - Type characters to start editing the current cell (input methods are supported).
    - `F2`: Start editing the current cell with its text.

    While editing a cell:

    - `Enter`, `Tab` (`Shift` to go back), `↑`, `↓`: Finish editing and move.
    - `←`, `→`: Finish editing and move if the editing was started by typing. Otherwise
      they move the caret (`F2` switches the behavior).
    - `Esc`: Cancel editing.

    ## Mouse Interaction

    - Click on a cell to select it.
    - Drag to select multiple cells.
    - Double click on a cell to edit it.
    - Right click for a context menu.
    """

    __himena_widget_id__ = "builtins:WebSpreadsheet"
    __himena_display_name__ = "Built-in Spreadsheet Editor"

    MIN_ROW_COUNT = 100
    MIN_COLUMN_COUNT = 30

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.style("width: 100%; height: 100%; min-height: 0; overflow: hidden")
        self._ui = himena_ui
        self._arr = np.empty((0, 0), dtype=np.dtypes.StringDType())
        self._is_original_array = True
        self._proxy: proxy.TableProxy = proxy.IdentityProxy()
        self._undo_stack = UndoRedoStack[TableAction](size=25)
        self._modified_override: bool | None = None
        self._model_type = StandardType.TABLE
        self._extension_default = ".csv"
        self._sep_on_copy = "\t"
        with self:
            self._table = TableView(self._get_cells)
        self._table.set_editable(True)
        self._table.on_edit(self._on_edit)
        self._table.on_command(self._on_command)
        self._table.on_paste(self.paste_text)
        self._table.set_menu(
            [
                menu_item("cut", "Cut"),
                menu_item("copy", "Copy"),
                menu_item("copy-csv", "Copy As CSV"),
                menu_item("copy-markdown", "Copy As Markdown"),
                menu_item("copy-html", "Copy As HTML"),
                menu_item("copy-rst", "Copy As rST"),
                menu_item("paste", "Paste"),
                MENU_SEPARATOR,
                menu_item("insert-row-above", "Insert Row Above"),
                menu_item("insert-row-below", "Insert Row Below"),
                menu_item("insert-column-left", "Insert Column Left"),
                menu_item("insert-column-right", "Insert Column Right"),
                MENU_SEPARATOR,
                menu_item("remove-rows", "Remove Selected Rows"),
                menu_item("remove-columns", "Remove Selected Columns"),
            ]
        )
        self._control = WebSpreadsheetControl(self)
        self._data_changed()

    @property
    def table(self) -> TableView:
        """The table view element."""
        return self._table

    def data_shape(self) -> tuple[int, int]:
        return self._arr.shape

    @validate_protocol
    def update_model(self, model: WidgetDataModel) -> None:
        value = model.value
        if value is None:
            table = np.empty((0, 0), dtype=np.dtypes.StringDType())
        else:
            if isinstance(value, Mapping):
                table = dict_to_array(value)
            else:
                table = array_like_to_array(value)
            if table.ndim < 2:
                table = table.reshape(-1, 1)
        self._arr = table
        self._is_original_array = True
        self._proxy = proxy.IdentityProxy()
        self._table.set_sort_indicator(None)

        sep: str | None = None
        current = None
        selections = []
        if isinstance(meta := model.metadata, TableMeta):
            if meta.separator is not None:
                sep = meta.separator
            if (pos := meta.current_position) is not None:
                current = tuple(pos)
            selections = [
                (slice(r0, r1), slice(c0, c1)) for (r0, r1), (c0, c1) in meta.selections
            ]
        if current is not None or selections:
            self._table.set_selections(selections, current)

        self._undo_stack.clear()
        self._modified_override = None
        self._control.set_separator(sep)
        self._model_type = model.type
        if ext := model.extension_default:
            self._extension_default = ext
        self._data_changed()

    @validate_protocol
    def to_model(self) -> WidgetDataModel[np.ndarray]:
        meta = TableMeta(
            current_position=list(self._table.current_index),
            selections=self._table.selections_as_tuples(),
        )
        if sep := self._control.separator:
            meta.separator = sep
        # NOTE: if this model is passed to another widget and modified in this widget,
        # the other array will be modified as well. To avoid this, we need to reset the
        # copy-on-write state of this array.
        self._is_original_array = True
        return WidgetDataModel(
            value=self._arr,
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=meta,
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def update_configs(self, cfg: SpreadsheetConfigs):
        self._table.set_cell_size(cfg.default_cell_height, cfg.default_cell_width)
        self._sep_on_copy = cfg.separator_on_copy.encode().decode("unicode_escape")

    @validate_protocol
    def is_modified(self) -> bool:
        if self._modified_override is not None:
            return self._modified_override
        return self._undo_stack.undoable()

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._modified_override = value

    @validate_protocol
    def is_editable(self) -> bool:
        return self._table.editable

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._table.set_editable(value)

    @validate_protocol
    def control_widget(self) -> WebSpreadsheetControl:
        return self._control

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 300

    def edit_cell(self, row: int, column: int, value: Any):
        """Emulate editing a cell."""
        self._on_edit(row, column, str(value))

    def _get_cells(self, r0: int, r1: int, c0: int, c1: int) -> list[list[str]]:
        rows = self._map_row_index(slice(r0, r1))
        return self._arr[rows, c0:c1].tolist()

    def _data_changed(self) -> None:
        """Update the view after the array is changed."""
        nr, nc = self._arr.shape
        grid = (max(nr + 1, self.MIN_ROW_COUNT), max(nc + 1, self.MIN_COLUMN_COUNT))
        self._table.set_shape(grid, (nr, nc))
        self._table.refresh()
        self._control.update_for_table(self)

    def _on_edit(self, row: int, column: int, text: str) -> None:
        self.array_update((row, column), text, record_undo=True)
        self._data_changed()

    def _on_command(self, key: str) -> None:
        if not (func := self._commands().get(key)):
            return None
        if key in _EDITING_COMMANDS and not self.is_editable():
            return None
        func()

    def _commands(self):
        return {
            "copy": self._copy_as_tsv,
            "copy-with-header": self._copy_as_tsv,
            "copy-csv": lambda: self._run_exec_action("builtins:table:copy-as-csv"),
            "copy-markdown": lambda: self._run_exec_action(
                "builtins:table:copy-as-markdown"
            ),
            "copy-html": lambda: self._run_exec_action("builtins:table:copy-as-html"),
            "copy-rst": lambda: self._run_exec_action("builtins:table:copy-as-rst"),
            "cut": self._cut_and_copy_to_clipboard,
            "delete": self._delete_selection,
            "undo": self.undo,
            "redo": self.redo,
            "insert-row-above": self._insert_row_above,
            "insert-row-below": self._insert_row_below,
            "insert-column-left": self._insert_column_left,
            "insert-column-right": self._insert_column_right,
            "remove-rows": self._remove_selected_rows,
            "remove-columns": self._remove_selected_columns,
            "sort": self._sort_table_by_column,
            "autofit": self._auto_resize_columns,
        }

    def _run_exec_action(self, command_id: str):
        if self._ui is not None:
            self._ui.exec_action(command_id, model_context=self.to_model())

    def _copy_as_tsv(self):
        self._run_exec_action("builtins:table:copy-as-tsv")

    def _cut_and_copy_to_clipboard(self):
        self._copy_as_tsv()
        self._delete_selection()

    # ------------------------------------------------------------------ editing

    def array_update(
        self,
        index: tuple[_Index, _Index],
        value: str | np.ndarray,
        *,
        record_undo: bool = True,
    ) -> None:
        """Update the data at the given index."""
        r, c = index
        arr = self._arr

        r1 = self._map_row_index(r)
        r_max = _index_max(r1)
        c_max = _index_max(c)
        if r_max >= arr.shape[0] or c_max >= arr.shape[1]:  # need expansion
            _ud_old_data = ""
            _ud_old_shape = arr.shape
            self.array_expand(r_max + 1, c_max + 1)
            _action_reshape = ReshapeAction(_ud_old_shape, self._arr.shape)
            arr = self._arr
        else:
            _ud_old_data = arr[r1, c]
            if isinstance(_ud_old_data, np.ndarray):
                _ud_old_data = _ud_old_data.copy()
            _action_reshape = None
        if self._is_original_array:
            self._arr = arr = arr.copy()
            self._is_original_array = False
        arr[r1, c] = value
        if isinstance(self._proxy, proxy.SortProxy) and _index_contains(
            self._proxy.index, c
        ):
            self._recalculate_proxy()
        _action = EditAction(_ud_old_data, arr[r1, c], (r1, c))
        if _action_reshape is not None:
            _action = ActionGroup([_action_reshape, _action])
        if record_undo:
            self._undo_stack.push(_action)

    def array_expand(self, nr: int, nc: int):
        """Expand the array to the given shape (nr, nc)."""
        old_arr = self._arr
        nr0, nc0 = old_arr.shape
        self._arr = np.pad(
            old_arr,
            [(0, max(nr - nr0, 0)), (0, max(nc - nc0, 0))],
            mode="constant",
            constant_values="",
        )
        self._is_original_array = False
        if nr0 != nr:
            self._recalculate_proxy()

    def array_shrink(self, nr: int, nc: int):
        """Shrink the array to the given shape."""
        # slicing returns the view of the array, so it should be marked as original.
        self._arr = self._arr[:nr, :nc]
        self._is_original_array = True
        if isinstance(prx := self._proxy, proxy.SortProxy):
            if prx.index >= nc:
                self._set_proxy(proxy.IdentityProxy())
            else:
                self._recalculate_proxy()

    def array_insert(
        self,
        index: int,
        axis: Literal[0, 1],
        values: np.ndarray | None = None,
        *,
        record_undo: bool = True,
    ) -> None:
        """Insert an empty array at the given index."""
        if axis == 0:
            index = self._proxy.map(index)
        self._arr = np.insert(
            self._arr, index, "" if values is None else values, axis=axis
        )
        self._is_original_array = False
        if axis == 0:
            self._recalculate_proxy()
        elif isinstance(prx := self._proxy, proxy.SortProxy) and index <= prx.index:
            prx._index += 1
        if record_undo:
            self._undo_stack.push(InsertAction(index, axis, values))
        self._data_changed()

    def array_delete(
        self,
        indices: Iterable[int],
        axis: Literal[0, 1],
        *,
        record_undo: bool = True,
    ):
        """Remove the array at the given index."""
        if axis == 0:
            indices = [int(self._proxy.map(idx)) for idx in indices]
        else:
            indices = list(indices)
        size_of_axis = self._arr.shape[axis]
        _action = ActionGroup(
            [
                RemoveAction(idx, axis, self._arr[_sl(idx, axis)].copy())
                for idx in sorted(indices, reverse=True)
                if idx < size_of_axis
            ]
        )
        self._arr = np.delete(self._arr, indices, axis=axis)
        self._is_original_array = False
        if axis == 0:
            self._recalculate_proxy()
        if axis == 1 and isinstance(prx := self._proxy, proxy.SortProxy):
            if prx.index in indices:
                self._set_proxy(proxy.IdentityProxy())
            else:
                prx._index -= sum(1 for i in indices if i < prx.index)
        if record_undo:
            self._undo_stack.push(_action)
        self._data_changed()

    def undo(self):
        """Undo the last action."""
        if action := self._undo_stack.undo():
            action.invert().apply(self)
            self._data_changed()

    def redo(self):
        """Redo the last undone action."""
        if action := self._undo_stack.redo():
            action.apply(self)
            self._data_changed()

    def paste_text(self, text: str) -> None:
        """Paste a tab-separated text at the selection."""
        if not text or not self.is_editable():
            return
        arr_paste = np.loadtxt(
            StringIO(text), dtype=np.dtypes.StringDType(), delimiter="\t", ndmin=2
        )
        _ud_old_shape = self.data_shape()
        sl0, sl1, _ud_old_data = self._paste_array(arr_paste)
        _ud_new_shape = self.data_shape()
        _action: TableAction = EditAction(_ud_old_data, arr_paste.copy(), (sl0, sl1))
        if _ud_old_shape != _ud_new_shape:
            _action = ActionGroup(
                [ReshapeAction(_ud_old_shape, _ud_new_shape), _action]
            )
        self._undo_stack.push(_action)
        self._data_changed()

    def _paste_array(self, arr_paste: np.ndarray) -> tuple[Any, slice, np.ndarray]:
        """Update the array and return the pasted range and old data."""
        arr = self._arr
        rng = self._table.get_single_range()
        row0, col0 = rng[0].start, rng[1].start
        lr = max(arr_paste.shape[0], rng[0].stop - rng[0].start)
        lc = max(arr_paste.shape[1], rng[1].stop - rng[1].start)

        r_expanded = c_expanded = False
        if (row0 + lr) > arr.shape[0]:
            arr = np.pad(
                arr,
                [(0, row0 + lr - arr.shape[0]), (0, 0)],
                mode="constant",
                constant_values="",
            )
            r_expanded = True
        if (col0 + lc) > arr.shape[1]:
            arr = np.pad(
                arr,
                [(0, 0), (0, col0 + lc - arr.shape[1])],
                mode="constant",
                constant_values="",
            )
            c_expanded = True
        if not r_expanded and not c_expanded:
            arr = arr.copy()
        target_r = slice(row0, row0 + lr)
        target_c = slice(col0, col0 + lc)
        self._arr = arr
        self._is_original_array = False
        if r_expanded:
            self._recalculate_proxy()
        target_r1 = self._map_row_index(target_r)

        old_data = arr[target_r1, target_c].copy()
        arr[target_r1, target_c] = arr_paste
        if isinstance(self._proxy, proxy.SortProxy) and _index_contains(
            self._proxy.index, target_c
        ):
            self._recalculate_proxy()

        # select what was just pasted
        self._table.set_selections([(target_r, target_c)])
        return target_r1, target_c, old_data

    def _delete_selection(self):
        if not self.is_editable():
            return
        _actions: list[TableAction] = []
        _maybe_empty_edges = False
        if self._is_original_array:
            self._arr = self._arr.copy()
            self._is_original_array = False
        arr = self._arr
        for r, c in self._table.ranges:
            # the selection may be out of the data
            r = slice(min(r.start, arr.shape[0]), min(r.stop, arr.shape[0]))
            c = slice(min(c.start, arr.shape[1]), min(c.stop, arr.shape[1]))
            if r.start == r.stop or c.start == c.stop:
                continue
            r1 = self._map_row_index(r)
            old_array = arr[r1, c].copy()
            _actions.append(EditAction(old_array, np.zeros_like(old_array), (r1, c)))
            arr[r1, c] = ""
            if _index_max(r1) + 1 == arr.shape[0] or c.stop == arr.shape[1]:
                _maybe_empty_edges = True
        # if this deletion makes the array edges empty, array should be shrunk.
        if _maybe_empty_edges:
            arr_nchars = np.char.str_len(arr)
            size_0 = size_to_shrink(np.max(arr_nchars, axis=1))
            size_1 = size_to_shrink(np.max(arr_nchars, axis=0))
            if size_0 < arr_nchars.shape[0] or size_1 < arr_nchars.shape[1]:
                self.array_shrink(size_0, size_1)
                _actions.append(ReshapeAction(arr_nchars.shape, (size_0, size_1)))
        if _actions:
            self._undo_stack.push(ActionGroup(_actions))
        self._data_changed()

    # ------------------------------------------------------------------ sorting

    def _set_proxy(self, prx: proxy.TableProxy) -> None:
        self._proxy = prx
        if isinstance(prx, proxy.SortProxy):
            self._table.set_sort_indicator(prx.index, prx.ascending)
        else:
            self._table.set_sort_indicator(None)

    def _recalculate_proxy(self):
        if isinstance(prx := self._proxy, proxy.SortProxy):
            self._set_proxy(
                prx.from_array(prx.index, self._arr, ascending=prx.ascending)
            )

    def _map_row_index(self, r: _Index):
        if isinstance(prx := self._proxy, proxy.SortProxy):
            if isinstance(r, slice):
                return prx.map(np.arange(r.start, r.stop))
            return prx.map(r)
        return r

    def _sort_table_by_column(self):
        """Sort the table by the current column."""
        if not (selected_cols := self._table.selected_columns()):
            selected_cols = {self._table.current_index[1]}
        c = min(selected_cols)
        if c >= self._arr.shape[1]:
            return
        prx = self._proxy
        if isinstance(prx, proxy.SortProxy) and c == prx.index:
            if prx.ascending:
                new = prx.switch_ascending()
            else:
                new = proxy.IdentityProxy()
        else:
            new = proxy.SortProxy.from_array(c, self._arr)
        self._set_proxy(new)
        self._table.refresh()

    def _auto_resize_columns(self):
        """Only resize columns relevant to the array to fit their contents."""
        self._table.autofit_columns()

    # ------------------------------------------------------------------ rows/columns

    def _insert_row_below(self):
        self.array_insert(self._table.current_index[0] + 1, 0)

    def _insert_row_above(self):
        self.array_insert(self._table.current_index[0], 0)

    def _insert_column_right(self):
        self.array_insert(self._table.current_index[1] + 1, 1)

    def _insert_column_left(self):
        self.array_insert(self._table.current_index[1], 1)

    def _remove_selected_rows(self):
        self.array_delete(self._table.selected_rows(), axis=0)

    def _remove_selected_columns(self):
        self.array_delete(self._table.selected_columns(), axis=1)


_EDITING_COMMANDS = {
    "cut",
    "delete",
    "undo",
    "redo",
    "insert-row-above",
    "insert-row-below",
    "insert-column-left",
    "insert-column-right",
    "remove-rows",
    "remove-columns",
}


class WebSpreadsheetControl(ui.element):
    """Control widget of the spreadsheet."""

    def __init__(self, table: WebSpreadsheet):
        super().__init__("div")
        self.classes("himena-control")
        self._separator: str | None = None
        with self:
            self._info_label = ui.label("")
            ui.label("|").style("opacity: 0.5")
            self._separator_label = ui.label("").tooltip("Separator of the file.")
            self._separator_label.set_visibility(False)
            with ui.element("div").classes("himena-table-tool-group"):
                icon_button(
                    "row_insert_top", "Insert row above", table._insert_row_above
                )
                icon_button(
                    "row_insert_bottom", "Insert row below", table._insert_row_below
                )
                icon_button(
                    "col_insert_left", "Insert column left", table._insert_column_left
                )
                icon_button(
                    "col_insert_right",
                    "Insert column right",
                    table._insert_column_right,
                )
            with ui.element("div").classes("himena-table-tool-group"):
                icon_button(
                    "row_remove", "Remove selected rows", table._remove_selected_rows
                )
                icon_button(
                    "col_remove",
                    "Remove selected columns",
                    table._remove_selected_columns,
                )
            with ui.element("div").classes("himena-table-tool-group"):
                icon_button(
                    "resize_col",
                    "Resize columns to fit the contents",
                    table._auto_resize_columns,
                )
                icon_button(
                    "sort_table",
                    "Sort the table by the current column",
                    table._sort_table_by_column,
                )
            SelectionRangeEdit(table.table)

    @property
    def separator(self) -> str | None:
        return self._separator

    def set_separator(self, sep: str | None) -> None:
        self._separator = sep
        if sep is None:
            self._separator_label.set_visibility(False)
        else:
            self._separator_label.text = f"Sep: {SEP_NAMES.get(sep, sep)}"
            self._separator_label.set_visibility(True)

    def update_for_table(self, table: WebSpreadsheet):
        self._info_label.text = f"Shape: {table.data_shape()!r}"


# ---------------------------------------------------------------------- undo/redo


@dataclass
class TableAction:
    """Base class for table undo/redo actions."""

    def invert(self) -> TableAction:
        return self

    def apply(self, table: WebSpreadsheet):
        raise NotImplementedError("Apply method must be implemented.")


@dataclass
class EditAction(TableAction):
    old: Any
    new: Any
    index: tuple[Any, Any]

    def invert(self) -> TableAction:
        return EditAction(self.new, self.old, self.index)

    def apply(self, table: WebSpreadsheet):
        r, c = self.index
        if table._is_original_array:
            table._arr = table._arr.copy()
            table._is_original_array = False
        table._arr[r, c] = self.new
        table._recalculate_proxy()


@dataclass
class ReshapeAction(TableAction):
    old: tuple[int, int]
    new: tuple[int, int]

    def invert(self) -> TableAction:
        return ReshapeAction(self.new, self.old)

    def apply(self, table: WebSpreadsheet):
        r_old, c_old = self.old
        r_new, c_new = self.new
        if r_new >= r_old and c_new >= c_old:
            table.array_expand(r_new, c_new)
        elif r_new <= r_old and c_new <= c_old:
            table.array_shrink(r_new, c_new)
        else:
            raise ValueError(
                f"This reshape ({self.old} -> {self.new}) is not supported."
            )


@dataclass
class InsertAction(TableAction):
    index: int
    axis: Literal[0, 1]
    array: np.ndarray | None = None

    def invert(self) -> TableAction:
        return RemoveAction(self.index, self.axis, self.array)

    def apply(self, table: WebSpreadsheet):
        table.array_insert(self.index, self.axis, self.array, record_undo=False)


@dataclass
class RemoveAction(TableAction):
    index: int
    axis: Literal[0, 1]
    array: np.ndarray | None

    def invert(self) -> TableAction:
        return InsertAction(self.index, self.axis, self.array)

    def apply(self, table: WebSpreadsheet):
        table.array_delete([self.index], self.axis, record_undo=False)


@dataclass
class ActionGroup(TableAction):
    actions: list[TableAction]  # operation from actions[0] to actions[-1]

    def invert(self) -> TableAction:
        return ActionGroup([action.invert() for action in self.actions[::-1]])

    def apply(self, table: WebSpreadsheet):
        for action in self.actions:
            action.apply(table)


def _sl(idx: int, axis: Literal[0, 1]) -> tuple:
    if axis == 0:
        return idx, slice(None)
    return slice(None), idx


def _index_max(r: _Index) -> int:
    if isinstance(r, slice):
        return r.stop - 1
    elif isinstance(r, np.ndarray):
        return int(r.max())
    return r


def _index_contains(index: int, sl: Any) -> bool:
    if isinstance(sl, slice):
        return sl.start <= index < sl.stop
    if isinstance(sl, np.ndarray):
        return bool(np.any(sl == index))
    return index == sl
