"""Array viewer of the web backend."""

from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from typing import TYPE_CHECKING, Any

import numpy as np
from nicegui import ui
from nicegui.events import ValueChangeEventArguments

from himena.consts import StandardType
from himena.data_wrappers import ArrayWrapper, wrap_array
from himena.plugins import validate_protocol
from himena.standards.model_meta import ArrayMeta
from himena.types import WidgetDataModel
from himena.utils.collections import UndoRedoStack
from himena.utils.misc import is_structured
from himena_builtins._table_utils import format_table_value, parse_string
from himena_builtins.web.widgets._table import (
    SelectionRangeEdit,
    TableView,
    menu_item,
)

if TYPE_CHECKING:
    from himena.widgets import MainWindow


class WebArrayView(ui.element):
    """A widget for viewing n-D arrays.

    ## Basic Usage

    The 2D array sliced for the last dimensions (such as A[2, 1, :, :]) are shown in the
    table. "2D array" can be any numpy-like arrays, including `xarray.DataArray`,
    `dask.array.Array`, `cupy.ndarray`, etc. If the array is more than 2D, spinboxes are
    shown in the bottom of the widget to select the slice. Numpy structured arrays are
    also supported.

    ## Copying Data

    Selected range can be copied `Ctrl+C`. The copied data is in tab-separated format so
    that it can be pasted to spreadsheet softwares.

    ## Editing Data

    You can edit the data in the current slice of the array. Input text will be parsed
    to the dtype of the array.
    """

    __himena_widget_id__ = "builtins:WebArrayView"
    __himena_display_name__ = "Built-in Array Viewer"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.style(
            "display: flex; flex-direction: column; width: 100%; height: 100%; "
            "min-height: 0; overflow: hidden"
        )
        self._ui = himena_ui
        self._arr: ArrayWrapper | None = None
        self._arr_slice: np.ndarray = np.zeros((0, 0))
        self._is_original_array = True
        self._axes = None
        self._model_type = StandardType.ARRAY
        self._undo_stack = UndoRedoStack[EditAction](size=20)
        self._modified_override: bool | None = None
        with self:
            with ui.element("div").style("flex: 1 1 auto; min-height: 0"):
                self._table = TableView(
                    self._get_cells, row_height=20, col_width=55, monospace=True
                )
            self._spinbox_row = ui.element("div").classes("himena-array-slice-row")
            with self._spinbox_row:
                ui.label("Slice:")
        self._spinbox_row.set_visibility(False)
        self._spinboxes: list[ui.number] = []
        self._table.on_edit(self._on_edit)
        self._table.on_command(self._on_command)
        self._table.on_paste(self.paste_data)
        self._table.set_menu([menu_item("copy", "Copy"), menu_item("paste", "Paste")])
        self._control = WebArrayViewControl(self)

    @property
    def table(self) -> TableView:
        """The table view element."""
        return self._table

    @property
    def array(self) -> ArrayWrapper | None:
        return self._arr

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        was_none = self._arr is None
        arr = wrap_array(model.value)
        self._arr = arr
        self._is_original_array = True
        arr_structured = is_structured(arr.arr)
        self._update_spinbox_for_shape(arr.shape, dims_shown=1 if arr_structured else 2)
        if isinstance(meta := model.metadata, ArrayMeta):
            if meta.current_indices is not None:
                indices = [i for i in meta.current_indices if i is not None]
                if len(indices) == len(self._spinboxes):
                    for sb, idx in zip(self._spinboxes, indices):
                        sb.value = int(idx)
            self._axes = meta.axes
        self._update_slice()
        if was_none:
            self._update_width_by_dtype()
        if isinstance(meta, ArrayMeta) and meta.selections:
            self._table.set_selections(
                [
                    (slice(r0, r1), slice(c0, c1))
                    for (r0, r1), (c0, c1) in meta.selections
                ]
            )
        self._control.update_for_array(self)
        self._model_type = model.type
        self._undo_stack.clear()
        self._modified_override = None

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        # NOTE: if this model is passed to another widget and modified in this widget,
        # the other array will be modified as well. To avoid this, we need to reset the
        # copy-on-write state of this array.
        self._is_original_array = True
        current_indices = tuple(
            None if isinstance(sl, slice) else sl for sl in self._get_slice()
        )
        return WidgetDataModel(
            value=self._arr.arr if self._arr is not None else None,
            type=self.model_type(),
            extension_default=".npy",
            metadata=ArrayMeta(
                axes=self._axes,
                current_indices=current_indices,
                selections=self._table.selections_as_tuples(),
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def size_hint(self):
        return 320, 280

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
    def control_widget(self) -> WebArrayViewControl:
        return self._control

    def set_indices(self, *indices: int):
        """Set the indices of the slice (for the dimensions not shown in the table)."""
        for sb, idx in zip(self._spinboxes, indices, strict=True):
            sb.value = int(idx)
        self._update_slice()

    # ------------------------------------------------------------------ slicing

    def _update_spinbox_for_shape(self, shape: tuple[int, ...], dims_shown: int):
        nspin = max(len(shape) - dims_shown, 0)
        while len(self._spinboxes) > nspin:
            self._spinboxes.pop().delete()
        for i, sb in enumerate(self._spinboxes):
            sb.max = shape[i] - 1
            if (sb.value or 0) > shape[i] - 1:
                sb.value = shape[i] - 1
        with self._spinbox_row:
            for i in range(len(self._spinboxes), nspin):
                sb = ui.number(
                    value=0,
                    min=0,
                    max=shape[i] - 1,
                    step=1,
                    precision=0,
                    on_change=self._on_spinbox_changed,
                )
                sb.props("dense borderless").classes("himena-array-slice")
                self._spinboxes.append(sb)
        self._spinbox_row.set_visibility(nspin > 0)

    def _on_spinbox_changed(self, e: ValueChangeEventArguments) -> None:
        if e.value is not None:
            self._update_slice()

    def _get_indices(self) -> tuple[int, ...]:
        return tuple(int(sb.value or 0) for sb in self._spinboxes)

    def _get_slice(self) -> tuple[int | slice, ...]:
        if self._arr is None or self._arr.ndim < 2:
            return (slice(None),)
        if is_structured(self._arr.arr):
            last_sl = (slice(None),)
        else:
            last_sl = (slice(None), slice(None))
        return self._get_indices() + last_sl

    def _update_slice(self) -> None:
        if self._arr is None:
            return
        arr = self._arr
        if arr.ndim < 2:
            arr_slice = arr.get_slice(())
            if not is_structured(arr_slice):
                arr_slice = arr_slice.reshape(-1, 1)
        else:
            arr_slice = arr.get_slice(self._get_slice())
        self._arr_slice = arr_slice
        if is_structured(arr_slice):
            names = arr_slice.dtype.names
            self._table.set_shape((arr_slice.shape[0], len(names)))
            self._table.set_header(
                names,
                col_tooltips=[
                    f"{name} (dtype: {arr_slice.dtype.fields[name][0]})"
                    for name in names
                ],
            )
            self._table.set_align(
                [
                    "r" if self._dtype_at(c).kind in "iuf" else "l"
                    for c in range(len(names))
                ]
            )
        else:
            self._table.set_shape(arr_slice.shape)
            self._table.set_header(None)
            self._table.set_align("right" if arr_slice.dtype.kind in "iuf" else "left")
        self._table.refresh()

    def _dtype_at(self, c: int) -> np.dtype:
        dtype = self._arr_slice.dtype
        if dtype.names is None:
            return dtype
        return dtype.fields[dtype.names[c]][0]

    def _update_width_by_dtype(self):
        dtype = self._arr_slice.dtype
        if dtype.names is not None:
            return
        kind, depth = dtype.kind, dtype.itemsize
        if kind in "uif":
            width = min(depth * 40, 55)
        elif kind == "c":
            width = min(depth * 40 + 8, 55)
        else:
            width = 55
        self._table.set_cell_size(20, width)

    def _get_cells(self, r0: int, r1: int, c0: int, c1: int) -> list[list[str]]:
        arr = self._arr_slice
        if arr.dtype.names is not None:
            columns = []
            for c in range(c0, c1):
                name = arr.dtype.names[c]
                kind = self._dtype_at(c).kind
                columns.append([format_table_value(v, kind) for v in arr[r0:r1][name]])
            return [list(row) for row in zip(*columns)]
        kind = arr.dtype.kind
        block = arr[r0:r1, c0:c1]
        return [[format_table_value(v, kind) for v in row] for row in block]

    # ------------------------------------------------------------------ editing

    def _on_edit(self, r: int, c: int, text: str) -> None:
        self.array_update(self._get_indices() + (r, c), text, record_undo=True)

    def array_update(self, sl, value: Any, *, record_undo: bool = True) -> None:
        """Update the data at the given index."""
        if self._arr is None:
            return
        _ud_old_data = self._arr[sl]
        if isinstance(_ud_old_data, ArrayWrapper):
            _ud_old_data = _ud_old_data.copy()
        if self._is_original_array:
            self._arr = self._arr.copy()
            self._is_original_array = False
        if isinstance(value, str):
            self._arr[sl] = parse_string(value, self._arr.dtype.kind)
        else:
            # called in undo/redo
            self._arr[sl] = value
        _ud_new_data = self._arr[sl]
        if isinstance(_ud_new_data, ArrayWrapper):
            _ud_new_data = _ud_new_data.copy()
        if record_undo:
            self._undo_stack.push(EditAction(_ud_old_data, _ud_new_data, sl))
        self._update_slice()

    def undo(self):
        if action := self._undo_stack.undo():
            action.invert().apply(self)

    def redo(self):
        if action := self._undo_stack.redo():
            action.apply(self)

    def _on_command(self, key: str) -> None:
        if key in ("copy", "copy-with-header"):
            self.copy_data()
        elif key == "undo":
            self.undo()
        elif key == "redo":
            self.redo()

    def copy_data(self):
        """Copy the selected range as a tab-separated text."""
        sels = self._table.ranges
        if len(sels) > 1:
            raise ValueError("Cannot copy multiple selections.")
        rsl, csl = self._table.get_single_range()
        arr_slice = self._arr_slice
        if arr_slice.dtype.names is not None:
            fields = [arr_slice.dtype.names[i] for i in range(csl.start, csl.stop)]
            rows = arr_slice[rsl][fields].tolist()
            text = "\n".join("\t".join(str(v) for v in row) for row in rows)
        else:
            buf = StringIO()
            fmt = "%d" if arr_slice.dtype.kind in "iub" else "%s"
            np.savetxt(buf, arr_slice[rsl, csl], delimiter="\t", fmt=fmt)
            text = buf.getvalue().rstrip("\n")
        if self._ui is not None:
            self._ui.set_clipboard(text=text)

    def paste_data(self, text: str) -> None:
        """Paste a tab-separated text to the selected cells."""
        if not text or not self.is_editable() or self._arr is None:
            return
        if is_structured(self._arr.arr):
            raise NotImplementedError("Structured array paste is not implemented.")
        arr_paste = np.loadtxt(
            StringIO(text), dtype=np.dtypes.StringDType(), delimiter="\t", ndmin=2
        )
        rng = self._table.get_single_range()
        if rng[0].stop - rng[0].start == 1 and rng[1].stop - rng[1].start == 1:
            # 1x1 selection can be pasted to any size
            rng = (
                slice(rng[0].start, rng[0].start + arr_paste.shape[0]),
                slice(rng[1].start, rng[1].start + arr_paste.shape[1]),
            )
        nr, nc = self._arr_slice.shape
        if rng[0].stop > nr or rng[1].stop > nc:
            raise ValueError("Cannot paste outside of the array.")
        sl = self._get_indices() + rng
        values = np.vectorize(lambda s: parse_string(s, self._arr.dtype.kind))(
            arr_paste
        )
        self.array_update(sl, values.astype(self._arr.dtype), record_undo=True)
        self._table.set_selections([rng])


class WebArrayViewControl(ui.element):
    """Control widget of the array viewer."""

    def __init__(self, widget: WebArrayView):
        super().__init__("div")
        self.classes("himena-control")
        with self:
            self._label = ui.label("")
            SelectionRangeEdit(widget.table)

    def update_for_array(self, widget: WebArrayView):
        arr = widget.array
        if arr is None:
            self._label.text = "No data available."
            return
        _type_desc = widget.model_type()
        if not is_structured(arr.arr):
            self._label.text = f"{_type_desc} {arr.shape!r} {arr.dtype}"
        else:
            ncols = len(arr.dtype.names)
            self._label.text = f"{_type_desc} {arr.shape!r} x {ncols} fields"


@dataclass
class EditAction:
    old: Any
    new: Any
    index: Any

    def invert(self) -> EditAction:
        return EditAction(self.new, self.old, self.index)

    def apply(self, widget: WebArrayView):
        new = self.new.arr if isinstance(self.new, ArrayWrapper) else self.new
        widget.array_update(self.index, new, record_undo=False)
