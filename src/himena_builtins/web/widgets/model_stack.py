"""Model stack widget of the web backend (a list of models of any types)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from nicegui import ui
from nicegui.element import Element
from nicegui.events import GenericEventArguments, ValueChangeEventArguments

from himena import io_utils
from himena.consts import StandardType
from himena.plugins import _checker, validate_protocol
from himena.types import DragDataModel, DropResult, Size, WidgetDataModel
from himena.web import _modal
from himena.web._dialogs import exec_string_input_dialog
from himena.web._drag import (
    DragSource,
    command_drag_model,
    set_drag_source,
    set_drop_handler,
)
from himena.widgets._wrapper import _split_interface_and_frontend
from himena.workflow import ProgrammaticMethod
from himena_builtins._model_stack_commands import (
    CMD_CHOOSE_ONE,
    CMD_SELECT_MODELS,
    exec_lazy_loading,
    named_models,
)

if TYPE_CHECKING:
    from himena.style import Theme
    from himena.widgets import MainWindow, SubWindow

_SIDE_WIDTH = 160  # initial width of the list (px)
# Keys handled by the list (others, such as the shortcuts, are passed to the app)
_JS_LIST_KEYS = (
    "(e) => { if (['ArrowUp', 'ArrowDown', 'Home', 'End', 'F2', 'Delete']"
    ".includes(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey) "
    "{ e.preventDefault(); e.stopPropagation(); emit(e.key); } }"
)


@dataclass(eq=False)
class StackItem:
    """An item of the model stack.

    An item is created from a model, and its widget is created when it is shown for
    the first time. An item of a lazy model ("lazy" item) holds the model to load the
    data, and its widget is discarded when another item is shown (unless modified).
    """

    name: str
    model: WidgetDataModel | None
    row: Element
    label: ui.label
    type_label: ui.label
    widget: Any = None  # interface of the widget (None if not created)
    front: Element | None = None  # the element of the widget (or of the error)
    control: Element | None = None  # the control widget of the widget
    error: str | None = None  # error in creating the widget

    @property
    def is_lazy(self) -> bool:
        return self.model is not None and self.model.type == StandardType.LAZY

    def is_modified(self) -> bool:
        return _is_modified(self.widget)

    def set_name(self, name: str) -> None:
        self.name = name
        self.label.set_text(name)
        self._update_tooltip()

    def set_type(self, model_type: str) -> None:
        self.type_label.set_text(model_type)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        type_ = self.type_label.text or "(not loaded yet)"
        self.row._props["title"] = f"Title: {self.name}\nType: {type_}"
        self.row.update()


class WebModelStack(ui.element):
    """A widget that contains a list of models.

    ## Basic Usage

    - This widget represents a list of models of any types. The widget registered for
      each model is created and displayed on the right side of this widget.
    - The control widget is updated according to the selected model.
    - Multiple model stacks can be nested.
    - Items can be either **eager** type or **lazy** type. An eager type item is already
      loaded into the memory. A lazy type item only holds how to load the data, and the
      data loading only happens when the item is clicked. If a model stack is created by
      reading a directory or a file group, its items are **always lazy items**.
    - Double-click an item (or press F2) to rename it. Right-click an item for more
      options. Arrow keys move the current item.
    - Ctrl + click (Cmd + click on macOS) or Shift + click to select multiple items.

    ## Drag and Drop

    - Items can be dragged out by the middle button (or Ctrl + left button).
      - If the dragged item is not selected, or only one item is selected, the model of
        the item is dragged.
      - If multiple items are selected, the list of their models is dragged, as a model
        of type `StandardType.MODELS` ("models").
    - If the content is lazy items, they will be loaded into memory. The dropped items
      are **always eager items**.
    - Windows and models dropped to this widget are added to the list. If the widget of
      the current item accepts what is dragged, it can be dropped to that widget.

    ## Notes

    - If a directory or a group of files are opened and displayed as a model stack, it
      looks very similar to a file explorer. However, the internal data is not the file
      system itself. Deleting the components does NOT delete the file itself.
    - A widget of a lazy item is discarded when another item is shown, unless its data
      is modified. The data is loaded again when the item is shown next time.
    """

    __himena_widget_id__ = "builtins:WebModelStack"
    __himena_display_name__ = "Built-in Model Stack"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.classes("himena-model-stack")
        self._ui = himena_ui
        self._items: list[StackItem] = []
        self._current: StackItem | None = None
        self._selected: list[StackItem] = []
        self._is_editable = True
        with self:
            self._splitter = ui.splitter(
                value=_SIDE_WIDTH,
                limits=(60, 600),
                on_change=self._on_splitter_moved,
            ).props("unit=px")
            self._splitter.classes("himena-model-stack-splitter")
            with self._splitter.before:
                with ui.element("div").classes("himena-model-stack-side"):
                    self._list = ui.element("div").classes("himena-model-stack-list")
                    with ui.element("div").classes("himena-model-stack-buttons"):
                        self._save_btn = _small_button(
                            "save",
                            "Save the current item to a file",
                            self._save_btn_clicked,
                        )
                        self._delete_btn = _small_button(
                            "delete",
                            "Delete the current item from this list (the original file "
                            "is not deleted)",
                            self._delete_btn_clicked,
                        )
            with self._splitter.after:
                self._content = ui.element("div").classes("himena-model-stack-content")
                with self._content:
                    self._hint = ui.label("").classes("himena-model-stack-hint")
        self._list._props["tabindex"] = "0"
        self._list.on("keydown", self._on_list_key, js_handler=_JS_LIST_KEYS)
        set_drop_handler(self._content, self._inner_accepts_drop, self._drop_to_inner)
        self._control = ui.element("div").classes(
            "himena-control himena-model-stack-control"
        )
        self._update_view()

    # ------------------------------------------------------------------ items

    @property
    def items(self) -> list[StackItem]:
        return list(self._items)

    def names(self) -> list[str]:
        return [item.name for item in self._items]

    def current_index(self) -> int:
        """Index of the current item (-1 if there is no item)."""
        if self._current is None:
            return -1
        return self._items.index(self._current)

    def selected_indices(self) -> list[int]:
        return sorted(self._items.index(item) for item in self._selected)

    def set_current_index(self, index: int) -> None:
        """Show the item at the index."""
        if not 0 <= index < len(self._items):
            raise IndexError(f"Index {index} out of range.")
        item = self._items[index]
        self._selected = [item]
        self._set_current(item)

    def add_model(self, model: WidgetDataModel, name: str | None = None) -> StackItem:
        """Add a model (lazy or not) to the end of the list."""
        if name is None:
            name = model.title or "Untitled"
        with self._list:
            with ui.element("div").classes("himena-model-stack-item") as row:
                label = ui.label(name).classes("himena-model-stack-name")
                type_label = ui.label("").classes("himena-model-stack-type")
        item = StackItem(name, model, row, label, type_label)
        if not item.is_lazy:
            item.set_type(model.type)
        else:
            item.set_type("")
        self._items.append(item)
        row.on(
            "click",
            partial(self._on_row_clicked, item),
            args=["ctrlKey", "metaKey", "shiftKey"],
        )
        row.on("dblclick", partial(self._ask_rename, item))
        with row:
            with ui.context_menu():
                ui.menu_item("Rename ...", on_click=partial(self._ask_rename, item))
                ui.menu_item("Save ...", on_click=partial(self._save_item, item))
                ui.menu_item("Delete", on_click=partial(self._delete_item, item))
        set_drag_source(row, partial(self._drag_source, item))
        self._update_view()
        return item

    def rename_item(self, index: int, name: str) -> None:
        if name := name.strip():
            self._items[index].set_name(name)

    def remove_item(self, index: int) -> None:
        """Remove the item at the index (without asking to save)."""
        item = self._items.pop(index)
        if item in self._selected:
            self._selected.remove(item)
        self._discard_widget(item)
        item.row.delete()
        if item is self._current:
            self._current = None
            if self._items:
                self.set_current_index(min(index, len(self._items) - 1))
        self._update_view()

    def _clear(self) -> None:
        self._current = None
        self._selected.clear()
        for item in self._items:
            self._discard_widget(item)
            item.row.delete()
        self._items.clear()
        self._update_view()

    def model_at(self, index: int) -> WidgetDataModel:
        """The model of the item (lazy items are loaded)."""
        item = self._items[index]
        if item.widget is not None:
            model = item.widget.to_model()
        elif item.is_lazy:
            model = exec_lazy_loading(item.model)
        elif item.model is not None:
            model = item.model.model_copy()
        else:
            raise ValueError(f"Item {item.name!r} is not available ({item.error}).")
        model.title = item.name
        return model

    def current_widget(self) -> Any | None:
        """The interface of the widget of the current item."""
        return None if self._current is None else self._current.widget

    # ------------------------------------------------------------------ protocols

    @validate_protocol
    def update_model(self, model: WidgetDataModel):
        name_model_list = named_models(model.value)
        self._clear()
        for name, each in name_model_list:
            self.add_model(each, name)
        if self._items:
            self.set_current_index(0)

    @validate_protocol
    def to_model(self) -> WidgetDataModel:
        return WidgetDataModel(
            value=[self.model_at(i) for i in range(len(self._items))],
            type=self.model_type(),
            extension_default=".zip",
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.MODELS

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 480, 380

    @validate_protocol
    def control_widget(self) -> Element:
        return self._control

    @validate_protocol
    def is_editable(self) -> bool:
        return self._is_editable

    @validate_protocol
    def set_editable(self, editable: bool) -> None:
        self._is_editable = editable
        self._delete_btn.set_enabled(editable)

    @validate_protocol
    def dropped_callback(self, model: WidgetDataModel) -> None:
        item = self.add_model(model)
        self._selected = [item]
        self._set_current(item)

    @validate_protocol
    def widget_resized_callback(self, size_old: Size, size_new: Size) -> None:
        if (widget := self.current_widget()) is None:
            return
        side = self._side_width()
        _old = size_old.with_width(max(size_old.width - side, 10))
        _new = size_new.with_width(max(size_new.width - side, 10))
        _checker.call_widget_resized_callback(widget, _old, _new)

    @validate_protocol
    def theme_changed_callback(self, theme: Theme) -> None:
        for item in self._items:
            if item.widget is not None:
                _checker.call_theme_changed_callback(item.widget, theme)

    # ------------------------------------------------------------------ private

    def _set_current(self, item: StackItem) -> None:
        prev = self._current
        self._current = item
        if prev is not None and prev is not item and prev.is_lazy:
            if not prev.is_modified():
                self._discard_widget(prev)  # load again next time
        if item.front is None:
            self._create_widget(item)
        self._update_view()

    def _create_widget(self, item: StackItem) -> None:
        try:
            if self._ui is None:
                raise ValueError("The model stack is not in a main window.")
            if item.model is None:
                raise ValueError("No model.")
            model = item.model
            if item.is_lazy:
                model = exec_lazy_loading(model)
            with self._content:
                widget = self._ui._pick_widget(model)
            interf, front = _split_interface_and_frontend(widget)
            if not isinstance(front, Element):
                raise TypeError(f"{type(front).__name__} is not a NiceGUI element.")
        except Exception as e:
            item.error = f"{type(e).__name__}: {e}"
            with self._content:
                item.front = ui.label(f"Failed to open {item.name!r}.\n{item.error}")
            item.front.classes("himena-model-stack-error")
            return
        front.move(self._content)
        front.classes(add="himena-model-stack-widget")
        if hasattr(interf, "control_widget"):
            control = interf.control_widget()
        else:
            with self._control:
                control = ui.element("div")
        control.move(self._control)
        item.widget, item.front, item.control = interf, front, control
        item.error = None
        item.set_type(model.type)
        if not item.is_lazy:
            item.model = None  # the widget has the data now
        _checker.call_widget_added_callback(interf)
        _checker.call_theme_changed_callback(interf, self._ui.theme)

    def _discard_widget(self, item: StackItem) -> None:
        """Delete the widget of the item (the data of an eager item is lost)."""
        for element in (item.front, item.control):
            if element is not None and not element.is_deleted:
                element.delete()
        item.widget = item.front = item.control = None

    def _update_view(self) -> None:
        """Update the visibility of the widgets and the appearance of the list."""
        current = self._current
        for item in self._items:
            is_current = item is current
            if item.front is not None:
                item.front.set_visibility(is_current)
            if item.control is not None:
                item.control.set_visibility(is_current)
            _set_class(item.row, "himena-model-stack-current", is_current)
            _set_class(item.row, "himena-model-stack-selected", item in self._selected)
        if not self._items:
            self._hint.set_text("No items. Drop windows here to add them.")
        elif current is None:
            self._hint.set_text("Select an item.")
        self._hint.set_visibility(current is None)
        has_current = current is not None
        self._save_btn.set_enabled(has_current)
        self._delete_btn.set_enabled(has_current and self._is_editable)

    def _side_width(self) -> int:
        try:
            return int(self._splitter.value or _SIDE_WIDTH)
        except (TypeError, ValueError):
            return _SIDE_WIDTH

    def _on_splitter_moved(self, e: ValueChangeEventArguments) -> None:
        if (widget := self.current_widget()) is None or (win := self._window()) is None:
            return
        width, height = win.rect.size()
        size_new = Size(max(width - self._side_width(), 10), height)
        old_side = e.previous_value or _SIDE_WIDTH
        size_old = Size(max(width - int(old_side), 10), height)
        _checker.call_widget_resized_callback(widget, size_old, size_new)

    def _on_row_clicked(self, item: StackItem, e: GenericEventArguments) -> None:
        if item not in self._items:
            return
        args = e.args if isinstance(e.args, dict) else {}
        if (args.get("ctrlKey") or args.get("metaKey")) and self._current is not None:
            # toggle the selection (the current item is always selected)
            if item in self._selected and item is not self._current:
                self._selected.remove(item)
            elif item not in self._selected:
                self._selected.append(item)
            self._update_view()
        elif args.get("shiftKey") and self._current is not None:
            i0, i1 = sorted([self.current_index(), self._items.index(item)])
            self._selected = self._items[i0 : i1 + 1]
            self._update_view()
        else:
            self._selected = [item]
            self._set_current(item)

    def _on_list_key(self, e: GenericEventArguments) -> Any:
        if not self._items:
            return None
        key = e.args
        index = self.current_index()
        if key == "ArrowUp":
            self.set_current_index(max(index - 1, 0))
        elif key == "ArrowDown":
            self.set_current_index(min(index + 1, len(self._items) - 1))
        elif key == "Home":
            self.set_current_index(0)
        elif key == "End":
            self.set_current_index(len(self._items) - 1)
        elif key == "F2" and self._current is not None:
            return self._ask_rename(self._current)
        elif key == "Delete" and self._current is not None:
            return self._delete_item(self._current)
        return None

    async def _ask_rename(self, item: StackItem) -> None:
        if not self._is_editable or item not in self._items:
            return
        with self:
            name, ok = await exec_string_input_dialog(
                "Rename Item", "New name", [("OK", True)], default=item.name
            )
        if ok and item in self._items:
            self.rename_item(self._items.index(item), name)

    async def _save_btn_clicked(self) -> None:
        if self._current is not None:
            await self._save_item(self._current)

    async def _delete_btn_clicked(self) -> None:
        if self._current is not None:
            await self._delete_item(self._current)

    async def _save_item(self, item: StackItem) -> None:
        await self._run_as_command(partial(self._save_item_sync, item))

    def _save_item_sync(self, item: StackItem) -> bool:
        """Ask the path and save the model of the item (False if canceled)."""
        if self._ui is None or item not in self._items:
            return False
        model = self.model_at(self._items.index(item))
        filename = Path(item.name).name
        if model.extension_default and not Path(filename).suffix:
            filename += model.extension_default
        path = self._ui.exec_file_dialog(
            "w",
            extension_default=model.extension_default,
            allowed_extensions=model.extensions,
            caption="Save model to ...",
            start_path=filename or None,
        )
        if path is None:
            return False
        io_utils.write(model, path)
        if item.widget is not None and hasattr(item.widget, "set_modified"):
            item.widget.set_modified(False)
        return True

    async def _delete_item(self, item: StackItem) -> None:
        if not self._is_editable or item not in self._items:
            return
        await self._run_as_command(partial(self._delete_item_sync, item))

    def _delete_item_sync(self, item: StackItem) -> None:
        if item not in self._items:
            return
        if item.is_modified() and self._ui is not None:
            answer = self._ui.exec_choose_one_dialog(
                title="Deleting item",
                message=f"{item.name!r} has been modified. Do you want to save it?",
                choices=[("Yes", "Yes"), ("No", "No"), ("Cancel", "Cancel")],
            )
            if answer is None or answer == "Cancel":
                return
            if answer == "Yes" and not self._save_item_sync(item):
                return
        if item in self._items:
            self.remove_item(self._items.index(item))

    async def _run_as_command(self, func: Callable[[], Any]) -> None:
        """Run the function as a command is (in a worker, with dialogs allowed)."""
        backend = getattr(self._ui, "_backend_main_window", None)
        if backend is None or not hasattr(backend, "_call_reporting_errors"):
            func()
            return
        await _modal.run_with_dialogs(lambda: backend._call_reporting_errors(func))

    def _window(self) -> SubWindow | None:
        if self._ui is None:
            return None
        for win in self._ui.iter_windows():
            if win.widget is self:
                return win
        return None

    def _drag_source(self, item: StackItem) -> DragSource | None:
        if (win := self._window()) is None or item not in self._items:
            return None
        if item in self._selected and len(self._selected) > 1:
            model = command_drag_model(
                lambda: win if win.is_alive else None,
                CMD_SELECT_MODELS,
                type=StandardType.MODELS,
                with_params={"index": self.selected_indices()},
            )
        else:
            model_type = None if item.is_lazy else item.type_label.text or None
            model = command_drag_model(
                lambda: win if win.is_alive else None,
                CMD_CHOOSE_ONE,
                type=model_type,
                with_params={"index": self._items.index(item)},
            )
        return DragSource(model=model, window=win)

    def _inner_accepts_drop(self, source: DragSource) -> bool:
        widget = self.current_widget()
        if widget is None or source.model is None:
            return False
        if source.window is not None and source.window is self._window():
            return False
        return _widget_accepts(source.model, widget)

    def _drop_to_inner(self, source: DragSource) -> None:
        """Drop to the widget of the current item."""
        if (widget := self.current_widget()) is None or self._ui is None:
            return
        drop_result = widget.dropped_callback(source.data_model())
        if drop_result is None:
            drop_result = DropResult()
        if command_id := drop_result.command_id:
            model: WidgetDataModel = widget.to_model()
            model.workflow = ProgrammaticMethod().construct_workflow()
            out = self._ui.exec_action(
                command_id,
                with_params=drop_result.with_params,
                model_context=model,
                process_model_output=False,
            )
            widget.update_model(out)
        if source.is_window and drop_result.delete_input and source.window is not None:
            source.window._close_me(self._ui)


def _small_button(icon: str, tooltip: str, on_click: Callable[[], Any]) -> ui.button:
    btn = ui.button(icon=icon, on_click=on_click, color=None)
    btn.props(f'flat dense size=sm title="{tooltip}"').classes("himena-control-button")
    return btn


def _set_class(element: Element, name: str, on: bool) -> None:
    if on:
        element.classes(add=name)
    else:
        element.classes(remove=name)


def _is_modified(widget: Any) -> bool:
    return hasattr(widget, "is_modified") and bool(widget.is_modified())


def _widget_accepts(model: DragDataModel, widget: Any) -> bool:
    return hasattr(widget, "dropped_callback") and model.widget_accepts_me(widget)
