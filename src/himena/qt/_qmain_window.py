from __future__ import annotations
from concurrent.futures import Future
from contextlib import contextmanager, suppress
import inspect
from timeit import default_timer as timer
import logging
from typing import Any, Callable, Hashable, Literal, TypeVar, TYPE_CHECKING, cast
from pathlib import Path
import warnings
import weakref
import numpy as np

from qtpy import QtWidgets as QtW, QtGui, QtCore
from magicgui.widgets import Widget
from app_model.types import KeyCode
from app_model.backends.qt import (
    QModelMainWindow,
    QModelMenu,
    QMenuItemAction,
    QModelToolBar,
    QCommandRuleAction,
    qkey2modelkey,
)
from superqt import QIconifyIcon
from superqt.utils import ensure_main_thread, WorkerBase
from himena.consts import MenuId
from himena.consts import ParametricWidgetProtocolNames as PWPN
from himena.exceptions import default_show_warning
from himena.qt._qtitlebar import QTitleBarToolButton, QWidgetTitleBar
from himena.utils.window_rect import prevent_window_overlap
from himena.utils.app import iter_root_menu_ids
from himena._app_model import _formatter, HimenaApplication
from himena.plugins import AppActionRegistry, _checker
from himena.utils.misc import ext_to_filter
from himena._utils import doc_to_whats_this
from himena.qt._qnotification import (
    QJobStack,
    QNotificationWidget,
    QWhatsThisWidget,
    QNotificationTextArea,
)
from himena.qt._qtab_widget import QTabWidget
from himena.qt._qstatusbar import QStatusBar
from himena.qt._qpopup_view import QPopupView
from himena.qt._qsub_window import QSubWindow, QSubWindowArea, get_subwindow
from himena.qt._qdock_widget import QDockWidget
from himena.qt._qcommand_palette import (
    QCommandPalette,
    QCommandPaletteDialog,
    QUserStringInputDialog,
)
from himena.qt._qcontrolstack import QControlStack
from himena.qt._qparametric import QParametricWidget
from himena.qt._qresult_stack import QResultStack
from himena.types import (
    DockArea,
    DockAreaString,
    ClipboardDataModel,
    Size,
    WindowState,
    WindowRect,
    BackendInstructions,
    ChooseOneString,
)
from himena.app import get_event_loop_handler
from himena import widgets
from himena.qt.registry import list_widget_class
from himena.qt._utils import (
    get_stylesheet_path,
    ArrayQImage,
    ndarray_to_qimage,
    split_widget_and_interface,
)
from himena.widgets._wrapper import WidgetWrapper

if TYPE_CHECKING:
    from himena.widgets._main_window import SubWindow, MainWindow
    from himena.style import Theme

_ICON_PATH = Path(__file__).parent.parent / "resources"
_T = TypeVar("_T", bound=QtW.QWidget)
_V = TypeVar("_V")
_LOGGER = logging.getLogger(__name__)


class QMainWindow(QModelMainWindow, widgets.BackendMainWindow[QtW.QWidget]):
    """The Qt mainwindow implementation for himena."""

    _himena_main_window: MainWindow
    _app: HimenaApplication
    __himena_app_backend__ = "qt"
    status_tip_requested = QtCore.Signal(str, float)
    notification_requested = QtCore.Signal(str, float, str, dict)
    window_rect_changed = QtCore.Signal()

    def __init__(self, app: HimenaApplication):
        # app must be initialized
        QtCore.QDir.addSearchPath("himena-icons", _ICON_PATH.as_posix())
        _event_loop_handler = get_event_loop_handler(
            backend="qt",
            app_name=app.name,
            host=app.attributes.get("host", "localhost"),
            port=app.attributes.get("port", 49200),
        )
        self._qt_app = cast(QtW.QApplication, _event_loop_handler.get_app())
        self._app_name = app.name
        self._keys_down: set[int] = set()
        self._event_loop_handler = _event_loop_handler

        super().__init__(app)
        self._qt_app.setApplicationName(app.name)
        self.setWindowTitle("himena")
        self.setWindowIcon(QtGui.QIcon(_ICON_PATH.joinpath("icon.svg").as_posix()))
        self._tab_widget = QTabWidget()
        self._menubar = self.setModelMenuBar(_prep_menubar_map(app))
        self._menubar.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.PreventContextMenu
        )

        # Toolbar
        self._toolbar = self.addModelToolBar(menu_id=MenuId.TOOLBAR)
        _init_tool_bar(self._toolbar)
        self._toolbar.setFixedHeight(32)
        self._toolbar.addSeparator()
        self._control_stack = QControlStack(self._toolbar)
        self._toolbar.addWidget(self._control_stack)

        self.setCentralWidget(self._tab_widget)

        self._status_bar = QStatusBar(self)
        self.setStatusBar(self._status_bar)

        self._command_palette_dialog = QCommandPaletteDialog(self)
        self._user_string_input_dialog = QUserStringInputDialog(self)

        self._command_palette_general = QCommandPalette(
            self._app,
            parent=self,
            formatter=_formatter.formatter_general,
        )
        self._command_palette_recent = QCommandPalette(
            self._app,
            menu_id=MenuId.RECENT_ALL,
            parent=self,
            exclude=["open-recent"],
            formatter=_formatter.formatter_recent,
            placeholder="Open recent file ...",
        )
        self._command_palette_new = QCommandPalette(
            self._app,
            menu_id=MenuId.FILE_NEW,
            parent=self,
            exclude=["new"],
            formatter=_formatter.formatter_general,
            placeholder="New ...",
        )

        self._anim_subwindow = QtCore.QPropertyAnimation()
        self._confirm_close = True
        self.setMinimumSize(400, 300)
        self.resize(1000, 720)

        # connect notifications
        self._event_loop_handler.errored.connect(self._on_error)
        self._event_loop_handler.warned.connect(self._on_warning)
        self.status_tip_requested.connect(self._on_status_tip_requested)
        self.notification_requested.connect(self._on_show_notification_requested)

        # job stack
        self._job_stack = QJobStack(self)
        self._job_stack.setAnchor("bottom_left")

        # top right buttons to menu
        self._corner_toolbar = QCornerToolBar(MenuId.CORNER, app, parent=self)
        _init_tool_bar(self._corner_toolbar)
        self._corner_toolbar.setIconSize(QtCore.QSize(16, 16))
        self._corner_toolbar.setContentsMargins(0, 0, 0, 0)
        self._menubar.setCornerWidget(self._corner_toolbar)

        # to prevent garbage collection
        self._last_dialog: QtW.QDialog | None = None

    def _update_widget_theme(self, style: Theme):
        self.setStyleSheet(style.format_text(get_stylesheet_path().read_text()))
        if style.is_light_background():
            icon_color = "#333333"
        else:
            icon_color = "#CCCCCC"
        _update_toolbtn_color(self._toolbar, icon_color)
        _update_toolbtn_color(self._corner_toolbar, icon_color)
        for i in range(self._tab_widget.count()):
            if area := self._tab_widget.widget_area(i):
                for sub in area.subWindowList():
                    sub._title_bar._set_icon_color(icon_color)

    def _main_window_rect(self) -> WindowRect:
        geo = self.geometry()
        return WindowRect(geo.x(), geo.y(), geo.width(), geo.height())

    def _set_main_window_rect(self, rect: WindowRect) -> None:
        self.setGeometry(rect.left, rect.top, rect.width, rect.height)

    @ensure_main_thread
    def _on_error(self, exc: Exception) -> None:
        from himena.qt._qtraceback import QtErrorMessageBox

        mbox = QtErrorMessageBox.from_exc(exc, parent=self)
        notification = QNotificationWidget(self)
        notification.set_content("Error", mbox)
        return notification.show_and_hide_later()

    @ensure_main_thread
    def _on_warning(self, warning: warnings.WarningMessage) -> None:
        from himena.qt._qtraceback import QtErrorMessageBox

        if self._himena_main_window.app_profile.is_warning_filtered(warning):
            # This warning is filtered out in the app profile. Just send it to the
            # default handler so that it is not completely lost.
            return default_show_warning(warning)
        mbox = QtErrorMessageBox.from_warning(warning, parent=self)
        notification = QNotificationWidget(self)
        notification.set_content("Warning", mbox)
        return notification.show_and_hide_later()

    def add_dock_widget(
        self,
        widget: QtW.QWidget,
        *,
        title: str | None = None,
        area: DockAreaString | DockArea | None = DockArea.RIGHT,
        allowed_areas: list[DockAreaString | DockArea] | None = None,
    ) -> QDockWidget:
        # Normalize title and areas
        if title is None:
            title = widget.objectName()
        # Construct and add the dock widget
        qdock = QDockWidget(widget, title, allowed_areas)
        self.addDockWidget(qdock.area_normed(area), qdock)
        qdock.closed.connect(lambda: self._dock_widget_closed_callback(qdock))
        if doc := getattr(widget, "__doc__", ""):
            qdock.whats_this.connect(lambda: self._show_dock_whats_this(doc))
        QtW.QApplication.processEvents()
        return qdock

    def _dock_widget_title(self, widget: QtW.QWidget) -> str:
        if isinstance(dock := widget.parentWidget(), QtW.QDockWidget):
            return dock.windowTitle()
        raise ValueError(f"{widget!r} does not have a dock widget parent.")

    def _set_dock_widget_title(self, widget: QtW.QWidget, title: str) -> None:
        with suppress(RuntimeError):
            if isinstance(dock := widget.parentWidget(), QtW.QDockWidget):
                return dock.setWindowTitle(title)

    def _dock_widget_visible(self, widget: QtW.QWidget) -> bool:
        with suppress(RuntimeError):
            # RuntimeError: wrapped C/C++ object of type QDockWidget has been deleted
            if isinstance(dock := widget.parentWidget(), QtW.QDockWidget):
                return dock.isVisible()
        return False

    def _set_dock_widget_visible(self, widget: QtW.QWidget, visible: bool) -> None:
        with suppress(RuntimeError):
            if isinstance(dock := widget.parentWidget(), QtW.QDockWidget):
                return dock.setVisible(visible)

    def _set_control_widget(self, widget: QtW.QWidget, control: QtW.QWidget) -> None:
        if not isinstance(control, QtW.QWidget):
            warnings.warn(
                f"`control_widget()` of widget class {type(widget)} did not return a "
                f"QWidget (got {type(control)}).",
                UserWarning,
                stacklevel=2,
            )
        else:
            self._control_stack.add_control_widget(widget, control)

    def _update_control_widget(self, current: QtW.QWidget) -> None:
        self._control_stack.update_control_widget(current)

    def _remove_control_widget(self, widget: QtW.QWidget, delete: bool = True) -> None:
        self._control_stack.remove_control_widget(widget, delete=delete)

    def _del_dock_widget(self, widget: QtW.QWidget) -> None:
        if isinstance(dock := widget.parentWidget(), QtW.QDockWidget):
            dock.close()

    def _add_widget_to_dialog(
        self,
        widget: QtW.QWidget | Widget,
        title: str,
        message: str,
    ) -> bool:
        dialog = self._add_widget_to_dialog_no_exec(widget, title, message)
        # Center dialog relative to main window
        with dialog._exec_context():
            result = dialog.exec()
        return bool(result)

    def _add_widget_to_dialog_no_exec(
        self,
        widget: QtW.QWidget | Widget,
        title: str,
        message: str = "",
    ) -> QChoicesDialog:
        if isinstance(widget, Widget):
            widget = widget.native
        dialog = QChoicesDialog.new_dialog(title, message, parent=self)
        dialog._container_layout.addWidget(widget)

        # Add OK and Cancel buttons
        button_box = QtW.QDialogButtonBox(
            QtW.QDialogButtonBox.StandardButton.Ok
            | QtW.QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(dialog.accept)
        button_box.rejected.connect(dialog.reject)
        dialog._container_layout.addWidget(button_box)

        self._last_dialog = dialog  # prevent garbage collection
        return dialog

    def add_tab(self, tab_name: str) -> QSubWindowArea:
        """Add a new tab with a sub-window area.

        Parameters
        ----------
        tab_name : str
            Name of the tab.
        """
        _LOGGER.debug("Adding tab of title %r", tab_name)
        return self._tab_widget.add_tab_area(tab_name)

    def _mark_tab_as_single_window_mode(self, i_tab: int) -> None:
        """Mark the tab as single-window mode"""
        if area := self._tab_widget.widget_area(i_tab):
            subwindows = area.subWindowList()
            assert len(subwindows) == 1
            qsubwin = subwindows[0]
            qsubwin.set_single_window_mode()

    def add_widget(
        self,
        widget: _T,
        i_tab: int,
        title: str,
    ) -> QSubWindow:
        if not isinstance(widget, QtW.QWidget):
            raise TypeError(
                f"Expected a QWidget, got {type(widget)}. If you are adding a wrapper "
                "of a widget, the wrapper should implement `native_widget()` method "
                "that returns QWidget."
            )
        tab = self._tab_widget.widget_area(i_tab)
        _LOGGER.debug("Adding widget of title %r to tab %r", title, i_tab)
        subwindow = tab.add_widget(widget, title)
        if self._himena_main_window.theme.is_light_background():
            icon_color = "#333333"
        else:
            icon_color = "#CCCCCC"
        subwindow._set_icon_color(icon_color)
        return subwindow

    def set_widget_as_preview(self, subwindow: SubWindow, is_preview: bool):
        qsubwindow = get_subwindow(subwindow._split_interface_and_frontend()[1])
        qsubwindow._title_bar._model_menu_btn.setHidden(is_preview)
        qsubwindow._title_bar._window_menu_btn.setHidden(is_preview)

    def _connect_window_events(self, sub: SubWindow, qsub: QSubWindow):
        @qsub.state_change_requested.connect
        def _(state: WindowState):
            sub._set_state(state)

        @qsub.close_requested.connect
        def _():
            main = self._himena_main_window
            sub._close_me(main, main._instructions.confirm)

        @qsub.rename_requested.connect
        def _(title: str):
            sub.title = title

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._himena_main_window._main_window_resized(Size(*self._area_size()))
        if self.statusTip() == "":
            self._try_show_default_status_tip()

    def show(self, run: bool = False):
        super().show()
        self.activateWindow()
        size = self.size()
        minw, minh = 600, 400
        if size.width() < minw or size.height() < minh:
            self.resize(min(size.width(), minw), min(size.height(), minh))
        if run:
            get_event_loop_handler("qt", self._app_name).run_app()

    def _try_show_default_status_tip(self) -> None:
        if tip := AppActionRegistry.instance().pick_a_tip():
            self._set_status_tip(f"Tip: {tip.short} │ {tip.long}", 8.0)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if event.spontaneous() and self._confirm_close and not self._ok_to_exit():
            event.ignore()
            return
        self.hide()  # quickly hide the main window.
        try:
            WorkerBase.await_workers(500)
        except RuntimeError:
            _LOGGER.warning("Some background workers did not finish in time.")
        self._event_loop_handler.close_socket()
        self._himena_main_window._prepare_quit()
        self._status_bar.close()
        return super().closeEvent(event)

    def focusOutEvent(self, a0):
        if area := self._tab_widget.current_widget_area():
            area._tooltip_widget.hide()
        return super().focusOutEvent(a0)

    def event(self, e: QtCore.QEvent) -> bool:
        typ = e.type()
        if typ in {
            QtCore.QEvent.Type.WindowActivate,
            QtCore.QEvent.Type.ZOrderChange,
        }:
            # upon activation or raise_, put window at the end of _instances
            widgets.set_current_instance(self._app_name, self._himena_main_window)

        res = super().event(e)

        if typ == QtCore.QEvent.Type.Close and e.isAccepted():
            widgets.cleanup_instance(self._app_name, self._himena_main_window)
        if typ in (QtCore.QEvent.Type.Move, QtCore.QEvent.Type.Resize):
            self.window_rect_changed.emit()

        return res

    def _ok_to_exit(self) -> bool:
        ui = self._himena_main_window
        if any(win._need_ask_save_before_close() for win in ui.iter_windows()):
            return "Exit" == ui.exec_choose_one_dialog(
                title="Closing",
                message="There are unsaved changes. Exit anyway?",
                choices=["Exit", "Cancel"],
            )
        return True

    def _update_context(self) -> None:
        _time_0 = timer()
        ctx = self._himena_main_window._ctx_keys
        ctx._update(self._himena_main_window)
        _dict = ctx.dict()
        self._menubar.update_from_context(_dict)
        self._toolbar.update_from_context(_dict)
        self._corner_toolbar.update_from_context(_dict)
        _msec = (timer() - _time_0) * 1000
        _LOGGER.debug("Context update took %.3f msec", _msec)

    def _dock_widget_closed_callback(self, qdock: QDockWidget) -> None:
        self._update_context()
        if inner := qdock.widget():
            for i, dock in self._himena_main_window.dock_widgets.enumerate():
                if dock._frontend_widget() is inner:
                    del self._himena_main_window.dock_widgets[i]
                    break

    def _current_tab_index(self) -> int | None:
        idx = self._tab_widget.currentIndex()
        if idx < 0 or self._tab_widget._is_startup_only():
            return None
        return idx

    def _set_current_tab_index(self, i_tab: int) -> None:
        return self._tab_widget.setCurrentIndex(i_tab)

    def _tab_hash(self, i_tab: int) -> Hashable:
        return self._tab_widget.widget_area(i_tab)

    def _tab_hash_for_window(self, widget: QtW.QWidget) -> Hashable:
        mdiarea = get_subwindow(widget)._qt_mdiarea()
        assert isinstance(mdiarea, QSubWindowArea)
        return mdiarea

    def _num_tabs(self) -> int:
        if self._tab_widget._is_startup_only():
            return 0
        return self._tab_widget.count()

    def _current_sub_window_index(self, i_tab: int) -> int | None:
        area = self._tab_widget.widget_area(i_tab)
        if area is None:
            return None
        sub = area.currentSubWindow()
        if sub is None or not sub.is_current():
            return None
        return area.subWindowList().index(sub)

    def _set_current_sub_window_index(self, i_tab: int, i_window: int) -> None:
        assert i_window is None or i_window >= 0
        area = self._tab_widget.widget_area(i_tab)
        subwindows = area.subWindowList()
        for i in range(len(subwindows)):
            subwindows[i].set_is_current(i == i_window)
        if i_window is not None:
            area.setActiveSubWindow(subwindows[i_window])

    def _tab_title(self, i_tab: int) -> str:
        return self._tab_widget.tabText(i_tab)

    def _set_tab_title(self, i_tab: int, title: str) -> None:
        return self._tab_widget.setTabText(i_tab, title)

    def _window_title(self, widget: QtW.QWidget) -> str:
        window = get_subwindow(widget)
        return window.windowTitle()

    def _set_window_title(self, widget: QtW.QWidget, title: str) -> None:
        window = get_subwindow(widget)
        return window.setWindowTitle(title)

    def _list_widget_class(self, type: str):
        return list_widget_class(self._app_name, type)

    def _open_file_dialog(
        self,
        mode: str = "r",
        extension_default: str | None = None,
        allowed_extensions: list[str] | None = None,
        caption: str | None = None,
        start_path: Path | None = None,
    ) -> Path | list[Path] | None:
        if allowed_extensions:
            filter_str = (
                " ".join(ext_to_filter(ext) for ext in allowed_extensions)
                + ";;All Files (*)"
            )
        else:
            filter_str = "All Files (*)"

        match mode:
            case "r":
                path, _ = QtW.QFileDialog.getOpenFileName(
                    self,
                    caption=caption or "Open File",
                    directory=start_path.as_posix() if start_path else None,
                    filter=filter_str,
                )
                if path:
                    return Path(path)
            case "w":
                path, _ = QtW.QFileDialog.getSaveFileName(
                    self,
                    caption=caption or "Save File",
                    directory=start_path.as_posix() if start_path else None,
                    filter=filter_str,
                )
                if path:
                    output_path = Path(path)
                    if output_path.suffix == "" and extension_default is not None:
                        output_path = output_path.with_suffix(extension_default)
                    return output_path
            case "rm":
                paths, _ = QtW.QFileDialog.getOpenFileNames(
                    self,
                    caption=caption or "Open Files",
                    directory=start_path.as_posix() if start_path else None,
                    filter=filter_str,
                )
                if paths:
                    return [Path(p) for p in paths]
            case "d":
                path = QtW.QFileDialog.getExistingDirectory(
                    self,
                    caption=caption or "Open Directory",
                    directory=start_path.as_posix() if start_path else None,
                )
                if path:
                    return Path(path)
            case _:
                raise ValueError(f"Invalid file mode {mode!r}.")

    def _request_choice_dialog(
        self,
        title: str,
        message: str,
        choices: list[tuple[str, _V]],
        how: ChooseOneString = "buttons",
    ) -> _V | None:
        match how:
            case "buttons":
                return (
                    QChoicesDialog.new_dialog(title, message, parent=self)
                    .setup_buttons(choices)
                    .run_request()
                )
            case "radiobuttons":
                return (
                    QChoicesDialog.new_dialog(title, message, parent=self)
                    .setup_radiobuttons(choices)
                    .run_request()
                )
            case "palette":
                self._command_palette_dialog.set_title_message(title, message)
                self._command_palette_dialog.set_choices(choices)
                return self._command_palette_dialog.exec()
            case _:
                raise NotImplementedError

    def _request_user_string_input_dialog(
        self,
        title: str,
        message: str,
        choices: list[tuple[str, _V]],
        default: str = "",
    ) -> tuple[str, _V | None]:
        self._user_string_input_dialog.set_title_message(title, message)
        self._user_string_input_dialog.set_choices(choices)
        self._user_string_input_dialog.set_default(default)
        self._user_string_input_dialog.exec()
        return self._user_string_input_dialog.get_results()

    def _show_command_palette(
        self,
        kind: Literal["general", "recent", "new"],
    ) -> None:
        match kind:
            case "general":
                self._command_palette_general.update_context(self)
                self._command_palette_general.show()
            case "recent":
                self._command_palette_general.update_context(self)
                self._command_palette_recent.show()
            case "new":
                self._command_palette_new.update_context(self)
                self._command_palette_new.show()
            case _:  # pragma: no cover
                raise NotImplementedError

    def _exit_main_window(self, confirm: bool = False) -> None:
        if confirm and not self._ok_to_exit():
            return None
        return self.close()

    def _set_tab_name(self, i_tab: int, name: str) -> None:
        self._tab_widget.setTabText(i_tab, name)

    def _get_widget_list(self, i_tab: int) -> list[tuple[str, QtW.QWidget]]:
        tab = self._tab_widget.widget_area(i_tab)
        if tab is None:
            return []
        return [(w.windowTitle(), w._widget) for w in tab.subWindowList()]

    def _del_widget_at(self, i_tab: int, i_window: int, delete: bool = True) -> None:
        if i_tab < 0 or i_window < 0:
            raise ValueError("Invalid tab or window index.")
        _LOGGER.debug("Deleting widget at tab %r, window %r", i_tab, i_window)
        tab = self._tab_widget.widget_area(i_tab)
        subwindows = tab.subWindowList()
        subwindow = subwindows[i_window]
        tab.removeSubWindow(subwindow)
        subwindow._widget._himena_widget = None
        if not delete:
            # the inner widget will be reused (e.g. moved to another tab)
            subwindow._widget.setParent(None)
        # NOTE: removeSubWindow() does not delete the sub-window
        subwindow.deleteLater()
        tab.relabel_widgets()
        if len(subwindows) == 1:  # now empty
            tab._set_area_focused()

    def _del_tab_at(self, i_tab: int) -> None:
        _LOGGER.debug("Deleting tab at index %r", i_tab)
        # NOTE: when app has 3 tabs, ui.tabs[1] is focused, and we remove ui.tabs[2],
        # the focused window in ui.tabs[1] will lose focus for some reason. So we
        # connect focus back to the window below.
        area = self._tab_widget.current_widget_area()
        assert area is not None
        win_cur = area.currentSubWindow()
        self._tab_widget.remove_tab_area(i_tab)
        if self._tab_widget._is_startup_only():
            self._try_show_default_status_tip()
        QtW.QApplication.processEvents()
        if win_cur is not None and area is self._tab_widget.current_widget_area():
            win_cur.set_is_current(True)

    def _rename_window_at(self, i_tab: int, i_window: int) -> None:
        tab = self._tab_widget.widget_area(i_tab)
        window = tab.subWindowList()[i_window]
        window._title_bar._start_renaming()

    def _window_state(self, widget: QtW.QWidget) -> WindowState:
        return get_subwindow(widget).state

    def _set_window_state(
        self,
        widget: QtW.QWidget,
        state: WindowState,
        inst: BackendInstructions,
    ) -> None:
        get_subwindow(widget)._update_window_state(state, animate=inst.animate)

    def _window_rect(self, widget: QtW.QWidget) -> WindowRect:
        geo = get_subwindow(widget).geometry()
        return WindowRect(geo.x(), geo.y(), geo.width(), geo.height())

    def _set_window_rect(
        self,
        widget: QtW.QWidget,
        rect: WindowRect,
        inst: BackendInstructions,
    ) -> None:
        qrect = QtCore.QRect(rect.left, rect.top, rect.width, rect.height)
        if inst.animate:
            get_subwindow(widget)._set_geometry_animated(qrect)
        else:
            get_subwindow(widget).setGeometry(qrect)

    def _area_size(self) -> tuple[int, int]:
        if widget := self._tab_widget.currentWidget():
            size = widget.size()
        else:
            size = self._tab_widget.children()[0].size()
        return size.width(), size.height()

    def _clipboard_data(self) -> ClipboardDataModel | None:
        clipboard = QtGui.QGuiApplication.clipboard()
        if clipboard is None:
            return None
        md = clipboard.mimeData()
        model = ClipboardDataModel()
        if md is None:
            return None
        if md.hasHtml():
            model.html = md.html()
        if md.hasImage():
            model.image = ArrayQImage(clipboard.image())
        if md.hasText():
            model.text = md.text()
        if md.hasUrls():
            model.files = [Path(url.toLocalFile()) for url in md.urls()]
        mime_dict = {}
        for key in md.formats():
            mime_dict[key] = md.data(key).data()
        model.mime = mime_dict
        return model

    @ensure_main_thread
    def _set_clipboard_data(self, data: ClipboardDataModel) -> None:
        clipboard = QtW.QApplication.clipboard()
        if clipboard is None:
            return
        mime = QtCore.QMimeData()
        if (html := data.html) is not None:
            mime.setHtml(html)
        if (text := data.text) is not None:
            mime.setText(text)
        if (img := data.image) is not None:
            if not isinstance(img, ArrayQImage):
                qimg = ndarray_to_qimage(np.asarray(img, dtype=np.uint8))
            else:
                qimg = img.qimage
            mime.setImageData(qimg)
        if (files := data.files) is not None:
            mime.setUrls([QtCore.QUrl.fromLocalFile(str(f)) for f in files])
        for name, bytes_data in data.mime.items():
            mime.setData(name, bytes_data)
        clipboard.setMimeData(mime)
        QtW.QApplication.processEvents()

    def _connect_main_window_signals(self, main: MainWindow):
        self._tab_widget.currentChanged.connect(main._tab_activated)
        self._tab_widget.activeWindowChanged.connect(main._window_activated)
        self._tab_widget.resized.connect(self._emit_resized)
        self._tab_widget.renamed.connect(self._tab_renamed)

    def _emit_resized(self):
        self._himena_main_window._main_window_resized(Size(*self._area_size()))

    def _tab_renamed(self, i: int, new_title: str):
        tab = self._himena_main_window.tabs.get(i)
        if tab is not None:
            tab.renamed.emit(new_title)

    def _screenshot(self, target: str):
        match target:
            case "main":
                qwidget = self
            case "area":
                if widget := self._tab_widget.current_widget_area():
                    qwidget = widget
                else:
                    raise ValueError("No active area.")
            case "window":
                if sub := self._tab_widget.current_widget_area().currentSubWindow():
                    qwidget = sub._widget
                else:
                    raise ValueError("No active window.")
            case tgt:  # pragma: no cover
                raise ValueError(f"Invalid target name {tgt!r}.")
        return ArrayQImage.from_qwidget(qwidget)

    def _process_parametric_widget(
        self,
        widget: QtW.QWidget,
    ) -> QtW.QWidget:
        return QParametricWidget(widget)

    def _connect_parametric_widget_events(
        self,
        wrapper: widgets.ParametricWindow[QParametricWidget],
        widget: QParametricWidget,
    ) -> None:
        widget._call_btn.clicked.connect(wrapper._emit_btn_clicked)
        widget.param_changed.connect(wrapper._emit_param_changed)

    def _signature_to_widget(
        self,
        sig: inspect.Signature,
        show_parameter_labels: bool = True,
        preview: bool = False,
    ) -> QtW.QWidget:
        from magicgui.signature import MagicSignature
        from himena.qt.magicgui import ToggleSwitch, get_type_map

        container = MagicSignature.from_signature(sig).to_container(
            type_map=get_type_map(),
            labels=show_parameter_labels,
        )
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
        wrapper: widgets.ParametricWindow[QParametricWidget],
        widget: QtW.QWidget,
        result_as: Literal["below", "right"],
    ):
        match result_as:
            case "below":
                wrapper.widget.add_widget_below(widget)
            case "right":
                wrapper.widget.add_widget_right(widget)
            case _:
                raise ValueError(f"Invalid result_as value {result_as!r}.")
        if wrapper.is_preview_enabled() and not wrapper._auto_close:
            wrapper.widget._call_btn.hide()

    def _remove_widget_from_parametric_window(
        self,
        wrapper: widgets.ParametricWindow[QParametricWidget],
    ):
        wrapper.widget.remove_result_widget()

    def _move_focus_to(self, win: QtW.QWidget) -> None:
        win.setFocus()

    def _set_status_tip(self, tip: str, duration: float) -> None:
        self.status_tip_requested.emit(tip, duration)

    def _show_notification(
        self,
        text: str,
        duration: float,
        title: str,
        callbacks: dict[str, Callable[[], None]],
    ) -> None:
        self.notification_requested.emit(text, duration, title, callbacks)

    def _show_tooltip(self, text: str, duration: float, behavior: str) -> None:
        if area := self._tab_widget.current_widget_area():
            area._tooltip_widget.set_behavior(behavior)
            area._tooltip_widget.show_tooltip(text, duration)

    def _on_status_tip_requested(self, tip: str, duration: float) -> None:
        self._status_bar.showMessage(tip, int(duration * 1000))

    def _on_show_notification_requested(
        self,
        text: str,
        duration: float,
        title: str,
        callbacks: dict[str, Callable[[], None]],
    ):
        content = QNotificationTextArea(text, callbacks)
        notification = QNotificationWidget(self)
        content.button_clicked.connect(lambda: notification._hide())

        notification.set_content(title, content)

        # check the size of text.
        height = content.height_for_content(text)
        notification.show_and_hide_later(duration, height=min(height, 108))

    def _get_menu_action_by_id(self, name: str) -> QtW.QAction:
        # Find the help menu
        for action in self._menubar.actions():
            if isinstance(menu := action.menu(), QModelMenu):
                if menu._menu_id == name:
                    action = action
                    break
        else:
            raise RuntimeError(f"{name} menu not found.")
        return action

    def _rebuild_for_runtime(self, added_menus: list[str]) -> None:
        # Find the help menu
        help_menu_action = self._get_menu_action_by_id("help")

        # insert the new menus to the menubar before the help menu
        for menu_id in added_menus:
            menu = QModelMenu(menu_id, self._app, menu_id.title(), self._menubar)
            self._menubar.insertMenu(help_menu_action, menu)
        # rebuild the menus
        for action in self._menubar.actions():
            if isinstance(menu := action.menu(), QModelMenu):
                menu.rebuild()

    def _process_future_done_callback(
        self,
        cb: Callable[[Future], None],
        cb_errored: Callable[[Exception], None],
        **kwargs,
    ) -> Callable[[Future], None]:
        def _func(future: Future):
            if future.cancelled():
                pass
            elif e := future.exception():
                self._on_error(e)
                cb_errored(e)
            else:
                cb(future, **kwargs)

        return ensure_main_thread(_func)

    def _call_in_gui_thread(self, func: Callable[..., Any], *args) -> None:
        ensure_main_thread(func)(*args)

    def _set_parametric_widget_busy(
        self,
        wrapper: widgets.ParametricWindow[QParametricWidget],
        busy: bool,
    ):
        """Set the parametric widget busy status."""
        wrapper.widget.set_busy(busy)

    def _add_job_progress(self, future: Future, desc: str, total: int = 0) -> None:
        self._job_stack.add_future(future, desc, total)

    def _add_whats_this(
        self,
        text: str,
        style: Literal["plain", "markdown", "html"] = "plain",
        title: str = "",
    ) -> None:
        whatsthis = QWhatsThisWidget(self, text, style, title)
        whatsthis.show()

    def _show_dock_whats_this(self, doc: str):
        doc_formatted = doc_to_whats_this(doc)
        self._add_whats_this(doc_formatted, style="markdown")

    @ensure_main_thread
    def _append_result(self, item):
        """Add item to the result stack."""
        ui = self._himena_main_window
        tab = ui.tabs.current()
        if tab is None:
            tab = ui.add_tab()
        if (result_stack := tab._result_stack_ref()) is None:
            result_stack = QResultStack()
            tab._result_stack_ref = weakref.ref(result_stack)
            sub = tab.current()
            win = tab.add_widget(result_stack, title="Results")
            win.closed.connect(tab._discard_result_stack_ref)
            if sub:
                win.rect = prevent_window_overlap(sub, win, self._area_size())
        result_stack.append_result(item)

    def _keys_as_set(self) -> set[int]:
        out = set()
        for k in self._keys_down:
            model_key = qkey2modelkey(k)
            if isinstance(model_key, KeyCode):
                out.add(int(model_key))
            else:
                out.add(int(model_key._key))
        return out

    def _add_popup(self, widget, title: str, win: WidgetWrapper[QtW.QWidget] | None):
        interf, qwidget = split_widget_and_interface(widget)
        _checker.call_theme_changed_callback(interf, self._himena_main_window.theme)
        view = QPopupView(self)
        view.set_title(title)
        view.popup_widget(qwidget, interf, win)


class QCornerToolBar(QModelToolBar):
    # Managed by MenuId.CORNER
    def addSeparator(self):
        """No separator."""

    def update_from_context(self, ctx):
        super().update_from_context(ctx)
        # immediately update the check state of all actions
        for action in self.actions():
            if isinstance(action, QCommandRuleAction):
                action._refresh()


class QChoicesDialog(QtW.QDialog):
    def __init__(self, parent: QtW.QWidget | None = None):
        super().__init__(parent)
        self._result = None
        self.accepted.connect(self.close)
        self._title_bar = QWidgetTitleBar(self)
        self._close_btn = QTitleBarToolButton("✕")
        self._close_btn.clicked.connect(self.reject)
        self._close_btn.setToolTip(
            "Close this dialog (equivalent to the Cancel operation, and will send\n"
            "'None' to the backend program)"
        )
        self._title_bar.add_button(self._close_btn)
        self._title_bar.set_font_size(12)
        self._container = QtW.QWidget(self)
        self._container_layout = QtW.QVBoxLayout(self._container)
        self._container_layout.setContentsMargins(4, 4, 4, 4)

        self._layout = QtW.QVBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._layout.addWidget(self._title_bar)
        self._layout.addWidget(self._container)
        self.setParent(
            parent,
            QtCore.Qt.WindowType.FramelessWindowHint,
        )

    def set_result_callback(self, value: _V, accept: bool) -> Callable[[], None]:
        def _set_result():
            self._result = value
            if accept:
                return self.accept()

        return _set_result

    @classmethod
    def new_dialog(
        cls, title: str, message: str = "", parent: QtW.QWidget | None = None
    ):
        self = cls(parent)
        self._title_bar.setTitle(title)
        if message:
            label = QtW.QLabel(message)
            width_old = label.sizeHint().width()
            label.setWordWrap(True)
            label.setFixedWidth(min(width_old, 480))
            label.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            self._container_layout.addWidget(label)
        return self

    def setup_buttons(self, choices: list[tuple[str, _V]]):
        button_group = QtW.QDialogButtonBox(self)
        shortcut_registered = set()
        for choice, value in choices:
            button = QtW.QPushButton(choice)
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button_group.addButton(button, button_group.ButtonRole.AcceptRole)
            button.clicked.connect(self.set_result_callback(value, accept=True))
            shortcut = choice[0].lower()
            if shortcut not in shortcut_registered:
                button.setShortcut(shortcut)
                shortcut_registered.add(shortcut)
        self._container_layout.addWidget(button_group)
        return self

    def setup_radiobuttons(self, choices: list[tuple[str, _V]]):
        button_group = QtW.QButtonGroup(self)
        button_group.setExclusive(True)
        for choice, value in choices:
            button = QtW.QRadioButton(choice)
            button_group.addButton(button)
            button.clicked.connect(self.set_result_callback(value, accept=False))
            self._container_layout.addWidget(button)

        ok_cancel = QtW.QDialogButtonBox()
        ok_cancel.addButton(QtW.QDialogButtonBox.StandardButton.Ok)
        ok_cancel.addButton(QtW.QDialogButtonBox.StandardButton.Cancel)
        ok_cancel.accepted.connect(self.accept)
        ok_cancel.rejected.connect(self.reject)
        self._container_layout.addWidget(ok_cancel)
        return self

    def run_request(self) -> _V | None:
        if self.exec() == QtW.QDialog.DialogCode.Accepted:
            return self._result

    def exec(self) -> int:
        # Show as overlay instead of modal dialog
        with self._exec_context():
            return super().exec()

    @contextmanager
    def _exec_context(self):
        parent = self.parentWidget()
        self._result = None
        if isinstance(parent, QMainWindow):
            self.setWindowFlags(
                QtCore.Qt.WindowType.Dialog | QtCore.Qt.WindowType.FramelessWindowHint
            )
            # Make parent appear whiter/disabled
            effect = QtW.QGraphicsColorizeEffect()
            effect.setColor(QtCore.Qt.GlobalColor.white)
            effect.setStrength(0.4)
            parent.setGraphicsEffect(effect)

            # Disable parent interactivity
            parent.setEnabled(False)
            # Re-enable this dialog since it's a child of the parent
            self.setEnabled(True)

            # Connect event
            parent.window_rect_changed.connect(self.align_to_center)

            try:
                # Show dialog first to get actual size
                self.show()

                # Move to center of main window.
                self.align_to_center()
                # Via SSH, the main window geometry cannot be correctly obtained.
                QtCore.QTimer.singleShot(50, self.align_to_center)

                yield
            finally:
                parent.setGraphicsEffect(None)
                parent.setEnabled(True)
                parent.window_rect_changed.disconnect(self.align_to_center)
        else:
            yield

    def align_to_center(self):
        if parent := self.parentWidget():
            # Use parent's screen geometry to handle multi-display scenarios
            parent_rect = parent.geometry()
            self_rect = self.geometry()

            # Calculate center relative to parent within screen bounds
            x = parent_rect.x() + (parent_rect.width() - self_rect.width()) // 2
            y = parent_rect.y() + (parent_rect.height() - self_rect.height()) // 2

            self.move(x, y)


def _prep_menubar_map(app: HimenaApplication) -> dict[str, str]:
    default_menu_ids = {
        MenuId.FILE: MenuId.FILE.capitalize(),
        MenuId.WINDOW: MenuId.WINDOW.capitalize(),
        MenuId.VIEW: MenuId.VIEW.capitalize(),
        MenuId.TOOLS: MenuId.TOOLS.capitalize(),
        MenuId.GO: MenuId.GO.capitalize(),
    }
    for menu_id in iter_root_menu_ids(app):
        title = menu_id.replace("_", " ").title()
        default_menu_ids[menu_id] = title
    return default_menu_ids


def _init_tool_bar(tbar: QModelToolBar):
    tbar.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.PreventContextMenu)
    tbar.setMovable(False)
    for tbtn in tbar.findChildren(QtW.QToolButton):
        tbtn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)


def _update_toolbtn_color(toolbar: QModelToolBar, icon_color: str):
    assert isinstance(toolbar._app, HimenaApplication)
    for action in toolbar.actions():
        if isinstance(action, QMenuItemAction):
            btn = toolbar.widgetForAction(action)
            if not isinstance(btn, QtW.QToolButton):
                continue
            icon = toolbar._app.registered_actions[action._command_id].icon
            if icon is not None:
                qicon = QIconifyIcon(icon.light, color=icon_color)
                btn.setIcon(qicon)
                btn.actions()[0].setIcon(qicon)
