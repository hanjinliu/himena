from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import Future
import sys
import time
from typing import Annotated
from unittest.mock import MagicMock
import warnings

from magicgui import magicgui
import numpy as np
import pytest
from himena import MainWindow, _drag
from himena.consts import StandardType
from himena.core import create_model
from himena.plugins.config import config_field
from himena.qt._qpopup_view import QPopupView
from himena import testing
from himena.types import ClipboardDataModel, DragDataModel, FutureInfo, WidgetConstructor, WidgetType, ParametricWidgetProtocol
from himena.qt import MainWindowQt, drag_command, drag_files
from himena.qt._qmain_window import QMainWindow, QChoicesDialog
from himena.qt._qsub_window import QSubWindow, get_subwindow
from himena.widgets import set_status_tip, show_notification, append_result, TabArea, DockWidget
from himena.workflow._reader import LocalReaderMethod
from himena_builtins.qt.text import QTextEdit
from himena.plugins.install import _resolve_config_conflict
from himena.plugins.actions import PluginConfigTuple

from qtpy import QtWidgets as QtW, QtCore
from qtpy.QtCore import Qt, QPoint
from pytestqt.qtbot import QtBot
from IPython.lib.pretty import pretty
from himena.types import WidgetDataModel

def test_repr(make_himena_ui):
    himena_ui = make_himena_ui("mock")
    assert isinstance(himena_ui, MainWindow)
    repr(himena_ui)
    pretty(himena_ui)
    tab = himena_ui.add_tab("My Tab")
    repr(tab)
    pretty(tab)
    win = tab.add_data_model(create_model("a", type="text"))
    repr(win)
    pretty(win)

def test_norm_choices():
    from himena.widgets._main_window import _norm_choices

    assert _norm_choices(["OK"]) == [("OK", "OK")]
    assert _norm_choices([("Yes", True), ("No", False)]) == [("Yes", True), ("No", False)]
    with pytest.raises(ValueError):
        _norm_choices([])
    assert _norm_choices([], allow_zero=True) == []

def test_command_palette_events(himena_ui: MainWindowQt, qtbot: QtBot):
    himena_ui.show()
    himena_ui.exec_action("show-command-palette")
    qmain: QMainWindow = himena_ui._backend_main_window
    qtbot.add_widget(qmain)
    qline = qmain._command_palette_general._line
    qtbot.keyClick(qline, Qt.Key.Key_O)
    qtbot.keyClick(qline, Qt.Key.Key_Down)
    qtbot.keyClick(qline, Qt.Key.Key_PageDown)
    qtbot.keyClick(qline, Qt.Key.Key_Up)
    qtbot.keyClick(qline, Qt.Key.Key_PageUp)
    qtbot.keyClick(qline, Qt.Key.Key_Escape)

    # use the new command palette to test execution etc.
    cmd_new = qmain._command_palette_new
    cmd_new._update_contents()
    qmain._show_command_palette("new")
    qtbot.keyClick(cmd_new._line, Qt.Key.Key_Return)
    qmain._show_command_palette("new")
    cmd_new._list._on_clicked(cmd_new._list.model().index(0, 0))

    # test command palette dialog
    dlg = qmain._command_palette_dialog
    dlg.set_choices([("Choice 1", 1), ("Choice 2", 2)])
    dlg.set_title_message("Title", "Message")
    qtbot.keyClick(dlg._line, Qt.Key.Key_C)

def test_goto_widget(himena_ui: MainWindowQt, qtbot: QtBot):
    himena_ui.show()
    tab0 = himena_ui.add_tab(title="Tab 0")
    tab0.add_data_model(WidgetDataModel(value="a", type="text", title="A"))
    tab0.add_data_model(WidgetDataModel(value="b", type="text", title="B"))
    tab1 = himena_ui.add_tab(title="Tab 1")
    tab1.add_data_model(WidgetDataModel(value="c", type="text", title="C"))
    tab1.add_data_model(WidgetDataModel(value="d", type="text", title="D"))
    tab1.add_data_model(WidgetDataModel(value="e", type="text", title="E"))

    with testing.choose_one_dialog_response(himena_ui, (0, 1)):
        himena_ui.exec_action("go-to-window")
    assert himena_ui.tabs.current_index == 0
    assert himena_ui.tabs[0].current_index == 1

    himena_ui.exec_action("jump-to-window-1")
    himena_ui.exec_action("go-to-previous-window")
    himena_ui.exec_action("go-to-next-window")

def test_register_function_in_runtime(himena_ui: MainWindowQt, qtbot: QtBot):
    qmain = himena_ui._backend_main_window
    assert qmain._menubar.actions()[-2].menu().title() != "Plugins"

    @himena_ui.register_function(menus="plugins", title="F0", command_id="pytest:f0")
    def f():
        pass

    assert qmain._menubar.actions()[-2].menu().title() == "Plugins"
    assert qmain._menubar.actions()[-2].menu().actions()[0].text() == "F0"

    @himena_ui.register_function(menus="tools", title="F1", command_id="pytest:f1")
    def f():
        pass

    assert qmain._menubar.actions()[-2].menu().title() == "Plugins"
    titles = [a.text() for a in qmain._get_menu_action_by_id("tools").menu().actions()]
    assert "F1" in titles

    @himena_ui.register_function(menus="plugins2/sub", title="F2", command_id="pytest:f2")
    def f():
        pass

def test_notification_and_status_tip(himena_ui: MainWindowQt):
    himena_ui.show()
    set_status_tip("my text", duration=0.1)
    mock = MagicMock()
    clicked = MagicMock()
    with (
        testing.notification_response(himena_ui, "Click me"),
        testing.notification_callback(himena_ui, mock)
    ):
        mock.assert_not_called()
        clicked.assert_not_called()
        show_notification(
            "my text", duration=0.1, title="Title",
            callbacks={"Click me": clicked}
        )
    mock.assert_called_once_with("my text", "Title")
    clicked.assert_called_once()
    himena_ui._backend_main_window._on_error(ValueError("error msg"))
    himena_ui._backend_main_window._on_error(ValueError())
    himena_ui._backend_main_window._on_error(ValueError("msg 1", "msg 2"))
    himena_ui._backend_main_window._on_warning(warnings.WarningMessage("msg", UserWarning, "file", 1))
    with testing.choose_one_dialog_response(himena_ui, False):
        himena_ui._backend_main_window._status_bar._profile_btn.click()
    himena_ui._backend_main_window.setFocus()

def test_dock_widget(himena_ui: MainWindow):
    assert len(himena_ui.dock_widgets) == 0
    widget = QTextEdit()
    dock = himena_ui.add_dock_widget(widget)
    assert len(himena_ui.dock_widgets) == 1
    dock.hide()
    dock.show()
    dock.title = "new title"
    assert dock.title == "new title"
    del himena_ui.dock_widgets[0]
    assert len(himena_ui.dock_widgets) == 0

@pytest.mark.skipif(sys.platform == "darwin", reason="Problem with popup view on macOS")
def test_tab_focus_change(himena_ui: MainWindowQt, qtbot: QtBot):
    himena_ui.show()
    tab0 = himena_ui.add_tab(title="Tab 0")
    tab0.add_data_model(WidgetDataModel(value="a", type="text", title="A"))
    tab1 = himena_ui.add_tab(title="Tab 1")
    tab1.add_data_model(WidgetDataModel(value="b", type="text", title="B"))
    tab2 = himena_ui.add_tab(title="Tab 2")
    tab2.add_data_model(WidgetDataModel(value="b", type="text", title="C"))
    himena_ui.tabs.current_index = 1
    assert himena_ui.tabs[1].current_index == 0
    del himena_ui.tabs[2]
    assert himena_ui.tabs.current_index == 1
    assert himena_ui.tabs[1].current_index == 0

    himena_ui.add_data_model_as_popup(
        WidgetDataModel(value="a", type="text", title="A")
    )
    himena_ui.current_window.popup_me(force_not_editable=True)
    parent = QtW.QApplication.focusWidget()
    while parent is not None:
        parent = parent.parentWidget()
        if isinstance(parent, QPopupView):
            break
    assert isinstance(popup := parent, QPopupView)
    qtbot.keyClick(popup, Qt.Key.Key_Escape)

def test_setting_widget(himena_ui: MainWindow, qtbot: QtBot):
    from himena.qt.settings import QSettingsDialog

    dlg = QSettingsDialog(himena_ui)
    qtbot.addWidget(dlg)

def test_mouse_events(himena_ui: MainWindowQt, qtbot: QtBot):
    tab = himena_ui.add_tab()
    win = tab.add_widget(QTextEdit())
    qmain = himena_ui._backend_main_window
    qarea = qmain._tab_widget.widget_area(0)
    assert qarea is not None
    qtbot.mouseClick(qarea, Qt.MouseButton.LeftButton)
    qtbot.mouseMove(qarea, qarea.rect().center())
    qtbot.mouseMove(qarea, qarea.rect().center() + QPoint(10, 10))
    qtbot.mousePress(qarea, Qt.MouseButton.LeftButton)
    qtbot.mouseMove(qarea, qarea.rect().center())
    qtbot.mouseMove(qarea, qarea.rect().center() + QPoint(10, 10))
    qtbot.mouseRelease(qarea, Qt.MouseButton.LeftButton)
    qtbot.mousePress(qarea, Qt.MouseButton.RightButton)
    qtbot.mouseMove(qarea, qarea.rect().center())
    qtbot.mouseMove(qarea, qarea.rect().center() + QPoint(10, 10))
    qtbot.mouseRelease(qarea, Qt.MouseButton.RightButton)
    qmain._tab_widget.tabBar().tabButton(0, QtW.QTabBar.ButtonPosition.RightSide).click()

def test_layout_commands(himena_ui: MainWindowQt, qtbot: QtBot):
    tab0 = himena_ui.add_tab()
    win0 = tab0.add_widget(QTextEdit())
    win1 = tab0.add_widget(QTextEdit())
    himena_ui.exec_action("window-layout-horizontal", with_params={"wins": [win0, win1]})
    tab1 = himena_ui.add_tab()
    win0 = tab0.add_widget(QTextEdit())
    win1 = tab0.add_widget(QTextEdit())
    himena_ui.exec_action("window-layout-vertical", with_params={"wins": [win0, win1]})

def test_profile():
    from himena import profile

    profile.new_app_profile("abc")
    with pytest.raises(ValueError):
        profile.new_app_profile("abc")

    profile.iter_app_profiles()
    profile.remove_app_profile("abc")

def test_setting_dialog_contents(himena_ui: MainWindowQt, qtbot: QtBot):
    from himena.qt.settings._plugins import QPluginListEditor
    from himena.qt.settings._startup_commands import QStartupCommandsPanel
    from himena.qt.settings._keybind_edit import QKeybindEdit
    from himena.qt.settings._theme import QThemePanel

    editor = QPluginListEditor(himena_ui)
    qtbot.addWidget(editor)
    editor._apply_changes()

    startup = QStartupCommandsPanel(himena_ui)
    startup._apply_changes()
    startup._on_text_changed()

    theme_panel = QThemePanel(himena_ui)
    qtbot.addWidget(theme_panel)
    theme_panel.setTheme("light-blue")

    keybind_edit = QKeybindEdit(himena_ui)
    qtbot.addWidget(keybind_edit)
    keybind_edit._search.setText("A")
    keybind_edit._search.setText("")
    keybind_edit._table.setCurrentCell(0, 1)
    keybind_edit._table.edit(keybind_edit._table.currentIndex())
    keybind_edit._on_keybinding_updated("builtins:seaborn-sample:iris", "Ctrl+Alt+K")
    keybind_edit._table._update_keybinding(0, 1)
    keybind_edit._restore_default_btn.click()

def test_startup_commands_panel(himena_ui: MainWindowQt, qtbot: QtBot):
    from himena.qt.settings._startup_commands import QStartupCommandsPanel

    prof = himena_ui.app_profile
    prof.model_copy(update={"startup_commands": [("new-tab", {"x": 1})]}).save()
    try:
        panel = QStartupCommandsPanel(himena_ui)
        qtbot.addWidget(panel)
        assert panel._text_edit.toPlainText() == "new-tab"
        panel._text_edit.setPlainText("new-tab\n\n  unknown-command-xyz \n")
        panel._apply_changes()
        assert "unknown-command-xyz" in panel._msg_label.text()
        # parameters are kept
        assert himena_ui.app_profile.startup_commands == [
            ("new-tab", {"x": 1}),
            ("unknown-command-xyz", None),
        ]
        panel._text_edit.setPlainText("new-tab")
        panel._apply_changes()
        assert panel._msg_label.text() == "Changes applied."
        assert himena_ui.app_profile.startup_commands == [("new-tab", {"x": 1})]
    finally:
        himena_ui.app_profile.with_startup_commands([]).save()

def test_plugin_list_editor_keeps_unlisted_plugins(himena_ui: MainWindowQt, qtbot: QtBot):
    from himena.qt.settings._plugins import QPluginListEditor

    # a plugin that is in the profile but has no entry point (e.g. stale package
    # metadata) must survive "Apply", otherwise it silently disappears from the
    # profile and its plugin config becomes orphaned.
    prof = himena_ui.app_profile.with_plugins(
        himena_ui.app_profile.plugins + ["my_unlisted_plugin.mod"]
    )
    prof.save()
    editor = QPluginListEditor(himena_ui)
    qtbot.addWidget(editor)
    assert "my_unlisted_plugin.mod" not in editor._plugins_editor.get_all_plugin_places()
    editor._apply_changes()
    assert "my_unlisted_plugin.mod" in himena_ui.app_profile.plugins
    assert "himena_builtins.widget_impl.favorites" in himena_ui.app_profile.plugins

def test_alias_command_keybindings(himena_ui: MainWindowQt, qtbot: QtBot):
    from app_model.types import KeyBinding
    from himena.qt.settings._keybind_edit import QKeybindEdit, H
    from himena.plugins.install import override_keybindings

    app = himena_ui.model_app
    # NOTE: the text representation is platform dependent (e.g. "Ctrl+Alt+L" is
    # displayed as "Control+Option+L" on macOS), so keybindings must be compared
    # after being normalized by app_model.
    new_keybinding = KeyBinding.from_str("Ctrl+Alt+L")
    aliases = list(app.iter_command_aliases("builtins:plot:line"))
    assert len(aliases) > 0

    # alias commands should not be in the command palette
    palette_ids = {
        item.command.id
        for item in app.menus.get_menu(app.menus.COMMAND_PALETTE_ID)
        if hasattr(item, "command")
    }
    assert "builtins:plot:line" in palette_ids
    assert palette_ids.isdisjoint(aliases)

    keybind_edit = QKeybindEdit(himena_ui)
    qtbot.addWidget(keybind_edit)
    table = keybind_edit._table
    ids = [table.item(r, H.COMMAND_ID).text() for r in range(table.rowCount())]
    # alias commands should be listed only once, as the original command
    assert "builtins:plot:line" in ids
    assert set(ids).isdisjoint(aliases)

    # updating the keybinding must update the aliases as well
    row = ids.index("builtins:plot:line")
    table.item(row, H.KEYBINDING).setText(new_keybinding.to_text())
    for cmd_id in ["builtins:plot:line", *aliases]:
        kbd = app.keybindings.get_keybinding(cmd_id)
        assert kbd is not None and kbd.keybinding.to_int() == new_keybinding.to_int()

    # only the original command ID is stored in the profile ...
    overrides = himena_ui.app_profile.keybinding_overrides
    assert [ko.command_id for ko in overrides] == ["builtins:plot:line"]

    # ... but it is restored for the alias commands on startup
    app.keybindings._keymap.clear()
    override_keybindings(app, himena_ui.app_profile)
    for cmd_id in ["builtins:plot:line", *aliases]:
        kbd = app.keybindings.get_keybinding(cmd_id)
        assert kbd is not None and kbd.keybinding.to_int() == new_keybinding.to_int()

    keybind_edit._restore_default_btn.click()
    assert himena_ui.app_profile.keybinding_overrides == []
    for cmd_id in ["builtins:plot:line", *aliases]:
        assert app.keybindings.get_keybinding(cmd_id) is None

def test_warning_filter_matching():
    from himena.profile import AppProfile, WarningFilter

    def _warning(message, category, filename):
        return warnings.WarningMessage(message, category, filename, 10)

    dep = _warning("old api", DeprecationWarning, "/path/to/my_plugin/core.py")
    user = _warning("something", UserWarning, "/path/to/my_plugin/core.py")
    other = _warning("old api", DeprecationWarning, "/path/to/other/core.py")

    prof = AppProfile.default().with_warning_filters(
        [WarningFilter(category="DeprecationWarning", module="my_plugin")]
    )
    assert prof.is_warning_filtered(dep)
    assert not prof.is_warning_filtered(user)  # category does not match
    assert not prof.is_warning_filtered(other)  # module does not match

    # subclasses of the category also match, and the message is a regular expression
    class MyDeprecationWarning(DeprecationWarning):
        pass

    prof = AppProfile.default().with_warning_filters(
        [WarningFilter(category="DeprecationWarning", message="^old")]
    )
    assert prof.is_warning_filtered(_warning("old api", MyDeprecationWarning, "a.py"))
    assert not prof.is_warning_filtered(_warning("new api", DeprecationWarning, "a.py"))

    # invalid regular expressions never match
    prof = AppProfile.default().with_warning_filters([WarningFilter(message="(")])
    assert not prof.is_warning_filtered(dep)

def test_warning_filter_panel(himena_ui: MainWindowQt, qtbot: QtBot):
    from himena.profile import WarningFilter
    from himena.qt.settings._warning_filters import QWarningFilterPanel, H

    panel = QWarningFilterPanel(himena_ui)
    qtbot.addWidget(panel)
    assert not panel._apply_button.isEnabled()
    panel._add_filter()
    assert panel._apply_button.isEnabled()
    table = panel._table
    table._category_combo(0).setCurrentText("DeprecationWarning")
    table.item(0, H.MODULE).setText("my_plugin")
    panel._apply_changes()
    assert himena_ui.app_profile.warning_filters == [
        WarningFilter(action="ignore", category="DeprecationWarning", module="my_plugin")
    ]
    assert not panel._apply_button.isEnabled()

    # the warning is not shown as a notification anymore
    qmain = himena_ui._backend_main_window
    qmain._on_warning(
        warnings.WarningMessage(
            "old api", DeprecationWarning, "/path/to/my_plugin/core.py", 10
        )
    )

    # invalid regular expression should not be saved
    table.item(0, H.MESSAGE).setText("(")
    panel._apply_changes()
    assert "Invalid regular expression" in panel._msg_label.text()
    assert himena_ui.app_profile.warning_filters[0].message == ""

    # a filter can be removed
    table.item(0, H.MESSAGE).setText("")
    table.selectRow(0)
    panel._remove_selected_filters()
    panel._apply_changes()
    assert himena_ui.app_profile.warning_filters == []

def test_notification(himena_ui: MainWindowQt):
    from himena.qt._qnotification import QNotificationWidget

    notif = QNotificationWidget(himena_ui._backend_main_window, duration=0)
    notif.show()
    notif._enter_event()
    notif._leave_event()
    notif.hide()

def test_result_stack(himena_ui: MainWindowQt, qtbot: QtBot):
    from himena.qt._qresult_stack import QResultStack

    assert len(himena_ui.tabs) == 0
    append_result({"a": 10, "b": np.arange(3)})
    assert len(himena_ui.tabs) == 1
    assert len(himena_ui.tabs[0]) == 1
    assert (rstack := himena_ui.tabs[0]._result_stack_ref()) is not None
    assert isinstance(rstack, QResultStack)
    append_result({"a": 4, "b": 5})
    append_result({"a": 2, "c": 6})
    rstack.selectRow(0)
    rstack._select_rows_with_same_keys()
    assert rstack.selections() == [0, 1]
    rstack._make_context_menu()
    rstack._copy_items([0, 1])
    win = himena_ui.current_window
    himena_ui.exec_action("builtins:results:results-to-table", window_context=win)
    himena_ui.exec_action("builtins:results:selected-results-to-table", window_context=win)

def test_injections(himena_ui: MainWindow):
    himena_ui.add_object("abc")
    store = himena_ui.model_app.injection_store
    store.provide(TabArea)
    store.provide(ClipboardDataModel)
    store.process(QtW.QLabel("test"), type_hint=WidgetType)
    store.process(QtW.QPushButton, type_hint=WidgetConstructor)

    @magicgui
    def f(x: int):
        pass

    store.process(f, type_hint=ParametricWidgetProtocol)

    class MyParams(QtW.QWidget):
        def get_params(self):
            return {"x": 1}

        def get_output(self):
            return create_model("a", type=StandardType.TEXT)

    store.process(MyParams(), type_hint=ParametricWidgetProtocol)

def test_file_dialog_hist():
    from himena.widgets._hist import HistoryContainer, FileDialogHistoryDict

    d = FileDialogHistoryDict()
    _dir = Path(__file__).parent
    d.update("group-0", _dir)
    assert d.get_path("group-0") == _dir

    d.update("group-1", _dir / "XYZ"/ "PQR")
    assert d.get_path("group-1") == _dir

    cont = HistoryContainer(3)
    cont.add(0)
    cont.add(1)
    cont.add(2)
    assert len(cont) == 3
    cont.add(3)
    assert len(cont) == 3
    assert cont.get(0) == 1
    assert cont.get_from_last(1) == 3
    assert cont.pop_last() == 3

def test_qt_main_window(himena_ui: MainWindowQt, qtbot: QtBot):
    qui = himena_ui._backend_main_window
    cb = MagicMock()
    cb_errored = MagicMock()
    # check success
    future = Future()
    future.set_result(2)
    FutureInfo(type_hint=int, top_left=(10, 10)).set(future)
    qui._process_future_done_callback(cb, cb_errored)(future)
    cb.assert_called_once_with(future)
    cb_errored.assert_not_called()
    cb.reset_mock()

    # check error
    future = Future()
    future.set_exception(ValueError("error"))
    FutureInfo(type_hint=int, top_left=(10, 10)).set(future)
    qui._process_future_done_callback(cb, cb_errored)(future)
    cb.assert_not_called()
    assert cb_errored.call_count == 1
    cb.reset_mock()

    # qui._process_parametric_widget

def test_qchoices_dialog(qtbot: QtBot):
    choices = [("a", 0), ("b", 1), ("c", 2)]
    dlg = QChoicesDialog.new_dialog("title", "message")
    dlg.setup_buttons(choices)

    dlg = QChoicesDialog.new_dialog("title", "message")
    dlg.setup_radiobuttons(choices)

    cb = dlg.set_result_callback(0, True)
    cb()

    with dlg._exec_context():
        pass


def test_private_functions():
    from himena.widgets._main_window import _short_repr, _format_exceptions

    _short_repr(14.3)
    _short_repr(np.zeros((10, 30, 30)))
    _format_exceptions([(object(), ValueError("a")), (3, ValueError())])

def test_tab_drop_event(himena_ui: MainWindowQt, sample_dir: Path):
    qtab = himena_ui._backend_main_window._tab_widget
    qtabbar = qtab._tabbar
    win = himena_ui.add_object("abc")
    himena_ui.add_tab("Tab (2)")
    source_subwindow = get_subwindow(win.widget)
    qtabbar._drop_event(0, source_subwindow)
    assert len(himena_ui.tabs[0]) == 1
    assert len(himena_ui.tabs[1]) == 0
    source_subwindow = get_subwindow(himena_ui.tabs[0][0].widget)
    qtabbar._drop_event(1, source_subwindow)
    assert len(himena_ui.tabs[0]) == 0
    assert len(himena_ui.tabs[1]) == 1
    source_subwindow = get_subwindow(himena_ui.tabs[1][0].widget)
    qtabbar._drop_event(-1, source_subwindow)
    assert len(himena_ui.tabs) == 3
    assert len(himena_ui.tabs[0]) == 0
    assert len(himena_ui.tabs[1]) == 0
    assert len(himena_ui.tabs[2]) == 1

    qtab._process_file_url_drop([QtCore.QUrl(str(sample_dir / "table.csv"))])
    qtab._process_subwindow_drop(
        DragDataModel(
            getter=WidgetDataModel(value="a", type=StandardType.TEXT),
            type=StandardType.TEXT,
        ),
        QtCore.QPoint(10, 10),
    )
    QtW.QApplication.processEvents()
    QtW.QApplication.processEvents()
    QtW.QApplication.processEvents()

    mock = MagicMock()
    @himena_ui.register_function(command_id="test:drag-command", menus=[])
    def f():
        mock()

    win = himena_ui.add_object("a")
    drag_command(
        win.widget, "test:drag-command", exec=False, text_data="txt", desc="desc ..."
    )
    drag = _drag.drop()
    mock.assert_not_called()
    drag.getter()
    mock.assert_called_once()

    drag_files([sample_dir / "table.csv"], source=win.widget, exec=False, desc="desc ...")
    drag_files(
        sample_dir / "table.csv",
        source=win.widget,
        exec=False,
        plugin="himena_builtins.io.read_as_pandas_dataframe",
    )

def test_action_hint(himena_ui: MainWindowQt, sample_dir: Path):
    from himena.plugins import when_command_executed, when_reader_used

    # list the existing action hints
    suggestions = list(
        himena_ui.action_hint_registry.iter_suggestion(
            "table",
            LocalReaderMethod(output_model_type="table", path=Path("table.csv"))
        )
    )

    (
        when_command_executed("table", "builtins:seaborn-sample:iris")
        .add_command_suggestion("builtins:table:copy-as-csv")
        .add_command_suggestion("builtins:table:change-separator")
    )
    (
        when_reader_used("table")
        .add_command_suggestion("builtins:table:copy-as-csv")
        .add_command_suggestion("builtins:table:copy-as-html")
        .add_command_suggestion("builtins:table:change-separator")
    )
    himena_ui.exec_action("builtins:seaborn-sample:iris")
    win = himena_ui.current_window
    qwin = win.widget.parentWidget().parentWidget().parentWidget()
    assert type(qwin) is QSubWindow
    qwin._title_bar._make_tooltip()
    menu = qwin._title_bar._prep_action_hints_menu()
    assert len(menu.actions()) == 2

    himena_ui.read_file(sample_dir / "table.csv")
    win = himena_ui.current_window
    qwin = win.widget.parentWidget().parentWidget().parentWidget()
    assert type(qwin) is QSubWindow
    qwin._title_bar._make_tooltip()
    menu = qwin._title_bar._prep_action_hints_menu()
    assert len(menu.actions()) == 3 + len(suggestions)

    repr(himena_ui.action_hint_registry)
    with testing.choose_one_dialog_response(himena_ui, ";"):
        for hint in himena_ui.action_hint_registry.iter_all():
            himena_ui.current_window = win
            hint.suggestion.get_title(himena_ui)
            hint.suggestion.get_tooltip(himena_ui)
            hint.suggestion.execute(himena_ui, win.to_model().workflow.last())

def test_custom_object_type_map(make_himena_ui):
    himena_ui: MainWindow = make_himena_ui("mock")

    @dataclass
    class MyType:
        value: str

    @himena_ui.object_type_map.register
    def add_my_type(value):
        if isinstance(value, MyType):
            return "text", value.value, None

    himena_ui.add_object(MyType(value="Hello World"))
    assert himena_ui.current_model.value == "Hello World"
    assert himena_ui.current_model.type == "text"

def test_remote_file(make_himena_ui):
    himena_ui: MainWindow = make_himena_ui("mock")
    himena_ui.run_script("https://gist.github.com/hanjinliu/ba5e58edfe2f912899cb5e2b9dc404ec")

def test_single_window_mode(make_himena_ui):
    himena_ui: MainWindow = make_himena_ui("mock")
    assert len(himena_ui.windows) == 0
    himena_ui.add_data_model(create_model("a", type="text", title="single").use_tab())
    assert himena_ui.tabs[0].is_single_window
    assert himena_ui.tabs[0].name == "single"
    assert himena_ui.windows[0].title == "single"
    himena_ui.add_data_model(create_model("b", type="text"))

    # new tab should be created
    assert len(himena_ui.tabs) == 2
    assert himena_ui.tabs[0].is_single_window
    assert not himena_ui.tabs[1].is_single_window
    assert himena_ui.tabs[1][0].value == "b"

    # reuse the non-single-window tab
    himena_ui.tabs.current_index = 0
    himena_ui.add_data_model(create_model("c", type="text"))
    assert len(himena_ui.tabs) == 2

    # rename
    himena_ui.tabs[0].name = "renamed"
    assert himena_ui.tabs[0].name == "renamed"
    assert himena_ui.tabs[0][0].title == "renamed"
    himena_ui.tabs[0][0].title = "renamed2"
    assert himena_ui.tabs[0].name == "renamed2"
    assert himena_ui.tabs[0][0].title == "renamed2"

def test_tab_model_added_to_a_tab(make_himena_ui):
    himena_ui: MainWindow = make_himena_ui("mock")
    tab = himena_ui.add_tab("chosen")
    tab.add_data_model(create_model("a", type="text", title="a"))
    # a model of its own tab is added to the tab the caller chose
    win = tab.add_data_model(create_model("b", type="text", title="b").use_tab())
    assert len(himena_ui.tabs) == 1
    assert len(tab) == 2
    assert tab[1] is win
    assert not tab.is_single_window
    # a dock widget cannot be in a tab
    with pytest.raises(ValueError):
        tab.add_data_model(create_model("c", type="text").use_dock_widget())

@pytest.mark.parametrize("backend", ["mock", "qt"])
def test_model_as_dock_widget(make_himena_ui, backend):
    himena_ui: MainWindow = make_himena_ui(backend)
    dock = himena_ui.add_data_model(
        create_model("a", type="text", title="Title").use_dock_widget(area="bottom")
    )
    assert isinstance(dock, DockWidget)
    assert dock.title == "Title"
    assert len(himena_ui.dock_widgets) == 1
    assert himena_ui.dock_widgets[0] == dock

def test_process_future(make_himena_ui):
    himena_ui: MainWindow = make_himena_ui("mock")
    future = Future()
    future.set_result(create_model("a", type="text"))
    FutureInfo(type_hint=WidgetDataModel, top_left=(10, 10)).set(future)
    himena_ui.model_app._future_done_callback(future)

def test_dialog(himena_ui: MainWindowQt, qtbot: QtBot):
    himena_ui.show()
    himena_ui._backend_main_window._add_widget_to_dialog_no_exec(QtW.QWidget(), "title")
    with testing.user_input_response(himena_ui, {"x": 3, "y": 0.6}):
        responce = himena_ui.exec_user_input_dialog(
            {"x": int, "y": Annotated[float, {"min": 0.0, "max": 1.0}]},
            title="My Dialog",
        )
    assert responce == {"x": 3, "y": 0.6}

    def func(boolean: bool, tuple_val: tuple[int, float]) -> str:
        return f"{boolean}, {tuple_val}"

    with testing.user_input_response(himena_ui, {"boolean": True, "tuple_val": (5, 0.2)}):
        responce = himena_ui.exec_user_input_dialog(func)
    assert responce == "True, (5, 0.2)"

    with testing.user_string_input_response(himena_ui, "my input", "choice"):
        responce = himena_ui.exec_user_string_input_dialog(
            title="Input Dialog",
            message="Please enter something:",
        )
    assert responce.input == "my input"
    assert responce.choice is not None

def test_subwindow_mouse_move(himena_ui: MainWindowQt, qtbot: QtBot):
    tab = himena_ui.add_tab()
    win = tab.add_widget(QTextEdit())
    qmain = himena_ui._backend_main_window
    qarea = qmain._tab_widget.widget_area(0)
    assert qarea is not None
    sub = qarea.currentSubWindow()
    assert sub is not None

    pos0 = sub._title_bar.rect().center()
    pos1 = pos0 + QPoint(4, 3)
    qarea._mouse_move_event(Qt.MouseButton.LeftButton, pos0)
    qarea._mouse_move_event(Qt.MouseButton.RightButton, pos0)
    qarea._mouse_move_event(Qt.MouseButton.MiddleButton, pos0)
    qarea._last_drag_pos = pos0
    qarea._mouse_move_event(Qt.MouseButton.LeftButton, pos1)
    qarea._mouse_move_event(Qt.MouseButton.RightButton, pos1)
    qarea._mouse_move_event(Qt.MouseButton.MiddleButton, pos1)

    qarea._mouse_release_event(Qt.MouseButton.LeftButton, pos1)
    qarea._mouse_move_event(Qt.MouseButton.RightButton, pos0)
    qarea._last_drag_pos = pos0
    qarea._mouse_release_event(Qt.MouseButton.RightButton, pos1)

    sub.set_single_window_mode()

def test_resolve_config_conflict():
    @dataclass
    class ConfigA:
        a: int = config_field(default=1, label="A")

    default = {
        "config-1": PluginConfigTuple(
            title="Config 1",
            config=ConfigA(a=3),
            config_class=ConfigA,
        )
    }
    incoming = {
        "test-plugin": {
            "config-1": {
                "value": {"a": 2},
                "label": "Config New",
            }
        }
    }
    _resolve_config_conflict(incoming, default)
    assert incoming["test-plugin"]["config-1"]["value"]["a"] == 2
    assert incoming["test-plugin"]["config-1"]["label"] == "Config New"

def test_dock_closed_callback(himena_ui: MainWindowQt, qtbot: QtBot):
    from magicgui.widgets import Label
    from himena.qt._qdock_widget import QDockWidget

    mock = MagicMock()
    class MyWidget(Label):
        def widget_closed_callback(self):
            mock()

    widget = MyWidget(value="Test")
    dock = himena_ui.add_dock_widget(widget)
    mock.assert_not_called()
    qdock = dock.widget.native.parentWidget()
    assert isinstance(qdock, QDockWidget)
    qdock._titlebar._close_button.click()
    assert mock.call_count == 1

def test_dock_widget_floating(himena_ui: MainWindowQt):
    from qtpy.QtCore import Qt
    from qtpy import QtGui
    from magicgui.widgets import Label
    from himena.qt._qdock_widget import QDockWidget

    dock = himena_ui.add_dock_widget(Label(value="Test"))
    qdock = dock.widget.native.parentWidget()
    assert isinstance(qdock, QDockWidget)
    qdock.setFloating(True)
    assert qdock.isFloating()
    # floating dock widget must be a normal window, not a Qt.Tool window, so that
    # it works even under SSH X11 forwarding.
    flags = qdock.windowFlags()
    assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Window
    assert flags & Qt.WindowType.FramelessWindowHint  # but stays frameless
    # the floating dock widget is frameless, thus the border must be painted
    qdock.setProperty("borderColor", QtGui.QColor("red"))
    qdock.resize(100, 60)
    assert qdock.grab().toImage().pixelColor(0, 0).name() == "#ff0000"
    qdock.setFloating(False)
    assert not qdock.isFloating()

def test_builtin_clipboard_readers():
    from himena_builtins import io as builtin_io

    assert builtin_io.read_clipboard_text(ClipboardDataModel(text="Text")) is not None
    assert builtin_io.read_clipboard_html(ClipboardDataModel(html="<p>HTML</p>")) is not None
    assert builtin_io.read_clipboard_image(ClipboardDataModel(image=np.zeros((10, 10, 3), dtype=np.uint8))) is not None

def test_file_change(himena_ui: MainWindowQt, tmpdir):
    tmpdir = Path(tmpdir)
    file_path = tmpdir / "test.txt"
    file_path.write_text("ABC")
    himena_ui.read_file(file_path)
    time.sleep(0.02)
    win = himena_ui.current_window
    with testing.notification_response(himena_ui, "Dismiss"):
        file_path.write_text("DEF")
        file_path.touch()
        himena_ui._window_activated()
    assert win.to_model().value == "ABC"

    time.sleep(0.02)
    win = himena_ui.current_window
    with testing.notification_response(himena_ui, "Reload"):
        file_path.write_text("AAA")
        file_path.touch()
        himena_ui._window_activated()
    assert win.to_model().value == "AAA"

def test_file_delete(himena_ui: MainWindowQt, tmpdir):
    tmpdir = Path(tmpdir)
    file_path = tmpdir / "test.txt"
    file_path.write_text("ABC")
    himena_ui.read_file(file_path)
    time.sleep(0.02)
    assert len(himena_ui.windows) == 1
    with testing.notification_response(himena_ui, "Close"):
        file_path.unlink()
        himena_ui._window_activated()
    assert len(himena_ui.windows) == 0
