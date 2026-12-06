"""The web (NiceGUI) implementation of the himena backend main window."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import asdict
from functools import partial
import inspect
import logging
from pathlib import Path
import traceback
from typing import TYPE_CHECKING, Any, Callable, Hashable, Iterator, Literal, TypeVar
import warnings

from nicegui import ui
from nicegui.element import Element
from nicegui.slot import Slot
from psygnal import EmitLoopError

from himena._app_model import _formatter
from himena._app_model.utils import collect_commands
from himena.consts import MenuId
from himena.exceptions import Cancelled
from himena.plugins import AppActionRegistry, _checker
from himena.types import (
    BackendInstructions,
    ChooseOneString,
    ClipboardDataModel,
    DockArea,
    DockAreaString,
    Size,
    WidgetClassTuple,
    WindowRect,
    WindowState,
)
from himena.utils.app import iter_root_menu_ids
from himena.widgets import BackendMainWindow
from himena.widgets._wrapper import WidgetWrapper, _split_interface_and_frontend
from himena.consts import ParametricWidgetProtocolNames as PWPN
from himena.web import _modal, _server
from himena.web._dialogs import (
    dialog_title_row,
    exec_string_input_dialog,
    exec_widget_dialog,
)
from himena.web._drag import DragManager, DragSource, set_drop_handler
from himena.web._elements import (
    ChordState,
    CommandPalette,
    MenuBar,
    SizeObserver,
    StartupPage,
    SubWindowFrame,
    TabArea,
    TabBar,
    ToolBar,
)
from himena.web._file_dialog import exec_file_dialog
from himena.web._parametric import WebParametricWidget
from himena.web.magicgui import _app as _mgui_app
from himena.web._menus import MenuTree, js_key_text, keymap_for_app, _safe_eval
from himena.web.registry import list_widget_class

if TYPE_CHECKING:
    from concurrent.futures import Future
    from himena._app_model import HimenaApplication
    from himena.style import Theme
    from himena.widgets import MainWindow
    from himena.widgets._wrapper import ParametricWindow, SubWindow

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")

_STYLE_PATH = Path(__file__).parent / "style.css"
TITLE_BAR_HEIGHT = 23
MINIMIZED_WIDTH = 180
_DEFAULT_AREA_SIZE = (800, 600)
_DEFAULT_PANEL_SIZE = {"left": 280, "right": 360, "top": 200, "bottom": 240}
_DRAG_WINDOW_TIP = "`Ctrl+LeftButton` or `MiddleButton` to drag the window"
_DIALOG_OUTSIDE_COMMAND_MESSAGE = (
    "In the web backend, dialogs that wait for the user can only be opened from "
    "commands (menus, toolbar buttons and keyboard shortcuts) and the callbacks of "
    "buttons."
)


class _WebSubWindow:
    """Backend state of a sub-window."""

    def __init__(self, widget: Element, tab: _WebTab, frame: SubWindowFrame, title):
        self.widget = widget
        self.tab = tab
        self.frame = frame
        self.title = title
        self.state = WindowState.NORMAL
        self.rect = WindowRect(0, 0, 400, 300)
        self.last_normal_rect = self.rect

    def wrapper(self) -> SubWindow | None:
        return getattr(self.widget, "_himena_widget", None)


class _WebTab:
    """Backend state of a tab."""

    def __init__(self, title: str, area: TabArea, hint: Element, key: int):
        self.title = title
        self.area = area
        self.hint = hint
        self.key = key
        self.windows: list[_WebSubWindow] = []
        self.current: int | None = None
        self.single_window = False

    def index_of(self, sub: _WebSubWindow) -> int:
        for i, each in enumerate(self.windows):
            if each is sub:
                return i
        raise ValueError(f"{sub!r} not found in the tab.")


class _WebDock:
    """Backend state of a dock widget."""

    def __init__(self, widget: Element, content: Element, title: str, panel):
        self.widget = widget
        self.content = content
        self.title = title
        self.panel: _SidePanel = panel
        self.visible = True


class _SidePanel:
    """A side panel that contains dock widgets as tabs.

    Unlike the Qt dock widgets, the panels are fixed to the edges of the main window
    (like the developer tools of a web browser). They can only be resized.
    """

    def __init__(
        self,
        area: str,
        splitter: ui.splitter,
        on_close: Callable[[_WebDock], None],
    ):
        self.area = area
        self.splitter = splitter
        self.docks: list[_WebDock] = []
        self.current: _WebDock | None = None
        self._size = _DEFAULT_PANEL_SIZE[area]
        self._on_close = on_close
        self._collapsed = False
        slot = splitter.after if area in ("right", "bottom") else splitter.before
        with slot:
            with ui.element("div").classes("himena-side-panel") as self.root:
                self.header = ui.element("div").classes("himena-side-panel-header")
                self.body = ui.element("div").classes("himena-side-panel-body")
        splitter.on_value_change(self._on_value_change)
        self._set_collapsed(True)

    def add(self, widget: Element, title: str) -> _WebDock:
        with self.body:
            content = ui.element("div").classes("himena-dock-content")
        widget.move(content)
        dock = _WebDock(widget, content, title, self)
        self.docks.append(dock)
        self.current = dock
        self.refresh()
        return dock

    def remove(self, dock: _WebDock) -> None:
        self.docks.remove(dock)
        if self.current is dock:
            self.current = None
        dock.content.delete()
        self.refresh()

    def visible_docks(self) -> list[_WebDock]:
        return [dock for dock in self.docks if dock.visible]

    def refresh(self) -> None:
        visible = self.visible_docks()
        if self.current not in visible:
            self.current = visible[-1] if visible else None
        self.header.clear()
        with self.header:
            for dock in visible:
                self._make_header_tab(dock)
        for dock in self.docks:
            dock.content.set_visibility(dock is self.current)
        self._set_collapsed(len(visible) == 0)

    def _make_header_tab(self, dock: _WebDock):
        cls = "himena-side-panel-tab"
        if dock is self.current:
            cls += " himena-active"
        with ui.element("div").classes(cls) as tab:
            ui.label(dock.title)
            close = ui.label("✕").classes("himena-side-panel-close")
            close.tooltip("Close")
        tab.on("click", lambda: self._select(dock))
        close.on("click.stop", lambda: self._on_close(dock))

    def _select(self, dock: _WebDock):
        if self.current is not dock:
            self.current = dock
            self.refresh()

    def _set_collapsed(self, collapsed: bool):
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        if collapsed:
            self.splitter.classes(add="himena-collapsed")
            self.splitter.props("disable")
            self.splitter.value = 0
        else:
            self.splitter.classes(remove="himena-collapsed")
            self.splitter.props(remove="disable")
            self.splitter.value = self._size

    def _on_value_change(self, e):
        if not self._collapsed and e.value:
            self._size = int(e.value)


class WebMainWindow(BackendMainWindow[Element]):
    """The NiceGUI implementation of the himena main window."""

    _himena_main_window: MainWindow[Element]
    __himena_app_backend__ = "web"

    def __init__(self, app: HimenaApplication, backend: str):
        from himena.app import get_event_loop_handler

        self._model_app = app
        self._event_loop_handler: _server.WebEventLoopHandler = get_event_loop_handler(
            backend=backend,
            app_name=app.name,
            host=app.attributes.get("web_host", _server.DEFAULT_HOST),
            port=app.attributes.get("web_port", _server.DEFAULT_PORT),
        )
        self._path = _next_page_path()
        self._client = _server.create_persistent_client(self._path)
        self._tabs: list[_WebTab] = []
        self._current_tab: int | None = None
        self._next_tab_key = 0
        self._z_counter = 0
        self._area_size_cache = _DEFAULT_AREA_SIZE
        self._viewport_size = (1000, 720)
        self._subwindows: dict[int, _WebSubWindow] = {}
        self._docks: dict[int, _WebDock] = {}
        self._controls: dict[int, Element] = {}
        self._clipboard = ClipboardDataModel()
        self._status_token = 0
        # status token of the tip of the pending chord (-1 if not shown)
        self._chord_status_token = -1
        self._menu_tree = MenuTree(app)
        self._toolbar_tree = MenuTree(app)
        self._corner_tree = MenuTree(app)
        self._startup_tree = MenuTree(app)
        # popup menus of the sub-window buttons (only one is open at a time)
        self._popup_tree = MenuTree(app)
        self._popup_id = 0
        # called with the key of the chosen item (None if dismissed)
        self._palette_callback: Callable[[int | None], Any] | None = None
        self._keymap = keymap_for_app(app)
        self._is_closed = False
        self._last_dialog_widget: Element | None = None
        self._drag_manager = DragManager(self)
        # magicgui widgets are created with the NiceGUI backend while this is open
        _mgui_app.activate()
        with self._client:
            self._build_layout()
        # Elements created outside of NiceGUI event handlers (e.g. in the script that
        # creates the main window before starting the server) go to the staging area.
        self._enter_staging_for_non_task_context()
        app.menus.menus_changed.connect(self._on_menus_changed)
        self._client.on_exception(self._on_error)

    # ------------------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------------------

    def _build_layout(self):
        ui.add_css(_STYLE_PATH.read_text(encoding="utf-8"))
        self._theme_style = ui.element("style")
        self._dark_mode = ui.dark_mode(False)
        # Quasar colors used by the NiceGUI elements in widgets (buttons etc.)
        self._quasar_colors = ui.colors()
        with SizeObserver(self._on_viewport_resized).classes("himena-root") as root:
            self._root = root
            with ui.element("div").classes("himena-menubar-row"):
                self._menubar = MenuBar()
                self._corner_toolbar = ToolBar()
            with ui.element("div").classes("himena-toolbar-row"):
                self._toolbar = ToolBar()
                self._control_stack = ui.element("div").classes("himena-control-stack")
            with ui.element("div").classes("himena-body"):
                self._build_dock_layout()
            with ui.element("div").classes("himena-statusbar"):
                self._status_label = ui.label("").classes("himena-status-tip")
                self._job_row = ui.element("div").classes("himena-job-row")
            self._notification_area = ui.element("div").classes(
                "himena-notification-area"
            )
            self._command_palette = CommandPalette()
            # widgets live here until they are added to the main window
            self._staging = ui.element("div").classes("hidden")
            self._dialog_host = ui.element("div")

        self._menubar.on_command(self._on_menubar_command)
        self._menubar.on_shortcut(self._on_shortcut)
        self._menubar.on_chord(self._on_chord)
        self._toolbar.on_command(self._on_toolbar_command)
        self._corner_toolbar.on_command(self._on_corner_command)
        self._startup_page.on_command(self._on_startup_command)
        self._command_palette.on("execute", lambda e: self._on_palette_closed(e.args))
        self._command_palette.on("hidden", lambda: self._on_palette_closed(None))
        self._tabbar.on("select", lambda e: self._on_tab_selected(int(e.args)))
        self._tabbar.on("close", lambda e: self._on_tab_close_requested(int(e.args)))
        self._tabbar.on("rename", lambda e: self._on_tab_renamed(*e.args))
        self._tabbar.on("add", lambda: self._on_tab_add_requested())
        self._rebuild_menus()

    def _build_dock_layout(self):
        def _splitter(horizontal: bool, reverse: bool) -> ui.splitter:
            sp = ui.splitter(
                horizontal=horizontal, reverse=reverse, limits=(0, 4000), value=0
            )
            return sp.props("unit=px").classes("himena-splitter")

        sp_left = _splitter(False, False)
        with sp_left.after:
            sp_right = _splitter(False, True)
            with sp_right.before:
                sp_top = _splitter(True, False)
                with sp_top.after:
                    sp_bottom = _splitter(True, True)
                    with sp_bottom.before:
                        self._build_center()
        on_close = self._on_dock_close_requested
        self._panels = {
            "left": _SidePanel("left", sp_left, on_close),
            "right": _SidePanel("right", sp_right, on_close),
            "top": _SidePanel("top", sp_top, on_close),
            "bottom": _SidePanel("bottom", sp_bottom, on_close),
        }

    def _build_center(self):
        with ui.element("div").classes("himena-center"):
            self._tabbar = TabBar()
            # same as the Qt backend, the tab bar is hidden while no tab is opened
            self._tabbar.set_visibility(False)
            with ui.element("div").classes("himena-tab-stack") as stack:
                self._tab_stack = stack
                self._startup_page = StartupPage(
                    "himena", f"Profile: {self._model_app.name}"
                )

    def _enter_staging_for_non_task_context(self):
        """Make the staging area the default slot outside of NiceGUI tasks."""
        slot = self._staging.default_slot
        stack = Slot.stacks.setdefault(0, [])
        stack.append(slot)

    def _exit_staging_for_non_task_context(self):
        stack = Slot.stacks.get(0, [])
        slot = self._staging.default_slot
        if slot in stack:
            stack.remove(slot)

    @contextmanager
    def _in_staging(self) -> Iterator[None]:
        """Context in which the new elements are created in the staging area."""
        with self._client, self._staging:
            yield

    def _call_in_gui_thread(self, func: Callable[..., Any], *args) -> None:
        def _run():
            if self._is_closed:
                return
            with self._staging:
                func(*args)

        _server.call_in_gui_thread(_run, client=self._client)

    # ------------------------------------------------------------------------------
    # Menus and commands
    # ------------------------------------------------------------------------------

    def _rebuild_menus(self):
        for tree in (
            self._menu_tree,
            self._toolbar_tree,
            self._corner_tree,
            self._popup_tree,
            self._startup_tree,
        ):
            tree.refresh_shortcuts()
        self._menubar.set_menus(self._menu_tree.build_menubar(_menubar_roots(self)))
        self._toolbar.set_items(self._toolbar_tree.build_flat(MenuId.TOOLBAR))
        self._corner_toolbar.set_items(self._corner_tree.build_flat(MenuId.CORNER))
        self._startup_page.set_sections(self._startup_tree.build_startup())
        self._keymap = keymap_for_app(self._model_app)
        self._menubar.set_keymap(sorted(self._keymap.keys()))
        self._update_context()

    def _on_menus_changed(self, changed_ids: set[str]):
        self._call_in_gui_thread(self._rebuild_menus)

    async def _on_menubar_command(self, key: int):
        if command_id := self._menu_tree.command_id(key):
            await self._exec_command(command_id)

    async def _on_toolbar_command(self, key: int):
        if command_id := self._toolbar_tree.command_id(key):
            await self._exec_command(command_id)

    async def _on_corner_command(self, key: int):
        if command_id := self._corner_tree.command_id(key):
            await self._exec_command(command_id)

    async def _on_startup_command(self, key: int):
        if command_id := self._startup_tree.command_id(key):
            await self._exec_command(command_id)

    async def _on_shortcut(self, key: str):
        """Run the command of the keys (e.g. "Ctrl+KeyO" or "Ctrl+KeyK Ctrl+KeyO")."""
        self._clear_chord_status()
        ctx = self._context_dict()
        for command_id, when in self._keymap.get(key, []):
            if when is not None and not _safe_eval(when, ctx):
                continue
            action = self._model_app.registered_actions.get(command_id)
            if (
                action is not None
                and action.enablement is not None
                and not _safe_eval(action.enablement, ctx)
            ):
                continue
            return await self._exec_command(command_id)

    def _on_chord(self, keys: str, state: ChordState) -> None:
        """Show the state of the chord being typed (e.g. "Ctrl+KeyK") in the status bar."""
        self._clear_chord_status()
        if state == "pending":
            self._set_status_tip_impl(
                f"({js_key_text(keys)}) was pressed. Waiting for the next key of the "
                "chord ...",
                0.0,
            )
            self._chord_status_token = self._status_token
        elif state == "unmatched":
            self._set_status_tip_impl(
                f"The key combination ({js_key_text(keys)}) is not a command.", 3.0
            )

    def _clear_chord_status(self) -> None:
        """Clear the tip of the pending chord, unless another tip replaced it."""
        if self._chord_status_token == self._status_token:
            self._status_label.text = ""
        self._chord_status_token = -1

    async def _exec_command(self, command_id: str) -> None:
        # Run in a worker so that the command can wait for dialogs (see `_modal`).
        await _modal.run_with_dialogs(lambda: self._exec_command_sync(command_id))

    def _exec_command_sync(self, command_id: str) -> None:
        self._call_reporting_errors(
            lambda: self._model_app.commands.execute_command(command_id).result()
        )

    def _call_reporting_errors(self, func: Callable[[], Any]) -> None:
        """Call the function in the staging context and show errors if any."""
        with self._in_staging():
            try:
                func()
            except Cancelled:
                pass
            except Exception as e:
                self._on_error(e)

    def _context_dict(self) -> dict[str, Any]:
        main = getattr(self, "_himena_main_window", None)
        if main is None:
            return {}
        ctx = main._ctx_keys
        ctx._update(main)
        return ctx.dict()

    def _update_context(self) -> None:
        if getattr(self, "_himena_main_window", None) is None or self._is_closed:
            return
        ctx = self._context_dict()
        self._menubar.set_state(self._menu_tree.evaluate(ctx))
        self._toolbar.set_state(self._toolbar_tree.evaluate(ctx))
        self._corner_toolbar.set_state(self._corner_tree.evaluate(ctx))
        self._startup_page.set_state(self._startup_tree.evaluate(ctx))

    def _rebuild_for_runtime(self, new_menus: list[str]) -> None:
        self._call_in_gui_thread(self._rebuild_menus)

    # ------------------------------------------------------------------------------
    # Main window
    # ------------------------------------------------------------------------------

    @property
    def url(self) -> str:
        """URL of the page of this main window."""
        handler = self._event_loop_handler
        return f"http://{handler._web_host}:{handler._web_port}{self._path}"

    def _update_widget_theme(self, theme: Theme):
        variables = "; ".join(
            f"--himena-{name.replace('_', '-')}: {value}"
            for name, value in asdict(theme).items()
            if name != "name"
        )
        self._theme_style._text = f":root {{ {variables}; }}"
        self._theme_style.update()
        is_dark = not theme.is_light_background()
        self._dark_mode.value = is_dark
        self._quasar_colors._props["primary"] = theme.base_color
        self._quasar_colors._props["dark"] = theme.background
        self._quasar_colors._props["dark-page"] = theme.background
        self._quasar_colors.update()
        self._client.page.dark = is_dark

    def _main_window_rect(self) -> WindowRect:
        return WindowRect(0, 0, *self._viewport_size)

    def _set_main_window_rect(self, rect: WindowRect) -> None:
        # The size of the browser window cannot be changed from the server.
        self._viewport_size = (rect.width, rect.height)

    def _on_viewport_resized(self, width: int, height: int):
        self._viewport_size = (width, height)

    def show(self, run: bool = False) -> None:
        handler = self._event_loop_handler
        handler._page_path = self._path
        if self._status_label.text == "":
            self._try_show_default_status_tip()
        if run:
            handler.run_app()

    def _try_show_default_status_tip(self) -> None:
        if tip := AppActionRegistry.instance().pick_a_tip():
            self._set_status_tip(f"Tip: {tip.short} │ {tip.long}", 8.0)

    def _exit_main_window(self, confirm: bool = False) -> None:
        if self._is_closed:
            return
        self._is_closed = True
        self._model_app.menus.menus_changed.disconnect(self._on_menus_changed)
        self._drag_manager.unregister()
        self._exit_staging_for_non_task_context()
        _mgui_app.deactivate()
        _release_page_path(self._path)
        if not self._client.is_deleted:
            self._client.delete()
        if _server.gui_loop() is not None and not _OPEN_PAGE_PATHS:
            from nicegui import app

            app.shutdown()

    def _list_widget_class(
        self,
        type: str,
    ) -> tuple[list[WidgetClassTuple], type[Element]]:
        return list_widget_class(self._model_app.name, type)

    def _connect_main_window_signals(self, main_window: MainWindow[Element]):
        """Nothing to do; the events call the main window methods directly."""

    # ------------------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------------------

    def add_tab(self, title: str) -> None:
        key = self._next_tab_key
        self._next_tab_key += 1
        with self._client, self._tab_stack:
            area = TabArea(self._on_area_resized).classes("himena-tab-area")
            with area:
                with ui.element("div").classes("himena-empty-hint") as hint:
                    ui.label("No window in this tab.")
        area.set_visibility(False)
        self._tabs.append(_WebTab(title, area, hint, key))
        self._set_startup_page_visible(False)
        self._refresh_tabbar()

    def _current_tab_index(self) -> int | None:
        return self._current_tab

    def _set_current_tab_index(self, i_tab: int | None) -> None:
        if i_tab is None or not (0 <= i_tab < len(self._tabs)):
            return
        changed = i_tab != self._current_tab
        self._current_tab = i_tab
        if self._is_closed:
            return
        for i, tab in enumerate(self._tabs):
            tab.area.set_visibility(i == i_tab)
        self._refresh_tabbar()
        if changed and (main := getattr(self, "_himena_main_window", None)):
            main._tab_activated(i_tab)
            main._window_activated()

    def _tab_hash(self, i_tab: int) -> Hashable:
        return self._tabs[i_tab]

    def _tab_hash_for_window(self, widget: Element) -> Hashable:
        return self._sub_for(widget).tab

    def _num_tabs(self) -> int:
        return len(self._tabs)

    def _tab_title(self, i_tab: int) -> str:
        return self._tabs[i_tab].title

    def _set_tab_title(self, i_tab: int, title: str) -> None:
        self._tabs[i_tab].title = title
        self._refresh_tabbar()

    def _del_tab_at(self, i_tab: int) -> None:
        tab = self._tabs.pop(i_tab)
        for sub in tab.windows:
            self._subwindows.pop(id(sub.widget), None)
        if self._is_closed:
            # all the elements were already deleted with the client
            self._current_tab = len(self._tabs) - 1 if self._tabs else None
            return
        tab.area.delete()
        if self._current_tab is not None:
            if self._current_tab > i_tab or self._current_tab >= len(self._tabs):
                self._current_tab -= 1
        if not self._tabs:
            self._current_tab = None
            self._set_startup_page_visible(True)
            self._refresh_tabbar()
            self._update_control_widget(None)
            self._try_show_default_status_tip()
            return
        current = self._current_tab
        self._current_tab = None  # force updating
        self._set_current_tab_index(max(current, 0))

    def _set_startup_page_visible(self, visible: bool) -> None:
        """Show the startup page instead of the tabs (when no tab is opened)."""
        self._startup_page.set_visibility(visible)
        self._tabbar.set_visibility(not visible)

    def _mark_tab_as_single_window_mode(self, i_tab: int) -> None:
        tab = self._tabs[i_tab]
        tab.single_window = True
        tab.area.classes(add="himena-single-window")
        for sub in tab.windows:
            sub.frame.set_titlebar_visible(False)

    def _refresh_tabbar(self):
        tabs = [{"k": tab.key, "title": tab.title} for tab in self._tabs]
        current = -1 if self._current_tab is None else self._current_tab
        self._tabbar.set_tabs(tabs, current)

    def _on_tab_selected(self, i_tab: int):
        with self._in_staging():
            self._set_current_tab_index(i_tab)

    async def _on_tab_close_requested(self, i_tab: int):
        main = self._himena_main_window
        if not (0 <= i_tab < len(main.tabs)):
            return
        tab = main.tabs[i_tab]
        unsaved = [win.title for win in tab if win._need_ask_save_before_close()]
        if unsaved:
            titles = ", ".join(repr(t) for t in unsaved)
            if not await self._ask_discard(f"Discard unsaved changes in {titles}?"):
                return
        if tab.is_alive:
            with self._in_staging():
                del main.tabs[main.tabs.index(tab)]

    def _on_tab_renamed(self, i_tab: int, title: str):
        main = self._himena_main_window
        if 0 <= i_tab < len(main.tabs):
            main.tabs[i_tab].name = title

    def _on_tab_add_requested(self):
        with self._in_staging():
            self._himena_main_window.add_tab()

    def _on_area_resized(self, width: int, height: int):
        self._area_size_cache = (width, height)
        if (main := getattr(self, "_himena_main_window", None)) is None:
            return
        with self._in_staging():
            main._main_window_resized(Size(width, height))

    def _area_size(self) -> tuple[int, int]:
        return self._area_size_cache

    # ------------------------------------------------------------------------------
    # Sub-windows
    # ------------------------------------------------------------------------------

    def _sub_for(self, widget: Element) -> _WebSubWindow:
        if sub := self._subwindows.get(id(widget)):
            return sub
        raise ValueError(f"{widget!r} is not a sub-window of this main window.")

    def add_widget(self, widget: Element, i_tab: int, title: str) -> _WebSubWindow:
        _assert_element(widget, "add a widget")
        tab = self._tabs[i_tab]
        with self._client, tab.area:
            frame = SubWindowFrame(title)
        widget.move(frame)
        sub = _WebSubWindow(widget, tab, frame, title)
        self._subwindows[id(widget)] = sub
        tab.windows.append(sub)
        tab.hint.set_visibility(False)
        if tab.single_window:
            frame.set_titlebar_visible(False)
        frame.set_rect(sub.rect)
        self._set_active_window(tab, len(tab.windows) - 1)
        return sub

    def _connect_window_events(
        self, wrapper: SubWindow[Element], backend: _WebSubWindow
    ):
        frame = backend.frame
        frame.on("activate", lambda: self._on_window_activate_requested(backend))
        frame.on("rect", lambda e: self._on_window_rect_requested(backend, e.args))
        frame.on("state", lambda e: self._on_window_state_requested(backend, e.args))
        frame.on("close", lambda: self._on_window_close_requested(backend))
        frame.on("rename", lambda e: self._on_window_rename_requested(backend, e.args))
        frame.on("popup", lambda e: self._on_window_popup_requested(backend, e.args))
        frame.on("popupcommand", lambda e: self._on_popup_command(*e.args))
        frame.on("dragstart", lambda: self._on_window_drag_started(backend))
        frame.on("dragdrop", lambda e: self._drag_manager.drop(e.args))
        frame.on("hover", lambda: self._on_title_bar_hovered(backend))
        set_drop_handler(
            frame,
            partial(self._window_accepts_drop, backend),
            partial(self._drop_to_window, backend),
        )
        frame.set_model_menu_visible(_model_type_of(wrapper) is not None)

    def _on_window_activate_requested(self, sub: _WebSubWindow):
        if sub.tab not in self._tabs:
            return
        with self._in_staging():
            self._set_current_sub_window_index(
                self._tabs.index(sub.tab), sub.tab.index_of(sub)
            )

    def _on_window_rect_requested(self, sub: _WebSubWindow, rect):
        if wrapper := sub.wrapper():
            with self._in_staging():
                wrapper.rect = WindowRect.from_tuple(*rect)

    def _on_window_state_requested(self, sub: _WebSubWindow, state: str):
        if wrapper := sub.wrapper():
            with self._in_staging():
                wrapper._set_state(WindowState(state))

    async def _on_window_close_requested(self, sub: _WebSubWindow):
        wrapper = sub.wrapper()
        if wrapper is None or not wrapper.is_alive:
            return
        if wrapper._need_ask_save_before_close():
            if not await self._ask_discard(
                f"{wrapper.title!r} has unsaved changes. Close without saving?"
            ):
                return
        if wrapper.is_alive:
            with self._in_staging():
                wrapper._close_me(self._himena_main_window, confirm=False)

    def _on_window_drag_started(self, sub: _WebSubWindow):
        if (wrapper := sub.wrapper()) is not None and wrapper.is_alive:
            self._drag_manager.start(DragSource.from_window(wrapper))

    def _on_title_bar_hovered(self, sub: _WebSubWindow):
        if not sub.tab.single_window and self._drag_manager.source is None:
            self._set_status_tip_impl(_DRAG_WINDOW_TIP, 3.0)

    def _window_accepts_drop(self, sub: _WebSubWindow, source: DragSource) -> bool:
        wrapper = sub.wrapper()
        if wrapper is None or not wrapper.is_alive or wrapper is source.window:
            return False
        if source.model is None:
            return False
        return wrapper._is_drop_accepted(source.model)

    def _drop_to_window(self, sub: _WebSubWindow, source: DragSource) -> None:
        if (wrapper := sub.wrapper()) is None or source.model is None:
            return
        # the source window is closed if needed only when the window itself is dropped
        src_window = source.window if source.is_window else None
        wrapper._process_drop_event(source.model, src_window)

    def _on_window_rename_requested(self, sub: _WebSubWindow, title: str):
        if wrapper := sub.wrapper():
            wrapper.title = title

    def _on_window_popup_requested(self, sub: _WebSubWindow, kind: str):
        """Build the popup menu of a title bar button and open it."""
        wrapper = sub.wrapper()
        if wrapper is None or not wrapper.is_alive:
            return
        ctx = self._context_dict()
        tree = self._popup_tree
        if kind == "window":
            items = tree.build_menu(MenuId.WINDOW)
        elif kind == "model":
            if model_type := _model_type_of(wrapper):
                items = tree.build_model_menu(model_type, ctx)
            else:
                items = []
        elif kind == "hint":
            items = tree.build_callbacks(self._iter_action_hints(wrapper))
            if not items:
                items = tree.build_placeholder("No action hints available")
        else:
            return
        if not items:
            items = tree.build_placeholder("No menu items available")
        self._popup_id += 1
        sub.frame.show_popup(kind, items, tree.evaluate(ctx), self._popup_id)

    def _iter_action_hints(self, wrapper: SubWindow):
        """Iterate over (title, tooltip, executor) of the action hints of the window."""
        if (model_type := _model_type_of(wrapper)) is None:
            return
        if (last_step := wrapper._widget_workflow.last()) is None:
            return
        ui = self._himena_main_window
        for attr, executor in ui.action_hint_registry.iter_executors(
            ui, model_type, last_step
        ):
            yield attr.title, attr.tooltip, executor

    async def _on_popup_command(self, popup_id: int, key: int):
        if popup_id != self._popup_id:
            return  # a command of an outdated popup
        if command_id := self._popup_tree.command_id(key):
            await self._exec_command(command_id)
        elif callback := self._popup_tree.callback(key):
            await _modal.run_with_dialogs(lambda: self._call_reporting_errors(callback))

    def _current_sub_window_index(self, i_tab: int) -> int | None:
        tab = self._tabs[i_tab]
        if tab.current is None or not tab.windows:
            return None
        return min(tab.current, len(tab.windows) - 1)

    def _set_current_sub_window_index(self, i_tab: int, i_window: int | None) -> None:
        tab = self._tabs[i_tab]
        self._set_active_window(tab, i_window)
        if main := getattr(self, "_himena_main_window", None):
            main._window_activated()

    def _set_active_window(self, tab: _WebTab, i_window: int | None) -> None:
        tab.current = i_window
        for i, sub in enumerate(tab.windows):
            if i == i_window:
                self._z_counter += 1
                sub.frame.set_active(True, self._z_counter)
            else:
                sub.frame.set_active(False)

    def _window_state(self, widget: Element) -> WindowState:
        return self._sub_for(widget).state

    def _set_window_state(
        self,
        widget: Element,
        state: WindowState,
        inst: BackendInstructions,
    ) -> None:
        sub = self._sub_for(widget)
        state = WindowState(state)
        if sub.state is state:
            return
        if sub.state is WindowState.NORMAL:
            sub.last_normal_rect = sub.rect
        area_w, area_h = self._area_size()
        if state is WindowState.MIN:
            n_min = sum(1 for s in sub.tab.windows if s.state is WindowState.MIN)
            top = max(area_h - (n_min + 1) * TITLE_BAR_HEIGHT, 0)
            rect = WindowRect(0, top, MINIMIZED_WIDTH, TITLE_BAR_HEIGHT)
        elif state in (WindowState.MAX, WindowState.FULL):
            rect = WindowRect(0, 0, area_w, area_h)
        else:
            rect = sub.last_normal_rect
        sub.state = state
        sub.frame.set_state(state.value)
        self._update_rect(sub, rect)

    def _window_title(self, widget: Element) -> str:
        return self._sub_for(widget).title

    def _set_window_title(self, widget: Element, title: str) -> None:
        sub = self._sub_for(widget)
        sub.title = title
        sub.frame.set_title(title)

    def _window_rect(self, widget: Element) -> WindowRect:
        return self._sub_for(widget).rect

    def _set_window_rect(
        self,
        widget: Element,
        rect: WindowRect,
        inst: BackendInstructions,
    ) -> None:
        sub = self._sub_for(widget)
        if sub.state is WindowState.NORMAL:
            sub.last_normal_rect = rect
        self._update_rect(sub, rect)

    def _update_rect(self, sub: _WebSubWindow, rect: WindowRect) -> None:
        old = sub.rect
        sub.rect = rect
        sub.frame.set_rect(rect)
        if old.size() != rect.size() and sub.state is not WindowState.MIN:
            if wrapper := sub.wrapper():
                _checker.call_widget_resized_callback(
                    wrapper.widget, old.size(), rect.size()
                )

    def _get_widget_list(self, i_tab: int) -> list[tuple[str, Element]]:
        return [(sub.title, sub.widget) for sub in self._tabs[i_tab].windows]

    def _del_widget_at(self, i_tab: int, i_window: int, delete: bool = True) -> None:
        tab = self._tabs[i_tab]
        sub = tab.windows.pop(i_window)
        self._subwindows.pop(id(sub.widget), None)
        if self._is_closed:
            tab.current = None
            return
        if not delete:
            # keep the widget alive in the staging area
            sub.widget.move(self._staging)
        sub.frame.delete()
        tab.hint.set_visibility(len(tab.windows) == 0)
        if tab.windows:
            self._set_active_window(tab, len(tab.windows) - 1)
        else:
            tab.current = None
        if i_tab == self._current_tab:
            if main := getattr(self, "_himena_main_window", None):
                main._window_activated()

    def _rename_window_at(self, i_tab: int, i_window: int) -> None:
        self._tabs[i_tab].windows[i_window].frame.start_rename()

    def set_widget_as_preview(self, subwindow: SubWindow, is_preview: bool) -> None:
        front = subwindow._split_interface_and_frontend()[1]
        self._sub_for(front).frame.set_preview(is_preview)

    def _move_focus_to(self, widget: Element) -> None:
        """Not implemented; the browser manages the focus."""

    # ------------------------------------------------------------------------------
    # Control widgets
    # ------------------------------------------------------------------------------

    def _set_control_widget(self, widget: Element, control: Element | None) -> None:
        if control is None:
            return
        if not isinstance(control, Element):
            warnings.warn(
                f"`control_widget()` of widget class {type(widget)} did not return a "
                f"NiceGUI element (got {type(control)}).",
                UserWarning,
                stacklevel=2,
            )
            return
        control.move(self._control_stack)
        control.set_visibility(False)
        self._controls[id(widget)] = control

    def _update_control_widget(self, current: Any | None) -> None:
        if self._is_closed:
            return
        key = None
        if current is not None:
            key = id(_split_interface_and_frontend(current)[1])
        for widget_id, control in self._controls.items():
            control.set_visibility(widget_id == key)

    def _remove_control_widget(self, widget: Element, delete: bool = True) -> None:
        if (control := self._controls.pop(id(widget), None)) and not self._is_closed:
            if delete:
                control.delete()
            else:
                control.move(self._staging)

    # ------------------------------------------------------------------------------
    # Dock widgets (side panels)
    # ------------------------------------------------------------------------------

    def add_dock_widget(
        self,
        widget: Element,
        title: str | None,
        area: DockAreaString | DockArea | None = DockArea.RIGHT,
        allowed_areas: list[DockAreaString | DockArea] | None = None,
    ) -> _WebDock:
        _assert_element(widget, "add a dock widget")
        if area is None:
            area = DockArea.RIGHT
        panel = self._panels[DockArea(area).value]
        with self._client:
            dock = panel.add(widget, title or type(widget).__name__)
        self._docks[id(widget)] = dock
        self._update_context()
        return dock

    def _dock_for(self, widget: Element) -> _WebDock:
        if dock := self._docks.get(id(widget)):
            return dock
        raise ValueError(f"{widget!r} is not a dock widget of this main window.")

    def _dock_widget_visible(self, widget: Element) -> bool:
        return self._dock_for(widget).visible

    def _set_dock_widget_visible(self, widget: Element, visible: bool) -> None:
        dock = self._dock_for(widget)
        dock.visible = visible
        if visible:
            dock.panel.current = dock
        with self._client:
            dock.panel.refresh()
        self._update_context()

    def _dock_widget_title(self, widget: Element) -> str:
        return self._dock_for(widget).title

    def _set_dock_widget_title(self, widget: Element, title: str) -> None:
        dock = self._dock_for(widget)
        dock.title = title
        with self._client:
            dock.panel.refresh()

    def _del_dock_widget(self, widget: Element) -> None:
        dock = self._docks.pop(id(widget), None)
        if dock is not None and not self._is_closed:
            with self._client:
                dock.panel.remove(dock)
        self._update_context()

    def _on_dock_close_requested(self, dock: _WebDock):
        main = self._himena_main_window
        for i, wrapper in main.dock_widgets.enumerate():
            if wrapper._frontend_widget() is dock.widget:
                with self._in_staging():
                    del main.dock_widgets[i]
                return

    # ------------------------------------------------------------------------------
    # Status bar, notifications and jobs (can be called from any thread)
    # ------------------------------------------------------------------------------

    def _set_status_tip(self, tip: str, duration: float) -> None:
        self._call_in_gui_thread(self._set_status_tip_impl, tip, duration)

    def _set_status_tip_impl(self, tip: str, duration: float) -> None:
        self._status_label.text = tip
        self._status_token += 1
        token = self._status_token
        if (loop := _server.gui_loop()) is not None and duration > 0:

            def _clear():
                if token == self._status_token and not self._is_closed:
                    self._status_label.text = ""

            loop.call_later(duration, _clear)

    def _show_notification(
        self,
        text: str,
        duration: float,
        title: str,
        callbacks: dict[str, Callable[[], None]],
    ) -> None:
        self._call_in_gui_thread(
            self._show_notification_impl, text, duration, title, callbacks, ""
        )

    def _show_notification_impl(
        self,
        text: str,
        duration: float,
        title: str,
        callbacks: dict[str, Callable[[], Any]],
        kind: str = "",
    ) -> None:
        with self._client, self._notification_area:
            card = ui.card().classes(f"himena-notification {kind}".strip())
            with card:
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.label(title).classes("himena-notification-title")
                    ui.button(icon="close", on_click=card.delete, color=None).props(
                        "flat dense round size=xs"
                    )
                ui.label(text).classes("himena-notification-text")
                if callbacks:
                    with ui.row().classes("gap-1"):
                        for name, cb in callbacks.items():
                            ui.button(name, on_click=_run_and_close(cb, card)).props(
                                "flat dense no-caps size=sm"
                            )
                if duration > 0:
                    ui.timer(
                        duration,
                        lambda: card.delete() if not card.is_deleted else None,
                        once=True,
                    )
        # keep at most 5 notifications
        children = list(self._notification_area)
        for old in children[:-5]:
            old.delete()

    def _show_tooltip(self, text: str, duration: float, behavior: str) -> None:
        self._set_status_tip(text, duration)

    def _on_error(self, exc: Exception) -> None:
        # errors in the callbacks of signals are wrapped by psygnal
        while isinstance(exc, EmitLoopError) and isinstance(exc.__cause__, Exception):
            exc = exc.__cause__
        if isinstance(exc, Cancelled):
            return
        _LOGGER.error(
            "Error in the web main window",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self._call_in_gui_thread(
            self._show_notification_impl,
            f"{type(exc).__name__}: {exc}",
            8.0,
            "Error",
            {"Details": lambda: self._show_text_dialog("Traceback", tb, code=True)},
            "himena-error",
        )

    def _show_text_dialog(self, title: str, text: str, code: bool = False) -> None:
        with self._client, self._dialog_host:
            with ui.dialog() as dialog, ui.card().classes("himena-dialog-card"):
                dialog_title_row(title, dialog.close)
                if code:
                    ui.code(text, language="text").classes("w-full").style(
                        "max-height: 60vh; overflow: auto"
                    )
                else:
                    ui.label(text).style("white-space: pre-wrap")
                ui.button("Close", on_click=dialog.close).props("flat")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _add_job_progress(self, future: Future, desc: str, total: int = 0) -> None:
        self._call_in_gui_thread(self._add_job_progress_impl, future, desc)

    def _add_job_progress_impl(self, future: Future, desc: str) -> None:
        with self._client, self._job_row:
            with ui.element("div").classes("himena-job") as job:
                ui.spinner(size="xs")
                ui.label(desc)

        def _remove(_):
            self._call_in_gui_thread(lambda: None if job.is_deleted else job.delete())

        future.add_done_callback(_remove)

    def _process_future_done_callback(
        self,
        cb: Callable[[Future], None],
        cb_errored: Callable[[Exception], None],
        **kwargs,
    ) -> Callable[[Future], None]:
        def _impl(future: Future):
            if future.cancelled():
                return
            if (exc := future.exception()) is not None:
                self._on_error(exc)
                cb_errored(exc)
            else:
                cb(future, **kwargs)

        def _func(future: Future):
            self._call_in_gui_thread(_impl, future)

        return _func

    # ------------------------------------------------------------------------------
    # Popups and dialogs
    # ------------------------------------------------------------------------------

    def _add_popup(self, widget, title: str, win: WidgetWrapper | None):
        interf, front = _split_interface_and_frontend(widget)
        _assert_element(front, "show a popup")
        _checker.call_theme_changed_callback(interf, self._himena_main_window.theme)
        with self._client, self._dialog_host:
            with (
                ui.dialog() as dialog,
                ui.card().style(
                    "width: 60vw; height: 60vh; max-width: 90vw; padding: 8px"
                ) as card,
            ):
                with ui.row().classes("w-full items-center no-wrap"):
                    ui.label(title).classes("text-bold").style("flex: 1")
                    ui.button(icon="close", on_click=dialog.close, color=None).props(
                        "flat dense round size=sm"
                    )
        front.move(card)
        front.style("flex: 1 1 auto; min-height: 0; width: 100%")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _add_whats_this(
        self,
        text: str,
        style: Literal["plain", "markdown", "html"],
        title: str = "",
    ):
        with self._client, self._dialog_host:
            with ui.dialog() as dialog, ui.card().style("max-width: 70vw"):
                if title:
                    ui.label(title).classes("text-bold")
                if style == "markdown":
                    ui.markdown(text)
                elif style == "html":
                    ui.html(text, sanitize=True)
                else:
                    ui.label(text).style("white-space: pre-wrap")
                ui.button("Close", on_click=dialog.close).props("flat")
        dialog.on("hide", dialog.delete)
        dialog.open()

    async def _ask_discard(self, message: str) -> bool:
        """Ask the user whether to discard changes (non-blocking)."""
        with self._client, self._dialog_host:
            with ui.dialog() as dialog, ui.card():
                ui.label(message)
                with ui.row().classes("w-full justify-end gap-1"):
                    ui.button(
                        "Close without saving", on_click=lambda: dialog.submit(True)
                    ).props("flat no-caps color=negative")
                    ui.button("Cancel", on_click=lambda: dialog.submit(False)).props(
                        "flat no-caps"
                    )
        result = await dialog
        dialog.delete()
        return bool(result)

    def _wait_for_dialog(self, show: Callable[[], Any]) -> Any:
        """Show a dialog from a command and wait for the result."""
        if not _modal.can_wait_for_dialog():
            raise NotImplementedError(_DIALOG_OUTSIDE_COMMAND_MESSAGE)
        return _modal.wait_for_dialog(show)

    def _open_file_dialog(
        self,
        mode,
        extension_default=None,
        allowed_extensions=None,
        caption=None,
        start_path=None,
    ):
        async def _show():
            with self._client, self._dialog_host:
                return await exec_file_dialog(
                    mode,
                    caption=caption,
                    start_path=start_path,
                    allowed_extensions=allowed_extensions,
                    extension_default=extension_default,
                )

        return self._wait_for_dialog(_show)

    def _request_choice_dialog(
        self,
        title: str,
        message: str,
        choices: list[tuple[str, _T]],
        how: ChooseOneString = "buttons",
    ) -> _T | None:
        async def _show():
            if how == "palette":
                index = await self._palette_choice(title, message, choices)
            else:
                with self._client, self._dialog_host:
                    index = await _choice_dialog(title, message, choices, how)
            return None if index is None else choices[index][1]

        return self._wait_for_dialog(_show)

    def _request_user_string_input_dialog(
        self,
        title: str,
        message: str,
        choices: list[tuple[str, _T]],
        default: str = "",
    ) -> tuple[str, _T | None]:
        async def _show():
            with self._client, self._dialog_host:
                return await exec_string_input_dialog(title, message, choices, default)

        return self._wait_for_dialog(_show)

    def _add_widget_to_dialog(
        self,
        widget: Element,
        title: str,
        message: str = "",
    ) -> bool:
        _, front = _split_interface_and_frontend(widget)
        _assert_element(front, "show a dialog")
        # The values of the widget are read after the dialog is closed. Delete the
        # widget of the last dialog instead (same as the Qt backend).
        if (last := self._last_dialog_widget) is not None and not last.is_deleted:
            last.delete()
        self._last_dialog_widget = front

        async def _show():
            with self._client, self._dialog_host:
                return await exec_widget_dialog(front, title, message)

        return self._wait_for_dialog(_show)

    def _show_command_palette(self, kind: str) -> None:
        self._call_in_gui_thread(self._show_command_palette_impl, kind)

    def _show_command_palette_impl(self, kind: str) -> None:
        if (spec := _PALETTE_SPECS.get(kind)) is None:  # pragma: no cover
            raise NotImplementedError(kind)
        menu_id, exclude, formatter, placeholder = spec
        app = self._model_app
        try:
            menu_items = app.menus.get_menu(menu_id or app.menus.COMMAND_PALETTE_ID)
        except KeyError:
            menu_items = []
        commands = list(
            {cmd.id: cmd for cmd in collect_commands(app, menu_items, exclude)}.values()
        )
        ctx = self._context_dict()
        items = [
            [
                i,
                formatter(cmd),
                cmd.tooltip or "",
                int(cmd.enablement is None or _safe_eval(cmd.enablement, ctx)),
            ]
            for i, cmd in enumerate(commands)
        ]

        def _on_chosen(index: int | None):
            if index is not None:
                return self._exec_command(commands[index].id)

        self._open_palette(items, placeholder, _on_chosen)

    def _open_palette(
        self,
        items: list[list[Any]],
        placeholder: str,
        callback: Callable[[int | None], Any],
        title: str = "",
        message: str = "",
    ) -> None:
        """Open the command palette.

        `callback` is called with the chosen key, or None if the palette is closed
        without choosing. It may return an awaitable, which is awaited.
        """
        if (old := self._palette_callback) is not None:
            self._palette_callback = None
            old(None)
        self._palette_callback = callback
        self._command_palette.show(items, placeholder, title=title, message=message)

    async def _on_palette_closed(self, key: int | None):
        if (callback := self._palette_callback) is None:
            return
        self._palette_callback = None
        result = callback(None if key is None else int(key))
        if inspect.isawaitable(result):
            await result

    async def _palette_choice(
        self, title: str, message: str, choices: list[tuple[str, Any]]
    ) -> int | None:
        """Let the user choose one of the choices in the command palette."""
        future: asyncio.Future[int | None] = asyncio.get_running_loop().create_future()

        def _on_chosen(index: int | None):
            if not future.done():
                future.set_result(index)

        items = [[i, str(label), "", 1] for i, (label, _) in enumerate(choices)]
        self._open_palette(items, "Choose one ...", _on_chosen, title, message)
        return await future

    # ------------------------------------------------------------------------------
    # Parametric widgets
    # ------------------------------------------------------------------------------

    def _process_parametric_widget(self, widget: Any) -> WebParametricWidget:
        with self._in_staging():
            return WebParametricWidget(widget)

    def _connect_parametric_widget_events(
        self,
        wrapper: ParametricWindow[WebParametricWidget],
        widget: WebParametricWidget,
    ) -> None:
        # Run in a worker as commands do, so that the callback can wait for dialogs.
        widget.on_run(
            lambda: _modal.run_with_dialogs(
                lambda: self._call_reporting_errors(wrapper._emit_btn_clicked)
            )
        )
        widget.on_param_changed(
            lambda: self._call_reporting_errors(wrapper._emit_param_changed)
        )

    def _signature_to_widget(
        self,
        sig: inspect.Signature,
        show_parameter_labels: bool = True,
        preview: bool = False,
    ):
        from magicgui.signature import MagicSignature
        from himena.web.magicgui import (
            ToggleSwitch,
            get_type_map,
            translate_signature,
            use_nicegui_app,
        )

        with self._in_staging(), use_nicegui_app():
            container = MagicSignature.from_signature(
                translate_signature(sig)
            ).to_container(type_map=get_type_map(), labels=show_parameter_labels)
            container.margins = (0, 0, 0, 0)
            setattr(container, PWPN.GET_PARAMS, container.asdict)
            setattr(container, PWPN.UPDATE_PARAMS, container.update)
            setattr(container, PWPN.CONNECT_CHANGED_SIGNAL, container.changed.connect)
            if preview:
                checkbox = ToggleSwitch(value=False, text="Preview")
                container.append(checkbox)
                setattr(container, PWPN.IS_PREVIEW_ENABLED, checkbox.get_value)
        return container

    def _add_widget_to_parametric_window(
        self,
        wrapper: ParametricWindow[WebParametricWidget],
        widget: Element,
        result_as: Literal["below", "right"],
    ) -> None:
        _assert_element(widget, "show the result")
        match result_as:
            case "below":
                wrapper.widget.add_widget_below(widget)
            case "right":
                wrapper.widget.add_widget_right(widget)
            case _:
                raise ValueError(f"Invalid result_as value {result_as!r}.")
        if wrapper.is_preview_enabled() and not wrapper._auto_close:
            wrapper.widget.hide_call_button()

    def _remove_widget_from_parametric_window(
        self,
        wrapper: ParametricWindow[WebParametricWidget],
    ) -> None:
        wrapper.widget.remove_result_widget()

    def _set_parametric_widget_busy(
        self,
        wrapper: ParametricWindow[WebParametricWidget],
        busy: bool,
    ):
        wrapper.widget.set_busy(busy)

    def _append_result(self, item: dict[str, object]) -> None:
        raise NotImplementedError("Result stack is not supported in the web backend.")

    # ------------------------------------------------------------------------------
    # Others
    # ------------------------------------------------------------------------------

    def _clipboard_data(self) -> ClipboardDataModel | None:
        return self._clipboard.model_copy()

    def _set_clipboard_data(self, data: ClipboardDataModel) -> None:
        self._clipboard = data.model_copy()
        # the browser clipboard can only be written while the server is running
        if data.text is not None and _server.gui_loop() is not None:
            self._call_in_gui_thread(ui.clipboard.write, data.text)

    def _screenshot(self, target: str):
        raise NotImplementedError("Screenshot is not supported in the web backend.")

    def _keys_as_set(self) -> set[int]:
        return set()


def _model_type_of(wrapper: SubWindow) -> str | None:
    """Model type of the widget in the sub-window (None if not available)."""
    interf = wrapper.widget
    if hasattr(interf, "model_type"):
        try:
            return interf.model_type()
        except Exception:
            return None
    return getattr(interf, "__himena_model_type__", None)


def _assert_element(widget, action: str) -> None:
    if not isinstance(widget, Element):
        raise TypeError(
            f"Cannot {action}: the web backend only accepts NiceGUI elements, got "
            f"{type(widget)!r}. If this is a Qt widget, it cannot be shown in the web "
            "backend."
        )


async def _choice_dialog(
    title: str,
    message: str,
    choices: list[tuple[str, Any]],
    how: ChooseOneString,
) -> int | None:
    """Show a dialog to choose one of the choices and return the index.

    The "palette" style is shown in the command palette instead (`_palette_choice`).
    """
    with ui.dialog() as dialog, ui.card().classes("himena-dialog-card"):
        if title:
            ui.label(title).classes("text-bold")
        if message:
            ui.html(message).classes("himena-dialog-message")
        if how == "radiobuttons":
            options = {i: text for i, (text, _) in enumerate(choices)}
            radio = ui.radio(options, value=0 if choices else None)
            with ui.row().classes("w-full justify-end gap-1"):
                ui.button("OK", on_click=lambda: dialog.submit(radio.value)).props(
                    "flat no-caps"
                )
                ui.button("Cancel", on_click=lambda: dialog.submit(None)).props(
                    "flat no-caps"
                )
        else:
            with ui.row().classes("w-full gap-1 justify-end"):
                for i, (text, _) in enumerate(choices):
                    btn = ui.button(text, on_click=partial(dialog.submit, i))
                    btn.props("flat no-caps")
    try:
        return await dialog
    finally:
        dialog.delete()


def _run_and_close(callback: Callable[[], Any], card: Element):
    def _inner():
        try:
            callback()
        finally:
            if not card.is_deleted:
                card.delete()

    return _inner


# kind -> (menu ID (None for the command palette menu), excluded command IDs,
#          formatter of the command title, placeholder)
_PALETTE_SPECS: dict[str, tuple[str | None, set[str], Callable[[Any], str], str]] = {
    "general": (
        None,
        set(),
        _formatter.formatter_general,
        "Search commands by name ...",
    ),
    "recent": (
        MenuId.RECENT_ALL,
        {"open-recent"},
        _formatter.formatter_recent,
        "Open recent file ...",
    ),
    "new": (MenuId.FILE_NEW, {"new"}, _formatter.formatter_general, "New ..."),
}


def _menubar_roots(backend: WebMainWindow) -> dict[str, str]:
    roots = {
        MenuId.FILE: MenuId.FILE.capitalize(),
        MenuId.WINDOW: MenuId.WINDOW.capitalize(),
        MenuId.VIEW: MenuId.VIEW.capitalize(),
        MenuId.TOOLS: MenuId.TOOLS.capitalize(),
        MenuId.GO: MenuId.GO.capitalize(),
    }
    for menu_id in iter_root_menu_ids(backend._model_app):
        roots[menu_id] = menu_id.replace("_", " ").title()
    return roots


_OPEN_PAGE_PATHS: set[str] = set()


def _next_page_path() -> str:
    """The first main window is served at "/", the others at "/window-N"."""
    if "/" not in _OPEN_PAGE_PATHS:
        path = "/"
    else:
        n = 1
        while f"/window-{n}" in _OPEN_PAGE_PATHS:
            n += 1
        path = f"/window-{n}"
    _OPEN_PAGE_PATHS.add(path)
    return path


def _release_page_path(path: str) -> None:
    from nicegui import core

    _OPEN_PAGE_PATHS.discard(path)
    core.app.remove_route(path)
