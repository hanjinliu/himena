"""Drag and drop of windows and models in the web backend.

As in the Qt backend, windows (by their title bars) and some items of widgets (e.g. the
sheets of an Excel book) are dragged by the middle button or Ctrl + left button. They
can be dropped to

- a tab of the tab bar (the window is moved there, or the model is added there),
- the tab bar outside the tabs (to a new tab),
- other windows that accept the model (`dropped_callback` of the widget),
- the fields of windows or models of parametric widgets, or
- the empty space of the current tab (models only).

The visual part is done in the browser (`components/himena_drag.js`). When a drag
starts, the server marks the elements that accept the dragged item (those with a drop
handler, see `set_drop_handler`), and the browser reports the target when the item is
dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any, Callable
import weakref

from nicegui.element import Element
from nicegui.events import GenericEventArguments

from himena.types import DragDataModel, WidgetDataModel, WindowRect
from himena.web import _modal

if TYPE_CHECKING:
    from nicegui import Client
    from himena.web._main_window import WebMainWindow
    from himena.widgets import SubWindow

_LOGGER = logging.getLogger(__name__)

ACCEPT_CLASS = "himena-drop-accept"

# Start dragging the element by the middle button or Ctrl + left button. The label is
# the text of the element (e.g. the name of a tab).
_JS_DRAG_SOURCE = (
    "(e) => { const d = window.himenaDrag; if (!d || !d.isDragButton(e)) return; "
    "d.startDrag(e, (e.currentTarget.innerText || '').trim(), "
    "() => emit({t: 'start'}), (target) => emit({t: 'drop', target})); }"
)
# No auto-scrolling by the middle button
_JS_NO_AUTOSCROLL = "(e) => { if (e.button === 1) e.preventDefault(); }"


@dataclass
class DragSource:
    """What is being dragged.

    Attributes
    ----------
    model : DragDataModel or None
        The model to be dropped. None if the dragged window does not support models.
    window : SubWindow or None
        The window that the item is dragged from (the window itself if `is_window`).
    is_window : bool
        True if the window itself is dragged.
    """

    model: DragDataModel | None
    window: SubWindow | None = None
    is_window: bool = False

    @classmethod
    def from_window(cls, win: SubWindow) -> DragSource:
        model = None
        if win.supports_to_model:
            try:
                model_type = win.model_type()
            except Exception:
                model_type = None
            model = DragDataModel(getter=win.to_model, type=model_type)
        return cls(model=model, window=win, is_window=True)

    @property
    def type(self) -> str | None:
        """The type of the model (None if unknown)."""
        return None if self.model is None else self.model.type

    def data_model(self) -> WidgetDataModel:
        if self.model is None:
            raise ValueError("The dragged window does not have a data model.")
        return self.model.data_model()


@dataclass
class DropHandler:
    accepts: Callable[[DragSource], bool]
    drop: Callable[[DragSource], Any]


def set_drop_handler(
    element: Element,
    accepts: Callable[[DragSource], bool],
    drop: Callable[[DragSource], Any],
) -> None:
    """Make the element a drop target.

    `accepts(source)` tells whether the dragged item can be dropped to the element, and
    `drop(source)` is called when it is dropped. `drop` is called as a command is, so it
    can open dialogs.
    """
    element._himena_drop_handler = DropHandler(accepts, drop)


def get_drop_handler(element: Element | None) -> DropHandler | None:
    return getattr(element, "_himena_drop_handler", None)


def set_drag_source(
    element: Element,
    get_source: Callable[[], DragSource | None],
) -> None:
    """Make the element draggable by the middle button or Ctrl + left button.

    `get_source()` is called when the drag starts and returns what is dragged (None to
    drag nothing).
    """

    async def _on_event(e: GenericEventArguments) -> None:
        args = e.args if isinstance(e.args, dict) else {}
        if (manager := drag_manager_for(element.client)) is None:
            return
        if args.get("t") == "start":
            if (source := get_source()) is not None:
                manager.start(source)
        elif args.get("t") == "drop":
            await manager.drop(args.get("target"))

    element.on("pointerdown", _on_event, js_handler=_JS_DRAG_SOURCE)
    element.on("mousedown", js_handler=_JS_NO_AUTOSCROLL)


def command_drag_model(
    window: Callable[[], SubWindow | None],
    command_id: str,
    type: str | None = None,
    with_params: dict[str, Any] | None = None,
) -> DragDataModel:
    """A model given by executing a command on the window (as `drag_command` of Qt).

    The command is executed when the model is dropped, so that the workflow of the
    output is recorded.
    """

    def _getter() -> WidgetDataModel:
        if (win := window()) is None:
            raise ValueError("The source window of the drag no longer exists.")
        main = win._main_window()._himena_main_window
        model = win.to_model() if win.supports_to_model else None
        out = main.exec_action(
            command_id,
            window_context=win,
            model_context=model,
            with_params=with_params,
            process_model_output=False,
        )
        if not isinstance(out, WidgetDataModel):
            raise ValueError(f"Command {command_id!r} did not return a model.")
        return out

    return DragDataModel(getter=_getter, type=type)


class DragManager:
    """The state of the drag in a web main window."""

    def __init__(self, backend: WebMainWindow) -> None:
        self._backend_ref = weakref.ref(backend)
        self._source: DragSource | None = None
        self._marked: list[Element] = []
        _MANAGERS[backend._client.id] = self

    @property
    def source(self) -> DragSource | None:
        """The item being dragged (None if not dragging)."""
        return self._source

    def start(self, source: DragSource) -> None:
        """Start dragging and mark the elements that accept the source."""
        self.clear()
        if (backend := self._backend_ref()) is None:
            return
        self._source = source
        for element in list(backend._client.elements.values()):
            if element.is_deleted or (handler := get_drop_handler(element)) is None:
                continue
            if _safe_accepts(handler, source):
                element.classes(add=ACCEPT_CLASS)
                self._marked.append(element)

    def clear(self) -> None:
        """Finish dragging (without dropping)."""
        for element in self._marked:
            if not element.is_deleted:
                element.classes(remove=ACCEPT_CLASS)
        self._marked.clear()
        self._source = None

    async def drop(self, target: Any) -> None:
        """Drop the item to the target reported by the browser."""
        source = self._source
        self.clear()
        if source is None or (backend := self._backend_ref()) is None:
            return
        func = self._drop_func(backend, source, target)
        if func is None:
            return
        await _modal.run_with_dialogs(lambda: backend._call_reporting_errors(func))

    def unregister(self) -> None:
        if (backend := self._backend_ref()) is not None:
            _MANAGERS.pop(backend._client.id, None)

    def _drop_func(
        self,
        backend: WebMainWindow,
        source: DragSource,
        target: Any,
    ) -> Callable[[], Any] | None:
        if not isinstance(target, dict):
            return None
        main = backend._himena_main_window
        kind = target.get("kind")
        if kind == "element":
            element = backend._client.elements.get(_as_int(target.get("id")))
            handler = get_drop_handler(element)
            if handler is not None and _safe_accepts(handler, source):
                return lambda: handler.drop(source)
        elif kind == "tab":
            index = _as_int(target.get("index"))
            if index is None or not (0 <= index < len(main.tabs)):
                return None
            if source.is_window:
                return lambda: main.move_window(source.window, index)
            if source.model is not None:
                return lambda: main.tabs[index].add_data_model(source.data_model())
        elif kind == "newtab":
            if source.is_window:
                return lambda: main.move_window(source.window, -1)
            if source.model is not None:
                return lambda: main.add_tab().add_data_model(source.data_model())
        elif kind == "area":
            # a window dropped in its own tab does not move
            x, y = _as_int(target.get("x")), _as_int(target.get("y"))
            if source.is_window or source.model is None or x is None or y is None:
                return None

            def _add_at_cursor():
                model = source.data_model().use_subwindow(
                    lambda size: _center_title_bar_on(size, x, y)
                )
                tab = main.tabs.current() or main.add_tab()
                tab.add_data_model(model)

            return _add_at_cursor
        return None


_MANAGERS: weakref.WeakValueDictionary[str, DragManager] = weakref.WeakValueDictionary()


def drag_manager_for(client: Client) -> DragManager | None:
    """The drag manager of the main window of the client."""
    return _MANAGERS.get(client.id)


def _safe_accepts(handler: DropHandler, source: DragSource) -> bool:
    try:
        return bool(handler.accepts(source))
    except Exception:
        _LOGGER.debug("Error in checking the drop target", exc_info=True)
        return False


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _center_title_bar_on(size, x: int, y: int) -> WindowRect:
    width, height = size
    return WindowRect(x - width // 2, max(y - 6, 0), width, height)
