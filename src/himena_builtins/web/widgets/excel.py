"""Excel book editor of the web backend (tabs of spreadsheets)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, Mapping

from nicegui import ui
from nicegui.events import ValueChangeEventArguments

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.standards.model_meta import DictMeta
from himena.types import DropResult, WidgetDataModel
from himena.web._dialogs import exec_string_input_dialog
from himena.web._drag import DragSource, command_drag_model, set_drag_source
from himena_builtins._dict_commands import CMD_MERGE_TAB, CMD_SELECT_TAB
from himena_builtins.web.widgets.table import WebSpreadsheet

if TYPE_CHECKING:
    from himena.widgets import MainWindow, SubWindow


@dataclass(eq=False)
class Sheet:
    """A sheet (tab) of the Excel editor."""

    key: str
    tab: ui.tab
    panel: ui.tab_panel
    table: WebSpreadsheet
    # the last undo action when the book was saved, to tell if the sheet is modified
    saved_state: Any = None

    @property
    def name(self) -> str:
        return self.tab._props.get("label") or ""

    def set_name(self, name: str) -> None:
        self.tab._props["label"] = name
        self.tab.update()


class WebExcelEdit(ui.element):
    """Built-in Excel File Editor.

    ## Basic Usage

    This widget is used to view and edit Excel books (stack of spreadsheets). It works
    almost like a tabbed list of built-in spreadsheet for simple table types. Note that
    this widget is not designed for full replacement of Excel software. Rich text,
    formulas, and other advanced features are not supported.

    - Click "+" to add a new sheet.
    - Double-click a tab to rename the sheet. Right-click a tab for more options.
    - The text field in the control widget shows the value of the current cell. Edit it
      and press Enter to update the cell.

    ## Drag and Drop

    Dragging a tab with the middle button (or Ctrl + left button) provides a model of
    type `StandardType.TABLE` ("table"). Tables and Excel books can be dropped to this
    widget to add sheets.
    """

    __himena_widget_id__ = "builtins:WebExcelEdit"
    __himena_display_name__ = "Built-in Excel File Editor"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.classes("himena-excel")
        self._ui = himena_ui
        self._sheets: list[Sheet] = []
        self._counter = 0
        self._model_type = StandardType.EXCEL
        self._model_type_component = StandardType.TABLE
        self._extension_default: str | None = ".xlsx"
        self._is_editable = True
        self._is_modified = False
        with self:
            with ui.element("div").classes("himena-excel-tabbar"):
                self._tabs = ui.tabs(on_change=self._on_tab_changed)
                self._tabs.props(
                    "dense no-caps inline-label align=left breakpoint=0 outside-arrows "
                    "mobile-arrows active-color=primary indicator-color=primary"
                ).classes("himena-excel-tabs")
                self._add_btn = ui.button(
                    icon="add", on_click=self.add_new_tab, color=None
                )
                self._add_btn.props("flat dense round size=sm").tooltip("New sheet")
            self._panels = ui.tab_panels(self._tabs, animated=False)
            self._panels.classes("himena-excel-panels")
        self._control = WebExcelControl(self)

    # ------------------------------------------------------------------ sheets

    @property
    def sheets(self) -> list[Sheet]:
        return list(self._sheets)

    def sheet_names(self) -> list[str]:
        return [sheet.name for sheet in self._sheets]

    def current_index(self) -> int:
        """Index of the current sheet (-1 if there is no sheet)."""
        for i, sheet in enumerate(self._sheets):
            if sheet.key == self._tabs.value:
                return i
        return -1

    def current_sheet(self) -> Sheet | None:
        if (index := self.current_index()) < 0:
            return None
        return self._sheets[index]

    def set_current_index(self, index: int) -> None:
        if 0 <= index < len(self._sheets):
            self._tabs.set_value(self._sheets[index].key)
            self._control.update_for_sheet(self._sheets[index])

    def add_new_tab(self) -> Sheet:
        """Add a new empty sheet and make it current."""
        sheet = self._add_sheet(self._unique_name(f"Sheet-{len(self._sheets) + 1}"))
        sheet.table.update_model(WidgetDataModel(value=None, type=StandardType.TABLE))
        self._is_modified = True
        self.set_current_index(len(self._sheets) - 1)
        return sheet

    def rename_sheet(self, index: int, name: str) -> None:
        """Rename the sheet (the name must be unique)."""
        sheet = self._sheets[index]
        name = name.strip()
        if not name or name == sheet.name:
            return
        if name in self.sheet_names():
            raise ValueError(f"Sheet {name!r} already exists.")
        sheet.set_name(name)
        self._is_modified = True

    def remove_sheet(self, index: int) -> None:
        sheet = self._sheets[index]
        was_current = index == self.current_index()
        self._sheets.pop(index)
        self._control.remove_sheet(sheet)
        sheet.tab.delete()
        sheet.panel.delete()
        self._is_modified = True
        if was_current and self._sheets:
            self.set_current_index(min(index, len(self._sheets) - 1))
        elif not self._sheets:
            self._control.update_for_sheet(None)

    # ------------------------------------------------------------------ protocols

    @validate_protocol
    def update_model(self, model: WidgetDataModel) -> None:
        if not isinstance(value := model.value, Mapping):
            raise ValueError(f"Expected a dict, got {type(value)}")
        metadata = (
            model.metadata if isinstance(model.metadata, DictMeta) else DictMeta()
        )
        for index in reversed(range(len(self._sheets))):
            self.remove_sheet(index)
        for name, each in value.items():
            sheet = self._add_sheet(str(name))
            sheet.table.update_model(
                WidgetDataModel(
                    value=each,
                    type=self._model_type_component,
                    metadata=metadata.child_meta.get(name, None),
                )
            )
        if self._sheets:
            names = self.sheet_names()
            current = metadata.current_tab
            self.set_current_index(names.index(current) if current in names else 0)
        self._model_type = model.type
        self._extension_default = model.extension_default
        self.set_modified(False)

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        models = {sheet.name: sheet.table.to_model() for sheet in self._sheets}
        current = self.current_sheet()
        return WidgetDataModel(
            value={name: model.value for name, model in models.items()},
            type=self.model_type(),
            extension_default=self._extension_default,
            metadata=DictMeta(
                current_tab=current.name if current else None,
                child_meta={name: model.metadata for name, model in models.items()},
            ),
        )

    @validate_protocol
    def model_type(self) -> str:
        return self._model_type

    @validate_protocol
    def control_widget(self) -> WebExcelControl:
        return self._control

    @validate_protocol
    def is_modified(self) -> bool:
        if self._is_modified:
            return True
        return any(_undo_state(s.table) is not s.saved_state for s in self._sheets)

    @validate_protocol
    def set_modified(self, value: bool) -> None:
        self._is_modified = value
        if not value:
            for sheet in self._sheets:
                sheet.saved_state = _undo_state(sheet.table)

    @validate_protocol
    def is_editable(self) -> bool:
        return self._is_editable

    @validate_protocol
    def set_editable(self, value: bool) -> None:
        self._is_editable = value
        for sheet in self._sheets:
            sheet.table.set_editable(value)
        self._add_btn.set_enabled(value)

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 400, 300

    @validate_protocol
    def allowed_drop_types(self) -> list[str]:
        return [self._model_type, self._model_type_component]

    @validate_protocol
    def dropped_callback(self, model: WidgetDataModel) -> DropResult:
        return DropResult(
            delete_input=True,
            command_id=CMD_MERGE_TAB,
            with_params={"incoming": model},
        )

    # ------------------------------------------------------------------ private

    def _unique_name(self, name: str) -> str:
        names = set(self.sheet_names())
        base, num = name, 1
        while name in names:
            num += 1
            name = f"{base}-{num}"
        return name

    def _add_sheet(self, name: str) -> Sheet:
        self._counter += 1
        key = f"sheet-{self._counter}"
        with self._tabs:
            tab = ui.tab(key, label=name).classes("himena-excel-tab")
        with self._panels:
            with ui.tab_panel(key).classes("himena-excel-panel") as panel:
                table = WebSpreadsheet(self._ui)
        table.table.set_header(label_format="alpha")
        table.set_editable(self._is_editable)
        sheet = Sheet(key, tab, panel, table)
        self._sheets.append(sheet)
        with tab:
            with ui.context_menu():
                ui.menu_item("Rename Sheet", on_click=partial(self._ask_rename, sheet))
                ui.menu_item(
                    "Delete Sheet",
                    on_click=lambda: self.remove_sheet(self._sheets.index(sheet)),
                )
        tab.on("dblclick", partial(self._ask_rename, sheet))
        set_drag_source(tab, partial(self._drag_source, sheet))
        self._control.add_sheet(sheet)
        return sheet

    async def _ask_rename(self, sheet: Sheet) -> None:
        if not self._is_editable or sheet not in self._sheets:
            return
        with self:
            name, ok = await exec_string_input_dialog(
                "Rename Sheet", "New name", [("OK", True)], default=sheet.name
            )
        if not ok or sheet not in self._sheets:
            return
        try:
            self.rename_sheet(self._sheets.index(sheet), name)
        except ValueError as e:
            ui.notify(str(e), type="warning")

    def _window(self) -> SubWindow | None:
        if self._ui is None:
            return None
        for win in self._ui.iter_windows():
            if win.widget is self:
                return win
        return None

    def _drag_source(self, sheet: Sheet) -> DragSource | None:
        if (win := self._window()) is None or sheet not in self._sheets:
            return None
        model = command_drag_model(
            lambda: win if win.is_alive else None,
            CMD_SELECT_TAB,
            type=self._model_type_component,
            with_params={
                "index": self._sheets.index(sheet),
                "model_type": self._model_type_component,
            },
        )
        return DragSource(model=model, window=win)

    def _on_tab_changed(self, e: ValueChangeEventArguments) -> None:
        self._control.update_for_sheet(self.current_sheet())


class WebExcelControl(ui.element):
    """Control widget of the Excel editor.

    The value of the current cell and the controls of the current sheet are shown.
    """

    def __init__(self, excel: WebExcelEdit):
        super().__init__("div")
        self.classes("himena-control himena-excel-control")
        self._excel = excel
        self._current: Sheet | None = None
        with self:
            self._value_edit = ui.input(placeholder="Value of the current cell")
            self._value_edit.props("dense outlined").classes("himena-excel-value-edit")
            self._stack = ui.element("div").classes("himena-excel-control-stack")
        self._value_edit.on("keydown.enter", self.commit_value)
        self._value_edit.on("blur", self.commit_value)

    @property
    def value_edit(self) -> ui.input:
        return self._value_edit

    def add_sheet(self, sheet: Sheet) -> None:
        control = sheet.table.control_widget()
        control.move(self._stack)
        control.set_visibility(False)
        sheet.table.table.on_selection_change(partial(self._on_selection, sheet))

    def remove_sheet(self, sheet: Sheet) -> None:
        sheet.table.control_widget().delete()
        if self._current is sheet:
            self._current = None

    def update_for_sheet(self, sheet: Sheet | None) -> None:
        self._current = sheet
        for each in self._excel.sheets:
            each.table.control_widget().set_visibility(each is sheet)
        self._update_value()

    def commit_value(self) -> None:
        """Set the text of the value field to the current cell."""
        if (sheet := self._current) is None or not sheet.table.is_editable():
            return
        r, c = sheet.table.table.current_index
        text = self._value_edit.value or ""
        if text != _cell_text(sheet.table, r, c):
            sheet.table.edit_cell(r, c, text)

    def _on_selection(self, sheet: Sheet) -> None:
        if sheet is self._current:
            self._update_value()

    def _update_value(self) -> None:
        if (sheet := self._current) is None:
            self._value_edit.set_value("")
            return
        r, c = sheet.table.table.current_index
        self._value_edit.set_value(_cell_text(sheet.table, r, c))


def _cell_text(table: WebSpreadsheet, r: int, c: int) -> str:
    cells = table._get_cells(r, r + 1, c, c + 1)
    if cells and cells[0]:
        return str(cells[0][0])
    return ""


def _undo_state(table: WebSpreadsheet) -> Any:
    stack = table._undo_stack._stack_undo
    return stack[-1] if stack else None
