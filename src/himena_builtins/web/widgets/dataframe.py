"""DataFrame viewer of the web backend."""

from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from typing import TYPE_CHECKING, Any, Mapping

from cmap import Color, Colormap
import numpy as np
from nicegui import ui

from himena.consts import StandardType
from himena.data_wrappers import DataFrameWrapper, wrap_dataframe
from himena.plugins import config_field, validate_protocol
from himena.standards import plotting as hplt, roi as _roi
from himena.standards.model_meta import DataFrameMeta, DataFramePlotMeta, TableMeta
from himena.types import WidgetDataModel
from himena.utils import proxy
from himena.utils.collections import UndoRedoStack
from himena_builtins._table_utils import format_table_value, parse_string
from himena_builtins.web.widgets._table import (
    SelectionRangeEdit,
    TableView,
    icon_button,
    menu_item,
)

if TYPE_CHECKING:
    from numpy.typing import NDArray
    from himena.widgets import MainWindow
    from himena_builtins.web.plot._canvas import WebModelMatplotlibCanvas

    _Index = int | slice | NDArray[np.integer]


@dataclass
class DataFrameConfigs:
    separator_on_copy: str = config_field(
        default="\\t",
        tooltip="Separator used when the content of table is copied to the clipboard.",
    )


class WebDataFrameView(ui.element):
    """A table widget for viewing DataFrame.

    ## Basic Usage

    - This widget is a table widget for viewing a dataframe. Supported data types
      includes `dict[str, numpy.ndarray]`, `pandas.DataFrame`, `polars.DataFrame`,
      `pyarrow.Table` and `narwhals.DataFrame`.
    - Each item can be edited by double-clicking it if the widget is editable, but only
      the standard scalar types are supported.
    - `Ctrl+C` copies the selected cells and `Ctrl+Shift+C` copies them with the header.
    """

    __himena_widget_id__ = "builtins:WebDataFrameView"
    __himena_display_name__ = "Built-in DataFrame Viewer"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.style("width: 100%; height: 100%; min-height: 0; overflow: hidden")
        self._ui = himena_ui
        self._df: DataFrameWrapper = wrap_dataframe({})
        self._transpose = False
        self._proxy: proxy.TableProxy = proxy.IdentityProxy()
        self._undo_stack = UndoRedoStack[EditAction](size=20)
        self._modified_override: bool | None = None
        self._model_type = StandardType.DATAFRAME
        self._extension_default = ".csv"
        self._sep_on_copy = "\t"
        with self:
            self._table = TableView(self._get_cells)
        self._table.on_edit(self._on_edit)
        self._table.on_command(self._on_command)
        self._table.on_paste(self.paste_data)
        self._control = WebDataFrameViewControl(self)
        self._update_menu()

    @property
    def table(self) -> TableView:
        """The table view element."""
        return self._table

    @property
    def dataframe(self) -> DataFrameWrapper:
        return self._df

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        df = wrap_dataframe(model.value)
        transpose = False
        if isinstance(meta := model.metadata, DataFrameMeta):
            transpose = meta.transpose
        self._df = df
        self._transpose = transpose
        self._proxy = proxy.IdentityProxy()
        self._table.set_sort_indicator(None)
        if ext := model.extension_default:
            self._extension_default = ext
        self._update_view()
        if isinstance(meta := model.metadata, TableMeta):
            selections = [
                (slice(r0, r1), slice(c0, c1)) for (r0, r1), (c0, c1) in meta.selections
            ]
            current = meta.current_position
            self._table.set_selections(
                selections, tuple(current) if current is not None else (0, 0)
            )
        if transpose and df.num_rows() == 1:
            # single-row, row-oriented table should be expanded
            self._table.autofit_columns()
        self._model_type = model.type
        self._undo_stack.clear()
        self._modified_override = None

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=self._df.unwrap(),
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=DataFrameMeta(
                current_position=list(self._table.current_index),
                selections=self._table.selections_as_tuples(),
                transpose=self._transpose,
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def update_configs(self, cfg: DataFrameConfigs):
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
        # editing a transposed table is not supported
        self._table.set_editable(value and not self._transpose)
        self._update_menu()

    @validate_protocol
    def control_widget(self) -> WebDataFrameViewControl:
        return self._control

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 300

    def edit_cell(self, r: int, c: int, value: str):
        """Emulate editing an item at (r, c) with the given string value."""
        self._on_edit(r, c, value)

    # ------------------------------------------------------------------ view

    def _update_view(self) -> None:
        df = self._df
        nr, nc = df.num_rows(), df.num_columns()
        names = [str(name) for name in df.column_names()]
        tooltips = [
            f"{name} (dtype: {df.get_dtype(i).name})" for i, name in enumerate(names)
        ]
        if self._transpose:
            self._table.set_shape((nc, nr))
            self._table.set_header(None, row_labels=names)
        else:
            self._table.set_shape((nr, nc))
            self._table.set_header(names, col_tooltips=tooltips)
        self._table.set_editable(self._table.editable and not self._transpose)
        self._table.refresh()
        self._control.update_for_table(self)

    def _update_menu(self) -> None:
        self._table.set_menu(
            [
                menu_item("copy", "Copy Data"),
                menu_item("copy-header", "Copy Header"),
                menu_item("copy-with-header", "Copy Data With Header"),
                menu_item("paste", "Paste", enabled=self.is_editable()),
            ]
        )

    def _get_cells(self, r0: int, r1: int, c0: int, c1: int) -> list[list[str]]:
        if self._transpose:
            # rows of the view are the columns of the dataframe
            columns = self._formatted_columns(slice(c0, c1), r0, r1)
            return [list(col) for col in columns]
        columns = self._formatted_columns(self._map_row_index(slice(r0, r1)), c0, c1)
        return [list(row) for row in zip(*columns)]

    def _formatted_columns(self, rows, c0: int, c1: int) -> list[list[str]]:
        sub = self._df.get_subset(rows, slice(c0, c1))
        out = []
        for j, name in enumerate(sub.column_names()):
            kind = self._df.get_dtype(c0 + j).kind
            values = sub.column_to_array(name)
            out.append([format_table_value(v, kind) for v in values])
        return out

    # ------------------------------------------------------------------ commands

    def _on_command(self, key: str) -> None:
        if key == "copy":
            self.copy_data()
        elif key == "copy-with-header":
            self.copy_data(header=True)
        elif key == "copy-header":
            self.copy_header()
        elif key == "undo":
            self.undo()
        elif key == "redo":
            self.redo()
        elif key == "sort":
            self._sort_table_by_column()
        elif key == "autofit":
            self._auto_resize_columns()

    def _set_clipboard(self, text: str) -> None:
        if self._ui is not None:
            self._ui.set_clipboard(text=text)

    def copy_data(self, header: bool = False):
        """Copy the selected range to the clipboard."""
        r, c = self._table.get_single_range()
        if self._transpose:
            r, c = c, r
            csv_text = self._df.get_subset(r, c).to_csv_string("\t", header=False)
            # transpose the text table
            rows = [line.split("\t") for line in csv_text.splitlines()]
            csv_text = "\n".join("\t".join(col) for col in zip(*rows))
        else:
            r1 = self._map_row_index(r)
            csv_text = self._df.get_subset(r1, c).to_csv_string("\t", header=header)
        self._set_clipboard(csv_text)

    def copy_header(self):
        """Copy the header text(s)"""
        r, c = self._table.get_single_range()
        if self._transpose:
            c = r
        columns = self._df.column_names()[c]
        self._set_clipboard(self._sep_on_copy.join(str(col) for col in columns))

    def paste_data(self, text: str):
        """Paste a text data to the selected cells."""
        if not text or not self.is_editable():
            return
        arr_paste = np.loadtxt(
            StringIO(text), dtype=np.dtypes.StringDType(), delimiter="\t", ndmin=2
        )
        if cur_range := self._table.current_range:
            rsl, csl = cur_range
        else:
            r, c = self._table.current_index
            rsl, csl = slice(r, r + 1), slice(c, c + 1)
        r0, r1 = rsl.start, rsl.stop
        c0, c1 = csl.start, csl.stop
        if r1 - r0 == 1 and c1 - c0 == 1:
            # single cell selected, expand to fit the pasted data
            r1 = r0 + arr_paste.shape[0]
            c1 = c0 + arr_paste.shape[1]
        elif arr_paste.shape == (1, 1):
            arr_paste = np.full(
                (r1 - r0, c1 - c0), arr_paste[0, 0], dtype=arr_paste.dtype
            )
        elif arr_paste.shape != (r1 - r0, c1 - c0):
            raise ValueError(
                f"Pasted data shape {arr_paste.shape} does not match selection shape "
                f"{(r1 - r0, c1 - c0)}."
            )
        nr, nc = self._df.num_rows(), self._df.num_columns()
        if r1 > nr or c1 > nc:
            raise ValueError("Cannot paste outside of the dataframe.")
        columns = self._df.column_names()
        df_paste = {}
        for ci in range(c0, c1):
            dtype_kind = self._df.get_dtype(ci).kind
            df_paste[columns[ci]] = [
                parse_string(each, dtype_kind) for each in arr_paste[:, ci - c0]
            ]
        self.dataframe_update((slice(r0, r1), slice(c0, c1)), wrap_dataframe(df_paste))
        self._table.set_selections([(slice(r0, r1), slice(c0, c1))])
        self._table.refresh()

    def _on_edit(self, r: int, c: int, text: str) -> None:
        value = parse_string(text, self._df.get_dtype(c).kind)
        cname = self._df.column_names()[c]
        self.dataframe_update((r, c), wrap_dataframe({cname: np.array([value])}))
        self._table.refresh()

    def dataframe_update(
        self,
        index: tuple[_Index, _Index],
        df: DataFrameWrapper,
        record_undo: bool = True,
    ):
        r, c = index
        r1 = self._map_row_index(r)
        if isinstance(r1, int | np.integer):
            r1 = slice(int(r1), int(r1) + 1)
        if isinstance(c, slice):
            crange = range(c.start, c.stop)
            csl = c
        elif isinstance(c, np.ndarray):
            crange = c
            csl = c
        else:
            crange = [c]
            csl = slice(c, c + 1)
        old = self._df.get_subset(r1, csl).copy()

        column_names = self._df.column_names()
        _df_updated = self._df
        for i_col in crange:
            name = column_names[i_col]
            target = self._df.column_to_array(name).copy()
            target[r1] = df.column_to_array(name)
            _df_updated = _df_updated.with_columns({name: target})
        new = _df_updated.get_subset(r1, csl).copy()
        self._df = _df_updated
        if isinstance(prx := self._proxy, proxy.SortProxy) and _index_contains(
            prx.index, c
        ):
            self._recalculate_proxy()
        if record_undo:
            self._undo_stack.push(EditAction(old, new, (r1, csl)))

    def undo(self):
        """Undo the last action."""
        if action := self._undo_stack.undo():
            action.invert().apply(self)
            self._table.refresh()

    def redo(self):
        """Redo the last undone action."""
        if action := self._undo_stack.redo():
            action.apply(self)
            self._table.refresh()

    # ------------------------------------------------------------------ sorting

    def _auto_resize_columns(self):
        self._table.autofit_columns()

    def _set_proxy(self, prx: proxy.TableProxy) -> None:
        self._proxy = prx
        if isinstance(prx, proxy.SortProxy):
            self._table.set_sort_indicator(prx.index, prx.ascending)
        else:
            self._table.set_sort_indicator(None)
        self._table.refresh()

    def _sort_table_by_column(self):
        """Sort the table by the current column."""
        if self._transpose:
            raise NotImplementedError("Sorting is not supported for transposed table.")
        if not (selected_cols := self._table.selected_columns()):
            selected_cols = {self._table.current_index[1]}
        c = min(selected_cols)
        if c >= self._df.num_columns():
            return
        prx = self._proxy
        if isinstance(prx, proxy.SortProxy) and c == prx.index:
            new = prx.switch_ascending() if prx.ascending else proxy.IdentityProxy()
        else:
            new = proxy.SortProxy.from_dataframe(c, self._df)
        self._set_proxy(new)

    def _recalculate_proxy(self):
        if isinstance(prx := self._proxy, proxy.SortProxy):
            self._set_proxy(
                prx.from_dataframe(prx.index, self._df, ascending=prx.ascending)
            )

    def _map_row_index(self, r: _Index) -> _Index:
        if isinstance(prx := self._proxy, proxy.SortProxy):
            if isinstance(r, slice):
                return prx.map(np.arange(r.start, r.stop))
            return prx.map(r)
        return r


class WebDictView(WebDataFrameView):
    """A widget for viewing dictionary with scalar values."""

    __himena_widget_id__ = "builtins:WebDictView"
    __himena_display_name__ = "Built-in Dictionary Viewer"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__(himena_ui)
        self._extension_default = ".json"
        self._model_type = StandardType.DICT
        self._table.set_column_header_visible(False)

    @validate_protocol
    def update_model(self, model: WidgetDataModel[dict]):
        if not isinstance(model.value, Mapping):
            raise TypeError(f"Expected a mapping, got {type(model.value)}.")
        was_empty = self._df.num_columns() == 0
        # keys are shown as the row labels
        self._df = wrap_dataframe({k: [v] for k, v in model.value.items()})
        self._transpose = True
        self._proxy = proxy.IdentityProxy()
        self._table.set_sort_indicator(None)
        if ext := model.extension_default:
            self._extension_default = ext
        self._update_view()
        if was_empty:
            self._table.autofit_columns()
        self._model_type = model.type
        self._undo_stack.clear()
        self._modified_override = None

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value={k: v[0] for k, v in self._df.to_dict().items()},
            type=self.model_type(),
            extension_default=self._extension_default,
        )

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 260, 260


class WebDataFramePlotView(ui.element):
    """A widget for viewing a dataframe on the left and its plot on the right.

    ## Basic Usage

    All the columns of the dataframe must be numerical data type. If there's only one
    column, it will be considered as the y values. If there are more, the first column
    will be the x values and the rest of the columns will be separate y values. If there
    are more than one set of y values, selecting the columns will highlight the plot on
    the right.
    """

    __himena_widget_id__ = "builtins:WebDataFramePlotView"
    __himena_display_name__ = "Built-in DataFrame Plot View"

    def __init__(self, himena_ui: MainWindow | None = None):
        from himena_builtins.web.plot._canvas import WebModelMatplotlibCanvas

        super().__init__("div")
        self.classes("himena-dataframe-plot-view")
        with self:
            splitter = ui.splitter(value=35, limits=(5, 95))
        splitter.classes("himena-dataframe-plot-splitter")
        with splitter.before:
            self._table_widget = WebDataFrameView(himena_ui)
        with splitter.after:
            right = ui.element("div").classes("himena-dataframe-plot-right")
        with right:
            self._plot_widget: WebModelMatplotlibCanvas = WebModelMatplotlibCanvas()
        # the toolbar of the plot is shown above the plot
        self._plot_widget.control_widget().move(right, target_index=0)
        self._plot_widget.update_model(
            WidgetDataModel(value=hplt.figure(), type=StandardType.PLOT)
        )
        self._splitter = splitter
        self._model_type = StandardType.DATAFRAME_PLOT
        self._color_cycle: list[str] | None = None
        self._y_column_names: list[str] = []
        self._table_widget.table.on_selection_change(self._update_plot_for_selections)

    @property
    def table_widget(self) -> WebDataFrameView:
        """The dataframe viewer on the left."""
        return self._table_widget

    @property
    def plot_widget(self) -> WebModelMatplotlibCanvas:
        """The plot canvas on the right."""
        return self._plot_widget

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        df = wrap_dataframe(model.value)
        col_names = df.column_names()
        if isinstance(meta := model.metadata, DataFramePlotMeta):
            plot_type = meta.plot_type
            plot_background_color = meta.plot_background_color
            plot_color_cycle_name = meta.plot_color_cycle
        else:
            plot_type = "line"
            plot_background_color = "#FFFFFF"
            plot_color_cycle_name = None
        if plot_color_cycle_name is None:
            if np.mean(Color(plot_background_color).rgba) > 0.5:
                plot_color_cycle = Colormap("tab10")
            else:
                plot_color_cycle = Colormap("colorbrewer:Dark2")
        else:
            plot_color_cycle = Colormap(plot_color_cycle_name)

        if len(col_names) == 0:
            raise ValueError("No columns in the dataframe.")
        elif len(col_names) == 1:
            x = np.arange(df.num_rows())
            y_column_names = col_names
        else:
            x = df.column_to_array(col_names[0])
            y_column_names = col_names[1:]
        fig = hplt.figure(background_color=plot_background_color)
        colors = plot_color_cycle.color_stops.colors
        if colors[0].rgba8[3] == 0:
            colors = colors[1:]
        for i, ylabel in enumerate(y_column_names):
            y = df.column_to_array(ylabel)
            color = colors[i % len(colors)]
            if plot_type == "line":
                fig.plot(x, y, color=color, name=ylabel)
            elif plot_type == "scatter":
                fig.scatter(x, y, color=color, name=ylabel)
            else:
                raise ValueError(f"Unsupported plot type: {plot_type!r}")
        self._y_column_names = y_column_names
        self._table_widget.update_model(model)
        self._plot_widget.update_model(
            WidgetDataModel(value=fig, type=StandardType.PLOT)
        )
        self._model_type = model.type
        self._color_cycle = [c.hex for c in colors]

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        table = self._table_widget.table
        return WidgetDataModel(
            value=self._table_widget.dataframe.unwrap(),
            type=self.model_type(),
            extension_default=".csv",
            metadata=DataFramePlotMeta(
                current_position=list(table.current_index),
                selections=table.selections_as_tuples(),
                plot_type="line",
                plot_color_cycle=self._color_cycle,
                plot_background_color="#FFFFFF",
                rois=_roi.RoiListModel(),
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def is_modified(self) -> bool:
        return self._table_widget.is_modified()

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._table_widget.set_modified(value)

    @validate_protocol
    def is_editable(self) -> bool:
        return self._table_widget.is_editable()

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._table_widget.set_editable(value)

    @validate_protocol
    def control_widget(self) -> WebDataFrameViewControl:
        return self._table_widget.control_widget()

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 480, 300

    def _update_plot_for_selections(self) -> None:
        axes_layout = self._plot_widget._plot_models
        if not isinstance(axes_layout, hplt.SingleAxes):
            return
        nrows = self._table_widget.dataframe.num_rows()
        inds: set[int] = set()
        for rsl, csl in self._table_widget.table.ranges:
            if rsl.start == 0 and rsl.stop >= nrows:  # column selection
                inds.update(range(csl.start, csl.stop))
        if len(self._y_column_names) < self._table_widget.dataframe.num_columns():
            inds.discard(0)  # x axis
            offset = 1
        else:
            offset = 0
        selected_names = {
            self._y_column_names[i - offset]
            for i in inds
            if 0 <= i - offset < len(self._y_column_names)
        }
        if not selected_names:
            selected_names = set(self._y_column_names)
        changed = False
        for model in axes_layout.axes.models:
            alpha = 1.0 if model.name in selected_names else 0.4
            if isinstance(model, hplt.Line):
                changed |= model.edge.alpha != alpha
                model.edge.alpha = alpha
            elif isinstance(model, hplt.Scatter):
                changed |= model.face.alpha != alpha or model.edge.alpha != alpha
                model.face.alpha = alpha
                model.edge.alpha = alpha
        if changed:
            self._plot_widget.update_model(
                WidgetDataModel(value=axes_layout, type=StandardType.PLOT)
            )


class WebDataFrameViewControl(ui.element):
    """Control widget of the dataframe viewer."""

    def __init__(self, table: WebDataFrameView):
        super().__init__("div")
        self.classes("himena-control")
        with self:
            self._label = ui.label("")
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

    def update_for_table(self, table: WebDataFrameView):
        df = table.dataframe
        self._label.text = f"{df.type_name()} ({df.num_rows()}, {df.num_columns()})"


@dataclass
class EditAction:
    old: DataFrameWrapper
    new: DataFrameWrapper
    index: tuple[Any, Any]  # row indices are already mapped by the sort proxy

    def invert(self) -> EditAction:
        return EditAction(self.new, self.old, self.index)

    def apply(self, table: WebDataFrameView):
        r, c = self.index
        df = table._df
        crange = range(c.start, c.stop) if isinstance(c, slice) else c
        names = df.column_names()
        for i_col in crange:
            name = names[i_col]
            target = df.column_to_array(name).copy()
            target[r] = self.new.column_to_array(name)
            df = df.with_columns({name: target})
        table._df = df
        table._recalculate_proxy()


def _index_contains(index: int, sl: Any) -> bool:
    if isinstance(sl, slice):
        return sl.start <= index < sl.stop
    if isinstance(sl, np.ndarray):
        return bool(np.any(sl == index))
    return index == sl
