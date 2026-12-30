"""Tests of the web (NiceGUI) backend.

The main window is created without starting the server. Run them in an environment
with `himena[web]` installed. Without Qt bindings, disable the Qt pytest plugin of
himena with `-p no:himena`.
"""

import pytest

pytest.importorskip("nicegui", minversion="4.1")

import sys
from himena import StandardType  # noqa: E402
from himena.standards.model_meta import TextMeta  # noqa: E402
from himena.types import WidgetDataModel, WindowRect  # noqa: E402


@pytest.fixture
def web_ui(tmp_path):
    from himena.core import new_window
    from himena.profile import patch_user_data_dir

    with patch_user_data_dir(tmp_path):
        ui = new_window(backend="web")
        try:
            yield ui
        finally:
            ui.close()


def test_main_window_basics(web_ui):
    from himena.web import MainWindowWeb

    assert isinstance(web_ui, MainWindowWeb)
    assert web_ui.url.startswith("http://127.0.0.1:")
    backend = web_ui._backend_main_window
    titles = [menu["title"] for menu in backend._menubar._props["menus"]]
    assert titles[:5] == ["File", "Window", "View", "Tools", "Go"]
    assert len(backend._toolbar._props["items"]) > 0
    if sys.platform == "darwin":
        assert "Meta+KeyO" in backend._menubar._props["keymap"]
    else:
        assert "Ctrl+KeyO" in backend._menubar._props["keymap"]


def test_text_edit_round_trip(web_ui):
    from himena_builtins.web.widgets import WebTextEdit

    win = web_ui.add_object(
        "print(1)\n",
        type=StandardType.TEXT,
        title="a.py",
        metadata=TextMeta(language="Python", spaces=2, encoding="utf-8"),
    )
    assert isinstance(win.widget, WebTextEdit)
    model = win.to_model()
    assert model.value == "print(1)\n"
    assert model.metadata.language == "Python"
    assert model.metadata.spaces == 2
    assert win.widget._editor._props["language"] == "Python"
    assert win.widget._editor._props["indent"] == "  "

    # only one editor is created for one window
    editors = [
        el
        for el in web_ui._backend_main_window._client.elements.values()
        if isinstance(el, WebTextEdit)
    ]
    assert editors == [win.widget]

    assert not win.widget.is_modified()
    win.widget._editor.value = "print(2)\n"
    assert win.widget.is_modified()
    win.widget.set_modified(False)
    assert not win.widget.is_modified()

    win.widget.set_editable(False)
    assert not win.widget.is_editable()

    dup = web_ui.exec_action("duplicate-window")  # noqa: F841
    assert web_ui.tabs.current()[-1].to_model().value == "print(2)\n"


def test_language_conversion():
    from himena_builtins.web.widgets.text import to_codemirror_language

    assert to_codemirror_language("python") == "Python"
    assert to_codemirror_language("Plain Text") is None
    assert to_codemirror_language("Bash") == "Shell"
    assert to_codemirror_language("not-a-language") is None


def test_tabs_and_windows(web_ui):
    tab0 = web_ui.add_tab("first")
    win0 = tab0.add_data_model(
        web_ui.add_object("x", type=StandardType.TEXT).to_model()
    )
    assert len(web_ui.tabs) == 1
    web_ui.add_tab("second")
    assert web_ui.tabs.current_index == 1
    web_ui.tabs.current_index = 0
    assert web_ui.tabs.current_index == 0

    win0.rect = WindowRect(10, 20, 300, 200)
    assert win0.rect == WindowRect(10, 20, 300, 200)
    frame = web_ui._backend_main_window._sub_for(win0._frontend_widget()).frame
    assert frame._props["rect"] == [10, 20, 300, 200]
    win0.state = "max"
    assert win0.state == "max"
    win0.state = "normal"
    assert win0.rect == WindowRect(10, 20, 300, 200)
    win0.state = "min"
    assert win0.state == "min"
    win0.state = "normal"

    win0.title = "renamed"
    assert frame._props["title"] == "renamed"
    web_ui.tabs[0].name = "renamed-tab"
    tabbar = web_ui._backend_main_window._tabbar
    assert tabbar._props["tabs"][0]["title"] == "renamed-tab"

    n = len(web_ui.tabs[0])
    web_ui.tabs[0][-1]._close_me(web_ui, confirm=False)
    assert len(web_ui.tabs[0]) == n - 1
    del web_ui.tabs[1]
    assert len(web_ui.tabs) == 1


def test_fallback_widget(web_ui):
    from himena.web._fallback import WebFallbackWidget

    with pytest.warns(RuntimeWarning):
        win = web_ui.add_object({"a": 1}, type="some-unknown-type")
    assert isinstance(win.widget, WebFallbackWidget)
    assert win.to_model().value == {"a": 1}


def test_dock_widget(web_ui):
    from nicegui import ui

    label = ui.label("dock")
    dock = web_ui.add_dock_widget(label, title="My Dock", area="left")
    panel = web_ui._backend_main_window._panels["left"]
    assert panel.current.widget is label
    assert not panel._collapsed
    dock.visible = False
    assert not dock.visible
    assert panel._collapsed
    dock.visible = True
    dock.title = "Renamed"
    assert dock.title == "Renamed"
    del web_ui.dock_widgets[0]
    assert panel._collapsed


def test_subwindow_popup_menus(web_ui, monkeypatch):
    import asyncio

    from nicegui import ui

    from himena.web._elements import SubWindowFrame
    from himena.web._menus import iter_entry_keys

    backend = web_ui._backend_main_window
    tree = backend._popup_tree
    popups = []
    monkeypatch.setattr(
        SubWindowFrame, "show_popup", lambda self, *args: popups.append((self, *args))
    )

    def request(sub, kind: str):
        backend._on_window_popup_requested(sub, kind)
        frame, kind_shown, items, state, popup_id = popups[-1]
        assert frame is sub.frame
        assert kind_shown == kind
        return items, state, popup_id

    win = web_ui.add_object([["1", "2"]], type=StandardType.TABLE, title="t")
    sub = backend._sub_for(win._split_interface_and_frontend()[1])
    assert sub.frame._props["modelmenu"]

    # window menu
    items, state, popup_id = request(sub, "window")
    keys = {tree.command_id(k): k for k in iter_entry_keys(items)}
    asyncio.run(backend._on_popup_command(popup_id, keys["duplicate-window"]))
    assert len(web_ui.tabs.current()) == 2
    # commands of an outdated popup are ignored
    request(sub, "window")
    asyncio.run(backend._on_popup_command(popup_id, keys["duplicate-window"]))
    assert len(web_ui.tabs.current()) == 2

    # model menu, with the items of the supertype in a submenu
    items, state, popup_id = request(sub, "model")
    command_ids = [tree.command_id(k) for k in iter_entry_keys(items)]
    assert "builtins:table:copy-as-csv" in command_ids
    assert items[0]["t"] != "s" and items[-1]["t"] != "s"

    # action hints
    items, state, popup_id = request(sub, "hint")
    assert items[0]["title"] == "No action hints available"
    assert items[0]["k"] in state["disabled"]

    class Attr:
        title = "My hint"
        tooltip = "tooltip of my hint"

    called = []
    registry = web_ui.action_hint_registry
    monkeypatch.setattr(
        type(registry),
        "iter_executors",
        lambda self, ui, model_type, step: iter(
            [(Attr(), lambda: called.append(model_type))]
        ),
    )
    items, state, popup_id = request(sub, "hint")
    assert [(it["title"], it["tooltip"]) for it in items] == [
        ("My hint", "tooltip of my hint")
    ]
    asyncio.run(backend._on_popup_command(popup_id, items[0]["k"]))
    assert called == ["table"]

    # no model menu for widgets without a model type
    label_win = web_ui.add_widget(ui.label("no model"))
    label_sub = backend._sub_for(label_win.widget)
    assert not label_sub.frame._props["modelmenu"]
    items, state, popup_id = request(label_sub, "window")
    assert len(items) > 0


def test_text_dialog_close_button(web_ui):
    from nicegui import events, ui

    backend = web_ui._backend_main_window
    backend._show_text_dialog("Traceback", "Traceback (most recent call last):", True)
    dialog = next(
        el
        for el in backend._client.elements.values()
        if isinstance(el, ui.dialog) and el.value
    )
    close = next(
        el
        for el in dialog.descendants()
        if isinstance(el, ui.button) and "himena-dialog-close" in el.classes
    )
    with backend._client:
        for listener in close._event_listeners.values():
            if listener.type == "click":
                args = events.GenericEventArguments(
                    sender=close, client=backend._client, args=None
                )
                events.handle_event(listener.handler, args)
    assert not dialog.value


def test_non_element_is_rejected(web_ui):
    class NotAnElement:
        pass

    with pytest.raises(TypeError):
        web_ui.add_widget(NotAnElement())


def test_register_widget_class_for_web():
    from nicegui import ui

    from himena.plugins import register_widget_class
    from himena.plugins.widget_class import _infer_backend
    from himena.web.registry import list_widget_class

    class MyWebWidget(ui.element):
        __himena_widget_id__ = "test-web:MyWebWidget"

        def update_model(self, model):
            pass

    assert _infer_backend(MyWebWidget) == "web"
    # factory functions are Qt widgets unless specified
    assert _infer_backend(lambda: None) == "qt"
    register_widget_class("test-web-type", MyWebWidget)
    classes, _ = list_widget_class("any-app", "test-web-type")
    assert any(item.widget_class is MyWebWidget for item in classes)


def test_plugins_for_backend():
    from himena.core import _plugins_for_backend

    plugins = [
        "himena_builtins.widget_impl.text",
        "himena_builtins.widget_impl.image",
        "himena_builtins.qt.basic",
        "himena_builtins.tools.text",
        "himena_builtins.tools.image",
        "himena_builtins.tools.plot",
        "my_plugin.qt.widgets",
    ]
    assert _plugins_for_backend(plugins, "qt") == plugins
    # widget_impl plugins select the implementation (if any) when installed, and the
    # built-in tools work in both backends. Only the plugins in a "qt" package are
    # skipped.
    expected = [
        "himena_builtins.widget_impl.text",
        "himena_builtins.widget_impl.image",
        "himena_builtins.tools.text",
        "himena_builtins.tools.image",
        "himena_builtins.tools.plot",
    ]
    assert _plugins_for_backend(plugins, "web") == expected
    assert _plugins_for_backend(plugins, "web.native") == expected


def test_widget_impl_plugins():
    from himena.plugins.install import _install_one

    result = _install_one("himena_builtins.widget_impl.text", False, "web")
    assert result is not None and result.error is None
    # no web implementation
    assert _install_one("himena_builtins.widget_impl.console", False, "web") is None


def test_keybinding_to_js():
    from app_model.types import KeyBinding

    from himena.web._menus import keybinding_to_js

    assert keybinding_to_js(KeyBinding.from_str("Ctrl+O")) == "Ctrl+KeyO"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+Shift+S")) == "Ctrl+Shift+KeyS"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+,")) == "Ctrl+Comma"
    assert keybinding_to_js(KeyBinding.from_str("F11")) == "F11"
    # chords
    chord = KeyBinding.from_str("Ctrl+K Ctrl+O")
    assert keybinding_to_js(chord) == "Ctrl+KeyK Ctrl+KeyO"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+K F2")) == "Ctrl+KeyK F2"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+K, Ctrl+O")) is None  # no key


def test_js_key_text():
    from himena.web._menus import js_key_text

    # the same text as the shortcuts in the menus
    assert js_key_text("Ctrl+KeyO") == "Ctrl+O"
    assert js_key_text("Ctrl+KeyK Ctrl+Shift+ArrowDown") == "Ctrl+K Ctrl+Shift+Down"
    assert js_key_text("Meta+KeyK Digit1") == "Meta+K 1"
    # unsupported keys are shown as they are
    assert js_key_text("Ctrl+KeyK NoSuchKey") == "Ctrl+K NoSuchKey"
    assert js_key_text("Super+KeyK") == "Super+KeyK"


def test_chord_shortcuts(web_ui):
    import asyncio

    from himena.web._menus import keybinding_to_js

    backend = web_ui._backend_main_window
    keymap = backend._menubar._props["keymap"]
    kbd = web_ui.model_app.keybindings.get_keybinding("duplicate-window")
    chord = keybinding_to_js(kbd.keybinding)
    # e.g. "Ctrl+KeyK Ctrl+Shift+KeyD" ("Meta" instead of "Ctrl" on macOS)
    assert chord is not None and len(chord.split(" ")) == 2
    assert chord in keymap
    first = chord.split(" ")[0]
    assert first not in keymap  # the first key only starts the chord

    web_ui.add_object("a", type=StandardType.TEXT, title="a")
    assert len(web_ui.tabs.current()) == 1

    # the status bar shows the pending chord, and is cleared when the chord is done
    backend._on_chord(first, "pending")
    assert "was pressed" in backend._status_label.text
    assert str(kbd.keybinding.parts[0]) in backend._status_label.text
    asyncio.run(backend._on_shortcut(chord))
    assert "was pressed" not in backend._status_label.text
    assert len(web_ui.tabs.current()) == 2

    # the keys that are not a keybinding
    backend._on_chord(first, "pending")
    backend._on_chord(f"{first} KeyZ", "unmatched")
    assert "is not a command" in backend._status_label.text
    assert "Z)" in backend._status_label.text

    # cancelled chord
    backend._on_chord(first, "pending")
    backend._on_chord(first, "cancelled")
    assert backend._status_label.text == ""

    # the tip shown after the chord started is not cleared
    backend._on_chord(first, "pending")
    backend._set_status_tip_impl("other tip", 0.0)
    backend._on_chord(first, "cancelled")
    assert backend._status_label.text == "other tip"


def test_cli_web_flags():
    from himena._cli import HimenaArgumentParser

    args = HimenaArgumentParser().parse_args([])
    assert args.web_host == "127.0.0.1"
    assert args.web_port == 49280
    args = HimenaArgumentParser().parse_args(["--web-port", "50000"])
    assert args.web_port == 50000


def test_new_web_profile(tmp_path):
    from himena._cli import HimenaArgumentParser
    from himena.profile import load_app_profile, patch_user_data_dir

    with patch_user_data_dir(tmp_path):
        HimenaArgumentParser().parse_args(["--new", "myweb[web]"]).action_new()
        assert load_app_profile("myweb").backend == "web"
        HimenaArgumentParser().parse_args(["--new", "myqt"]).action_new()
        assert load_app_profile("myqt").backend == "qt"


def test_window_backend_from_profile(tmp_path):
    from himena.core import new_window
    from himena.profile import new_app_profile, patch_user_data_dir
    from himena.web import MainWindowWeb

    with patch_user_data_dir(tmp_path):
        new_app_profile("myweb", backend="web")
        ui = new_window("myweb")
        try:
            assert isinstance(ui, MainWindowWeb)
            assert "himena_builtins.widget_impl.text" in ui.app_profile.plugins
            win = ui.add_object("abc", type=StandardType.TEXT)
            assert type(win.widget).__name__ == "WebTextEdit"
        finally:
            ui.close()


def test_run_with_dialogs():
    import asyncio

    from himena.web import _modal

    async def show():
        await asyncio.sleep(0)
        return 41

    async def show_error():
        raise ValueError("canceled")

    def command():
        assert _modal.can_wait_for_dialog()
        value = _modal.wait_for_dialog(show)
        with pytest.raises(ValueError):
            _modal.wait_for_dialog(show_error)
        return value + 1

    def failing():
        raise KeyError("x")

    assert asyncio.run(_modal.run_with_dialogs(command)) == 42
    with pytest.raises(KeyError):
        asyncio.run(_modal.run_with_dialogs(failing))
    assert not _modal.can_wait_for_dialog()
    with pytest.raises(RuntimeError):
        _modal.wait_for_dialog(show)


def test_file_dialog(web_ui, tmp_path):
    from himena.web._file_dialog import FileDialog

    tmp_path = tmp_path / "files"  # tmp_path is also the user data directory
    tmp_path.mkdir()
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.csv").write_text("b")
    (tmp_path / ".hidden").write_text("h")
    results = []

    def make(mode, **kwargs):
        with web_ui._backend_main_window._in_staging():
            return FileDialog(mode, on_done=results.append, **kwargs)

    # read
    dlg = make("r", start_path=tmp_path, allowed_extensions=[".txt", "csv"])
    assert dlg._props["filters"] == ["*.txt *.csv", "All Files (*)"]
    assert [e[0] for e in dlg._props["entries"]] == ["sub", "a.txt", "b.csv"]
    dlg.accept("not-exist.txt")
    assert dlg._props["error"] and not results
    dlg.accept("sub")
    assert dlg.directory == tmp_path / "sub" and not results
    dlg.list_directory(tmp_path)
    dlg.accept("a.txt")
    assert results.pop() == tmp_path / "a.txt"

    # filter
    dlg = make("r", start_path=tmp_path, allowed_extensions=[".csv"])
    assert [e[0] for e in dlg._props["entries"]] == ["sub", "b.csv"]

    # multiple files
    dlg = make("rm", start_path=tmp_path)
    dlg.accept('"a.txt" "b.csv"')
    assert results.pop() == [tmp_path / "a.txt", tmp_path / "b.csv"]
    dlg.accept('"a.txt" "c.csv"')
    assert "c.csv" in dlg._props["error"] and not results

    # save, with the default extension and confirmation of overwriting
    dlg = make("w", start_path=tmp_path / "new.txt", extension_default=".txt")
    assert dlg._props["filename"] == "new.txt"
    dlg.accept("new")
    assert results.pop() == tmp_path / "new.txt"
    dlg.accept("a")
    assert dlg._props["confirm"] and not results
    dlg._on_confirm(_Event(False))
    assert not results and not dlg._props["confirm"]
    dlg.accept("a.txt")
    dlg._on_confirm(_Event(True))
    assert results.pop() == tmp_path / "a.txt"

    # directory
    dlg = make("d", start_path=tmp_path)
    assert [e[0] for e in dlg._props["entries"]] == ["sub"]
    dlg.accept("")
    assert results.pop() == tmp_path
    dlg.accept("sub")
    assert results.pop() == tmp_path / "sub"


class _Event:
    """Mimics the event arguments sent from the browser."""

    def __init__(self, args):
        self.args = args


def _select(widget, r0, r1, c0, c1):
    widget._table.set_selections([(slice(r0, r1), slice(c0, c1))])


def test_spreadsheet(web_ui):
    import numpy as np

    from himena_builtins.web.widgets import WebSpreadsheet

    win = web_ui.add_object(
        [["a", "b"], ["c", "d"]], type=StandardType.TABLE, title="t"
    )
    sheet = win.widget
    assert isinstance(sheet, WebSpreadsheet)
    assert sheet.data_shape() == (2, 2)
    assert sheet._get_cells(0, 2, 0, 2) == [["a", "b"], ["c", "d"]]
    # the grid is larger than the data so that the table can be expanded
    nr, nc = sheet._table.grid_shape
    assert nr > 2 and nc > 2

    assert not sheet.is_modified()
    sheet.edit_cell(3, 2, "x")
    assert sheet.data_shape() == (4, 3)
    assert sheet.is_modified()
    sheet.undo()
    assert sheet.data_shape() == (2, 2)
    sheet.redo()
    assert sheet._get_cells(3, 4, 2, 3) == [["x"]]

    _select(sheet, 0, 1, 0, 1)
    sheet.paste_text("1\t2\n3\t4")
    assert sheet._get_cells(0, 2, 0, 2) == [["1", "2"], ["3", "4"]]
    sheet.undo()
    assert sheet._get_cells(0, 2, 0, 2) == [["a", "b"], ["c", "d"]]

    _select(sheet, 0, 1, 0, 2)
    sheet._delete_selection()
    assert sheet._get_cells(0, 1, 0, 2) == [["", ""]]
    sheet.undo()

    _select(sheet, 1, 2, 0, 1)
    sheet._insert_row_above()
    assert sheet.data_shape() == (5, 3)
    assert sheet._get_cells(1, 2, 0, 2) == [["", ""]]
    _select(sheet, 1, 2, 0, 1)
    sheet._remove_selected_rows()
    assert sheet.data_shape() == (4, 3)
    sheet._insert_column_left()
    assert sheet.data_shape() == (4, 4)
    sheet.undo()
    assert sheet.data_shape() == (4, 3)

    # sort by the current column; editing goes to the source row
    _select(sheet, 0, 1, 0, 1)
    sheet.edit_cell(0, 0, "z")
    sheet._sort_table_by_column()
    assert [row[0] for row in sheet._get_cells(0, 4, 0, 1)] == ["", "", "c", "z"]
    sheet.edit_cell(3, 1, "y")
    assert sheet.to_model().value[0, 1] == "y"

    model = win.to_model()
    assert isinstance(model.value, np.ndarray)
    assert model.metadata.selections == [((0, 1), (0, 1))]

    # edits from the browser are ignored if not editable
    sheet.set_editable(False)
    sheet._table._on_edit(_Event([3, 0, "w"]))
    assert sheet.to_model().value[0, 0] == "z"
    sheet.set_editable(True)
    sheet._table._on_edit(_Event([3, 0, "w"]))
    assert sheet.to_model().value[0, 0] == "w"


def test_dataframe_view(web_ui):
    import pandas as pd

    from himena.standards.model_meta import DataFrameMeta
    from himena_builtins.web.widgets import WebDataFrameView

    df = pd.DataFrame({"x": [3, 1, 2], "y": [0.5, 0.25, 1.0], "s": list("abc")})
    win = web_ui.add_object(df, type=StandardType.DATAFRAME, title="df")
    view = win.widget
    assert isinstance(view, WebDataFrameView)
    assert view._table.data_shape == (3, 3)
    assert view._table._props["colLabels"] == ["x", "y", "s"]
    assert view._get_cells(0, 1, 0, 3) == [["3", "0.5000", "a"]]

    # read-only by default
    assert not view.is_editable()
    view._table._on_edit(_Event([0, 0, "10"]))
    assert win.to_model().value["x"].tolist() == [3, 1, 2]
    view.set_editable(True)
    view.edit_cell(0, 0, "10")
    assert win.to_model().value["x"].tolist() == [10, 1, 2]
    view.undo()
    assert win.to_model().value["x"].tolist() == [3, 1, 2]
    view.redo()
    view.undo()

    _select(view, 0, 2, 0, 2)
    view.copy_data(header=True)
    assert web_ui.clipboard.text.splitlines() == ["x\ty", "3\t0.5", "1\t0.25"]

    view._sort_table_by_column()
    assert [row[0] for row in view._get_cells(0, 3, 0, 1)] == ["1", "2", "3"]

    win_t = web_ui.add_object(
        df, type=StandardType.DATAFRAME, metadata=DataFrameMeta(transpose=True)
    )
    view_t = win_t.widget
    assert view_t._table.data_shape == (3, 3)
    assert view_t._table._props["rowLabels"] == ["x", "y", "s"]
    assert view_t._get_cells(0, 1, 0, 3) == [["3", "1", "2"]]
    assert win_t.to_model().metadata.transpose


def test_array_view(web_ui):
    import numpy as np

    from himena.standards.model_meta import ArrayMeta
    from himena_builtins.web.widgets import WebArrayView

    arr = np.arange(24).reshape(2, 3, 4)
    win = web_ui.add_object(arr, type=StandardType.ARRAY, title="arr")
    view = win.widget
    assert isinstance(view, WebArrayView)
    assert view._table.data_shape == (3, 4)
    assert len(view._spinboxes) == 1
    view.set_indices(1)
    assert view._get_cells(0, 1, 0, 2) == [["12", "13"]]

    view.set_editable(True)
    view._on_edit(0, 0, "100")
    assert win.to_model().value[1, 0, 0] == 100
    assert arr[1, 0, 0] == 12  # the input array is not modified
    view.undo()
    assert win.to_model().value[1, 0, 0] == 12

    _select(view, 0, 2, 0, 2)
    view.copy_data()
    assert web_ui.clipboard.text == "12\t13\n16\t17"
    model = win.to_model()
    assert model.metadata.current_indices == (1, None, None)
    assert model.metadata.selections == [((0, 2), (0, 2))]

    win2 = web_ui.add_object(
        arr,
        type=StandardType.ARRAY,
        metadata=ArrayMeta(current_indices=(1, None, None)),
    )
    assert win2.widget._get_cells(0, 1, 0, 1) == [["12"]]

    st = np.array([(1, 2.0), (3, 4.0)], dtype=[("a", int), ("b", float)])
    win3 = web_ui.add_object(st, type=StandardType.ARRAY)
    assert win3.widget._table._props["colLabels"] == ["a", "b"]
    assert win3.widget._get_cells(0, 2, 0, 2) == [["1", "2.0000"], ["3", "4.0000"]]

    win4 = web_ui.add_object(np.arange(5), type=StandardType.ARRAY)
    assert win4.widget._table.data_shape == (5, 1)


def _mouse(canvas, kind, x, y, buttons):
    canvas._on_message(
        _Event(
            {
                "type": kind,
                "x": x,
                "y": y,
                "button": 0,
                "buttons": buttons,
                "modifiers": [],
            }
        )
    )


def test_plot_widget(web_ui):
    pytest.importorskip("matplotlib")
    from himena.standards import plotting as hplt
    from himena_builtins.web.plot._canvas import WebModelMatplotlibCanvas

    fig = hplt.figure()
    fig.plot([0, 1, 2], [3, 1, 2])
    fig.x.label = "x"
    win = web_ui.add_object(fig, type=StandardType.PLOT, title="plot")
    widget = win.widget
    assert isinstance(widget, WebModelMatplotlibCanvas)
    canvas = widget.canvas
    assert canvas.mode == "PAN"  # pan mode by default

    # the browser reports its pixel ratio and size
    msg = {"type": "set_device_pixel_ratio", "device_pixel_ratio": 2}
    canvas._on_message(_Event(msg))
    canvas._on_message(_Event({"type": "resize", "width": 400, "height": 300}))
    assert list(widget.figure.bbox.size) == [800, 600]

    # drag to pan
    ax = widget.figure.axes[0]
    xlim = ax.get_xlim()
    _mouse(canvas, "button_press", 400, 300, 1)
    _mouse(canvas, "motion_notify", 500, 300, 1)
    _mouse(canvas, "button_release", 500, 300, 0)
    assert ax.get_xlim()[0] < xlim[0]
    assert canvas.history == (True, False)
    canvas.toolbar.home()
    assert ax.get_xlim() == pytest.approx(xlim)

    canvas.toolbar.zoom()
    assert canvas.mode == "ZOOM"
    n = canvas._props["drawRequest"]
    canvas.draw_idle()
    assert canvas._props["drawRequest"] == n + 1
    assert canvas.to_png().startswith(b"\x89PNG")

    model = win.to_model()
    assert isinstance(model.value, hplt.SingleAxes)
    assert model.value.x.label == "x"

    fig3d = hplt.figure_3d()
    fig3d.axes.scatter([0, 1], [0, 1], [0, 1])
    win3d = web_ui.add_object(fig3d, type=StandardType.PLOT)
    assert win3d.widget.canvas.mode == ""  # dragging rotates 3D axes


def test_plot_stack_widget(web_ui):
    pytest.importorskip("matplotlib")
    from himena.standards import plotting as hplt
    from himena_builtins.web.plot._canvas import WebModelMatplotlibCanvasStack

    stack = hplt.figure_stack(3, multi_dims="t")
    for i in range(3):
        stack[i].plot([0, 1, 2], [i, i + 1, i + 2])
    win = web_ui.add_object(stack, type=StandardType.PLOT_STACK)
    widget = win.widget
    assert isinstance(widget, WebModelMatplotlibCanvasStack)
    assert widget.current_index() == (0,)
    widget.set_current_index((2,))
    lines = widget.figure.axes[0].lines
    assert [line.get_ydata().tolist() for line in lines] == [[2, 3, 4]]
    assert isinstance(win.to_model().value, hplt.SingleStackedAxes)


def test_matplotlib_figure(web_ui):
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    from matplotlib._pylab_helpers import Gcf

    from himena_builtins.web.plot import _canvas
    from himena_builtins.web.plot._canvas import WebMatplotlibCanvas

    fig = plt.figure()
    plt.plot([0, 1], [1, 0])
    _canvas.show()  # plt.show() of the backend
    win = web_ui.tabs.current()[-1]
    assert isinstance(win.widget, WebMatplotlibCanvas)
    assert win.widget.figure is fig
    assert win.to_model().value is fig
    assert not Gcf.get_all_fig_managers()


@pytest.mark.parametrize("backend", ["web", "web.native"])
def test_plot_commands(tmp_path, backend):
    import asyncio

    import numpy as np

    from himena.core import new_window
    from himena.profile import patch_user_data_dir
    from himena.web._parametric import WebParametricWidget

    pytest.importorskip("matplotlib")
    with patch_user_data_dir(tmp_path):
        ui = new_window(backend=backend)
        try:
            commands = ui.model_app.commands
            for kind in ["scatter", "line", "bar", "histogram", "edit"]:
                assert f"builtins:plot:{kind}" in commands
            table = np.array([["x", "y"], ["0", "1"], ["1", "4"], ["2", "9"]])
            win = ui.add_object(table, type=StandardType.TABLE, title="t")
            ui.exec_action("builtins:plot:scatter", window_context=win)
            param_win = ui.tabs.current()[-1]
            assert isinstance(param_win.widget, WebParametricWidget)
            asyncio.run(param_win.widget._emit_run())
            assert not param_win.is_alive
            out = ui.tabs.current()[-1]
            assert out.model_type() == StandardType.PLOT
            assert out.title == "Plot of t"
        finally:
            ui.close()


def test_edit_plot_with_toggle_buttons(web_ui):
    import asyncio

    from himena.standards import plotting as hplt
    from himena.web._parametric import WebParametricWidget
    from himena.web.magicgui import ToggleButtons

    fig = hplt.figure()
    fig.axes.bar([0, 1, 2], [3, 1, 2], name="b")
    fig.axes.hist([0, 1, 1, 2, 2, 2], name="h")
    win = web_ui.add_object(fig, type=StandardType.PLOT, title="fig")
    web_ui.exec_action("builtins:plot:edit", window_context=win)
    param_win = web_ui.tabs.current()[-1]
    assert isinstance(param_win.widget, WebParametricWidget)
    # the "orient" options of the bar and the histogram
    elements = [param_win.widget._central_widget[f"element_{i}"] for i in range(2)]
    for element in elements:
        assert any(isinstance(w, ToggleButtons) for w in element._list)
    asyncio.run(param_win.widget._emit_run())
    assert not param_win.is_alive


# ------------------------------------------------------------------------------
# magicgui
# ------------------------------------------------------------------------------


def _run_with_dialog(web_ui, command, respond):
    """Run `command` as a command of the web backend and respond to its dialog."""
    import asyncio

    from nicegui import ui

    from himena.web import _modal

    client = web_ui._backend_main_window._client

    async def open_dialog():
        for _ in range(500):
            for el in list(client.elements.values()):
                if isinstance(el, ui.dialog) and el.value and not el.is_deleted:
                    return el
            await asyncio.sleep(0.01)
        raise TimeoutError("No dialog was opened.")

    async def main():
        task = asyncio.ensure_future(_modal.run_with_dialogs(command))
        respond(await open_dialog())
        return await task

    return asyncio.run(main())


def test_magicgui_app_is_restored(tmp_path):
    from magicgui.application import Application, use_app

    from himena.core import new_window
    from himena.profile import patch_user_data_dir
    from himena.web.magicgui import NiceGUIApplication, use_nicegui_app

    before = Application._instance
    with use_nicegui_app():
        assert isinstance(use_app(), NiceGUIApplication)
        assert use_app().backend_name == "nicegui"
    assert Application._instance is before
    with patch_user_data_dir(tmp_path):
        ui = new_window(backend="web")
        try:
            assert isinstance(Application._instance, NiceGUIApplication)
        finally:
            ui.close()
    assert Application._instance is before


def test_magicgui_standard_widgets(web_ui):
    from magicgui import widgets as mgw

    from himena.web.magicgui import use_nicegui_app
    from himena.web.magicgui._backend import root_element

    with web_ui._backend_main_window._in_staging(), use_nicegui_app():
        line = mgw.LineEdit(value="a", name="line")
        spin = mgw.SpinBox(value=1, min=0, max=10, name="spin")
        slider = mgw.Slider(value=3, min=0, max=10)
        rslider = mgw.RangeSlider(value=(2, 5), min=0, max=10)
        check = mgw.CheckBox(value=False, name="check")
        combo = mgw.ComboBox(choices=["a", "b", "c"], value="b")
        select = mgw.Select(choices=["a", "b", "c"], value=["a"])
        radio = mgw.RadioButtons(choices=["x", "y"], value="y")
        button = mgw.PushButton(text="Push")
        date = mgw.DateEdit()
        list_edit = mgw.ListEdit(value=[1, 2])
        container = mgw.Container(widgets=[line, spin, check])

    log = []
    line.changed.connect(log.append)
    line.value = "b"
    assert log == ["b"]
    root_element(line).set_value("c")  # the change in the browser
    assert line.value == "c" and log == ["b", "c"]

    spin.value = 5
    assert spin.value == 5 and (spin.min, spin.max) == (0, 10)
    slider.value = 7
    assert slider.value == 7
    assert rslider.value == (2, 5)
    check.value = True
    assert check.value is True

    assert combo.value == "b"
    combo.choices = ["x", "b"]
    assert combo.value == "b"  # kept by name
    combo.choices = ["x", "y"]
    assert combo.value == "x"
    select.value = ["a", "c"]
    assert select.value == ["a", "c"]
    assert radio.value == "y"

    clicked = []
    button.changed.connect(lambda v: clicked.append(v))
    button._widget._on_click()
    assert len(clicked) == 1

    assert date.value is None
    assert list_edit.value == [1, 2]

    assert container.asdict() == {"line": "c", "spin": 5, "check": True}
    assert [w for w in container] == [line, spin, check]
    del container[0]
    assert [w for w in container] == [spin, check]
    container.insert(1, line)
    assert [w for w in container] == [spin, line, check]
    assert line.parent is container


def test_magicgui_supports_none(web_ui, tmp_path):
    from pathlib import Path

    from himena.magicgui import SelectionEdit
    from himena.web.magicgui import (
        FileEdit,
        FloatEdit,
        IntEdit,
        ModelDrop,
        ModelListDrop,
        SubWindowDrop,
        SubWindowListDrop,
        get_type_map,
        use_nicegui_app,
    )
    from himena.widgets import SubWindow

    win = web_ui.add_object("abc", type=StandardType.TEXT)
    with web_ui._backend_main_window._in_staging(), use_nicegui_app():
        for cls, value in [
            (IntEdit, 3),
            (FloatEdit, 1.5),
            (FileEdit, tmp_path / "a.txt"),
            (SelectionEdit, ((1, 2), (3, 4))),
            (SubWindowDrop, win),
            (ModelDrop, win.to_model()),
        ]:
            widget = cls(value=None, nullable=True)
            assert widget.value is None
            widget.value = value
            assert widget.value == value
            widget.value = None
            assert widget.value is None

        # must not be wrapped in the `OptionalEdit` of magicgui>=0.11
        for annotation, cls in [
            (int | None, IntEdit),
            (float | None, FloatEdit),
            (Path | None, FileEdit),
            (SubWindow | None, SubWindowDrop),
            (WidgetDataModel | None, ModelDrop),
        ]:
            widget = get_type_map().create_widget(value=None, annotation=annotation)
            assert type(widget) is cls
            assert widget.value is None

    # the value is an empty list, not None, if nothing is selected
    assert not SubWindowListDrop.supports_none
    assert not ModelListDrop.supports_none


def test_magicgui_optional_edit(web_ui):
    from cmap import Color, Colormap
    from magicgui import widgets as mgw

    from himena.web.magicgui import NumericDTypeEdit, get_type_map, use_nicegui_app
    from himena.widgets import SubWindow

    if not hasattr(mgw, "OptionalEdit"):
        pytest.skip("magicgui<0.11 has no OptionalEdit")

    win = web_ui.add_object("abc", type=StandardType.TEXT)
    with web_ui._backend_main_window._in_staging(), use_nicegui_app():
        for annotation, options, value in [
            (bool, {}, True),
            (str, {}, "a"),
            (Color, {}, Color("red")),
            (Colormap, {}, Colormap("viridis")),
            (list[int], {}, [1, 2]),
            (list[float], {}, [1.0, 2.5]),
            (tuple[int, int], {}, (1, 2)),
            (str, {"widget_type": NumericDTypeEdit}, "int8"),
            (list[SubWindow], {}, [win]),
        ]:
            widget = get_type_map().create_widget(
                value=None, annotation=annotation | None, options=options
            )
            assert type(widget) is mgw.OptionalEdit
            assert widget.value is None
            assert not widget.inner.enabled
            widget.value = value
            assert widget.value == value
            assert widget.inner.enabled
            widget.value = None
            assert widget.value is None
            assert widget.none_checkbox.native._style["flex"] == "0 0 auto"


def test_magicgui_himena_widgets(web_ui, tmp_path):
    from cmap import Color, Colormap
    from magicgui import widgets as mgw

    from himena.web.magicgui import (
        ColorEdit,
        ColormapEdit,
        FileEdit,
        FloatEdit,
        IntEdit,
        IntListEdit,
        ModelDrop,
        SubWindowDrop,
        ToggleSwitch,
        TupleEdit,
        use_nicegui_app,
    )

    win0 = web_ui.add_object("abc", type=StandardType.TEXT, title="text")
    win1 = web_ui.add_object([[1, 2]], type=StandardType.TABLE, title="table")
    with web_ui._backend_main_window._in_staging(), use_nicegui_app():
        int_edit = IntEdit(value=3, min=0, max=10)
        float_edit = FloatEdit(value=1.5)
        int_list = IntListEdit(value=[1, 2])
        switch = ToggleSwitch(value=True, text="flag")
        color = ColorEdit(value="red")
        cmap = ColormapEdit(value="viridis")
        file_edit = FileEdit(mode="w", value=tmp_path / "a.txt")
        tup = TupleEdit(value=(1, "a"))
        win_drop = SubWindowDrop(types=[StandardType.TEXT])
        model_drop = ModelDrop()
        empty = mgw.EmptyWidget()
    assert empty.parent is None

    assert int_edit.value == 3
    el = int_edit._widget._value_el
    el.set_value("12")  # out of range
    assert el.error == "12 is larger than the maximum 10."
    el.set_value("abc")
    assert el.error == "Not an integer."
    with pytest.raises(ValueError):
        int_edit.value  # noqa: B018
    el.set_value("7")
    assert el.error is None and int_edit.value == 7
    int_edit._widget._on_arrow_key(_Event(1))
    assert int_edit.value == 8

    float_edit._widget._on_arrow_key(_Event(-1))
    assert float_edit.value == pytest.approx(1.4)
    assert int_list.value == [1, 2]
    int_list.value = [3, 4, 5]
    assert int_list.value == [3, 4, 5]
    assert switch.value is True

    assert color.value == Color("red")
    assert isinstance(cmap.value, Colormap) and cmap.value.name.endswith("viridis")
    assert file_edit.value == tmp_path / "a.txt"
    assert tup.value == (1, "a")

    assert win_drop.value is win0
    assert [c for c in win_drop.choices] == [win0]
    model_drop.value = win1
    assert model_drop.value.value is not None
    assert model_drop.value.type == StandardType.TABLE


def test_widget_type_translation():
    import inspect
    from typing import Annotated, get_args

    from himena.magicgui import SelectionEdit, SliderRangeGetter
    from himena.web.magicgui import IntEdit, to_web_widget_type, translate_signature

    def _qt_class(name):
        return type(name, (), {"__module__": "himena.qt.magicgui._x"})

    assert to_web_widget_type(_qt_class("IntEdit")) is IntEdit
    assert to_web_widget_type("himena.qt.magicgui.IntEdit") is IntEdit
    # backend-independent widgets are those of `himena.magicgui`
    assert to_web_widget_type(_qt_class("SelectionEdit")) is SelectionEdit
    assert to_web_widget_type("himena.qt.magicgui.SliderRangeGetter") is (
        SliderRangeGetter
    )
    assert to_web_widget_type(SelectionEdit) is SelectionEdit
    assert to_web_widget_type("LineEdit") == "LineEdit"
    assert to_web_widget_type(int) is int
    with pytest.raises(TypeError):
        to_web_widget_type(_qt_class("QSomething"))

    def func(
        a: Annotated[int, {"widget_type": _qt_class("IntEdit"), "min": 1}],
        b: Annotated[str, {"choices": ["x"]}],
        c: int = 0,
    ): ...

    sig = translate_signature(inspect.signature(func))
    a_typ, a_opts = get_args(sig.parameters["a"].annotation)
    assert a_typ is int and a_opts == {"widget_type": IntEdit, "min": 1}
    assert sig.parameters["b"].annotation == func.__annotations__["b"]
    assert sig.parameters["c"].default == 0


def test_parametric_window(web_ui):
    import asyncio

    from himena import WidgetDataModel
    from himena.web._parametric import WebParametricWidget
    from himena.web.magicgui import IntEdit, ToggleSwitch

    def func(a: int = 1, b: str = "x", c: bool = False) -> WidgetDataModel:
        return WidgetDataModel(value=f"{a}-{b}-{c}", type=StandardType.TEXT)

    win = web_ui.add_function(func, title="func")
    assert isinstance(widget := win.widget, WebParametricWidget)
    central = widget._central_widget
    assert isinstance(central["a"], IntEdit)
    assert isinstance(central["c"], ToggleSwitch)
    assert win.get_params() == {"a": 1, "b": "x", "c": False}
    assert win.to_model().value == {"a": 1, "b": "x", "c": False}
    central["a"].value = 4
    # "Run" button, which runs the function in a worker thread
    asyncio.run(widget._emit_run())
    assert not win.is_alive
    assert web_ui.tabs.current()[-1].to_model().value == "4-x-False"

    # errors are reported, and the window is kept
    win = web_ui.add_function(func, title="func")
    win.widget._central_widget["a"]._widget._value_el.set_value("abc")
    asyncio.run(win.widget._emit_run())
    assert win.is_alive


def test_parametric_window_preview(web_ui):
    from himena import WidgetDataModel
    from himena.web.magicgui import ToggleSwitch
    from himena.widgets import SubWindow

    def func(a: str = "a", is_previewing: bool = False) -> WidgetDataModel:
        out = "preview" if is_previewing else a
        return WidgetDataModel(value=out, type=StandardType.TEXT, title="out")

    win = web_ui.add_function(func, preview=True)
    assert not win.is_preview_enabled()
    toggle = win.widget._central_widget[-1]
    assert isinstance(toggle, ToggleSwitch)
    toggle.value = True
    assert win.is_preview_enabled()
    assert isinstance(prev := win._preview_window_ref(), SubWindow)
    assert prev.to_model().value == "preview"
    assert web_ui._backend_main_window._sub_for(prev.widget).frame._props["preview"]
    toggle.value = False
    assert not prev.is_alive
    toggle.value = True
    win._emit_btn_clicked()
    assert not win.is_alive
    assert web_ui.tabs.current()[-1].to_model().value == "a"

    # the result shown in the parametric window
    win = web_ui.add_function(func, preview=True, result_as="below")
    win.widget._central_widget[-1].value = True
    assert win.widget._result_widget is not None
    win.widget._central_widget[-1].value = False
    assert win.widget._result_widget is None


def test_user_input_dialog(web_ui):
    def command():
        return web_ui.exec_user_input_dialog(
            {"a": int, "b": str, "c": bool}, title="Input"
        )

    def accept(dialog):
        container = web_ui._backend_main_window._last_dialog_widget._magic_widget
        container["a"].value = 12
        container["b"].value = "xyz"
        dialog.submit(True)

    assert _run_with_dialog(web_ui, command, accept) == {
        "a": 12,
        "b": "xyz",
        "c": False,
    }
    assert _run_with_dialog(web_ui, command, lambda d: d.submit(False)) is None
    with pytest.raises(NotImplementedError):
        command()  # not in a command


def test_user_string_input_dialog(web_ui):
    from nicegui import ui

    def command():
        return web_ui.exec_user_string_input_dialog("Rename", "new name", default="old")

    def accept(dialog):
        line = next(e for e in dialog.descendants() if isinstance(e, ui.input))
        assert line.value == "old"
        line.set_value("new")
        dialog.submit(0)

    res = _run_with_dialog(web_ui, command, accept)
    assert res.input == "new" and res.choice is True
    res = _run_with_dialog(web_ui, command, lambda d: d.submit(None))
    assert res.choice is None


def test_backend_independent_widgets(web_ui):
    from typing import Annotated

    from himena import WidgetDataModel
    from himena.magicgui import SelectionEdit, SliderRangeGetter
    from himena.standards.model_meta import TableMeta
    from himena.utils.table_selection import SelectionType, table_selection_gui_option

    table = web_ui.add_object(
        [["1", "2"], ["3", "4"], ["5", "6"]],
        type=StandardType.TABLE,
        metadata=TableMeta(selections=[((0, 2), (1, 2))]),
    )

    def func(
        sel: Annotated[SelectionType, table_selection_gui_option(table)],
        rng: Annotated[tuple, {"widget_type": SliderRangeGetter, "getter": lambda: 3}],
    ) -> WidgetDataModel:
        return WidgetDataModel(value=f"{sel} {rng}", type=StandardType.TEXT)

    win = web_ui.add_function(func, title="func")
    central = win.widget._central_widget
    assert isinstance(sel := central["sel"], SelectionEdit)
    assert isinstance(rng := central["rng"], SliderRangeGetter)
    sel._read_btn.clicked()
    assert sel.value == ((0, 2), (1, 2))
    rng._get_value_btn_min.clicked()
    assert rng.value == (3, None)
    win._emit_btn_clicked()
    assert web_ui.tabs.current()[-1].to_model().value == "((0, 2), (1, 2)) (3, None)"


# command palette
# ------------------------------------------------------------------------------


def test_command_palette(web_ui):
    import asyncio

    backend = web_ui._backend_main_window
    palette = backend._command_palette
    token = palette._props["token"]

    def _items() -> dict[str, list]:
        return {item[1]: item for item in palette._props["items"]}

    backend._show_command_palette_impl("general")
    assert palette._props["token"] == token + 1
    assert palette._props["placeholder"] == "Search commands by name ..."
    assert _items()["Duplicate Window"][3] == 0  # no window to duplicate
    assert any(text.startswith("builtins: ") for text in _items())

    web_ui.add_object("abc", type=StandardType.TEXT)
    backend._show_command_palette_impl("general")
    assert palette._props["token"] == token + 2
    key, _, _, enabled = _items()["Duplicate Window"]
    assert enabled == 1
    asyncio.run(backend._on_palette_closed(key))
    assert len(web_ui.tabs.current()) == 2
    assert web_ui.tabs.current()[1].to_model().value == "abc"

    # closing without choosing does nothing
    backend._show_command_palette_impl("general")
    asyncio.run(backend._on_palette_closed(None))
    assert backend._palette_callback is None
    assert len(web_ui.tabs.current()) == 2

    backend._show_command_palette_impl("new")
    assert palette._props["placeholder"] == "New ..."
    key = _items()["builtins: New Text"][0]
    asyncio.run(backend._on_palette_closed(key))
    assert len(web_ui.tabs.current()) == 3

    backend._show_command_palette_impl("recent")
    assert palette._props["placeholder"] == "Open recent file ..."


def test_command_palette_by_command(web_ui):
    """The palette is opened by the command (in a worker thread)."""
    import asyncio

    backend = web_ui._backend_main_window
    palette = backend._command_palette
    token = palette._props["token"]

    async def main():
        await backend._exec_command("show-command-palette")
        for _ in range(500):
            if palette._props["token"] != token:
                return
            await asyncio.sleep(0.01)
        raise TimeoutError("The command palette was not opened.")

    asyncio.run(main())
    assert len(palette._props["items"]) > 0


def test_palette_choice(web_ui):
    import asyncio

    from himena.web import _modal

    backend = web_ui._backend_main_window
    palette = backend._command_palette

    def command():
        return backend._request_choice_dialog(
            "Choose", "which one?", [("A", 1), ("B", 2)], how="palette"
        )

    async def run(key):
        token = palette._props["token"]
        task = asyncio.ensure_future(_modal.run_with_dialogs(command))
        for _ in range(500):
            if palette._props["token"] != token:
                break
            await asyncio.sleep(0.01)
        else:
            raise TimeoutError("The command palette was not opened.")
        assert palette._props["title"] == "Choose"
        assert palette._props["message"] == "which one?"
        assert [item[1] for item in palette._props["items"]] == ["A", "B"]
        await backend._on_palette_closed(key)
        return await task

    assert asyncio.run(run(1)) == 2
    assert asyncio.run(run(None)) is None


# other built-in widgets
# ------------------------------------------------------------------------------


def _click(button):
    from nicegui import events

    for listener in button._event_listeners.values():
        if listener.type == "click":
            args = events.GenericEventArguments(
                sender=button, client=button.client, args=None
            )
            events.handle_event(listener.handler, args)


def test_html_view(web_ui):
    from himena_builtins.web.widgets import WebHtmlView

    html = "<style>b { color: red; }</style><b>bold</b><script>document.title = 'x'</script>"
    win = web_ui.add_object(html, type=StandardType.HTML)
    widget = win.widget
    assert isinstance(widget, WebHtmlView)
    # the HTML is rendered as it is, including the styles and scripts
    frame = widget._frame
    assert frame.tag == "iframe"
    # links to fragments ("#top") are of the document, not of the application page
    assert frame._props["srcdoc"] == '<base href="about:srcdoc">' + html
    sandbox = frame._props["sandbox"].split()
    assert "allow-scripts" in sandbox
    # the scripts cannot reach the application
    assert "allow-same-origin" not in sandbox
    assert "allow-top-navigation" not in sandbox
    # a viewer without any control widget
    assert not hasattr(widget, "control_widget")
    assert not win.is_editable
    model = win.to_model()
    assert model.value == html
    assert model.extension_default == ".html"
    assert model.metadata.language == "HTML"
    assert not win.is_modified

    widget.update_model(WidgetDataModel(value="<i>new</i>", type=StandardType.HTML))
    assert "<i>new</i>" in frame._props["srcdoc"]
    assert win.to_model().value == "<i>new</i>"


_BASE = '<base href="about:srcdoc">'


@pytest.mark.parametrize(
    "html, srcdoc",
    [
        ("<p>a</p>", f"{_BASE}<p>a</p>"),
        # after the head tag
        (
            '<html><HEAD lang="en"><title>t</title></HEAD></html>',
            f'<html><HEAD lang="en">{_BASE}<title>t</title></HEAD></html>',
        ),
        # not before the doctype, which would switch to the quirks mode
        ("\n<!DOCTYPE html>\n<p>a</p>", f"\n<!DOCTYPE html>{_BASE}\n<p>a</p>"),
        (
            "<!doctype html><header>h</header>",
            f"<!doctype html>{_BASE}<header>h</header>",
        ),
        # the base URL of the HTML is kept
        (
            '<head><base href="https://a.b/"></head>',
            '<head><base href="https://a.b/"></head>',
        ),
    ],
)
def test_html_srcdoc(html, srcdoc):
    from himena_builtins.web.widgets.text_previews import html_srcdoc

    assert html_srcdoc(html) == srcdoc


def test_markdown_edit(web_ui):
    from himena_builtins.web.widgets import WebMarkdownEdit

    text = "# Title\n\n- item\n\n[link](https://example.com)"
    win = web_ui.add_object(text, type=StandardType.MARKDOWN)
    widget = win.widget
    assert isinstance(widget, WebMarkdownEdit)
    preview = widget._preview
    assert "<h1>Title</h1>" in preview._props["innerHTML"]
    assert preview._props["sanitize"]
    # the preview is shown by default
    assert preview.visible and not widget._editor.visible
    assert win.to_model().value == text
    assert win.to_model().extension_default == ".md"

    control = widget.control_widget()
    control.set_view_mode("Raw")
    assert widget._editor.visible and not preview.visible
    widget._editor.set_value("## Edited")  # emulate editing in the browser
    assert win.is_modified
    control.set_view_mode("Markdown")
    assert preview.visible and not widget._editor.visible
    assert "<h2>Edited</h2>" in preview._props["innerHTML"]
    assert win.to_model().value == "## Edited"
    widget.set_modified(False)
    assert not win.is_modified


_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
    ' width="200" height="100">'
    "<style>.st0 { fill: url(#g); }</style>"
    '<defs><linearGradient id="g"/></defs>'
    '<rect class="st0" width="200" height="100"/>'
    '<use xlink:href="#g"/>'
    "</svg>"
)


def test_svg_view(web_ui):
    from himena_builtins.web.widgets import WebSvgView

    win = web_ui.add_object(_SVG, type=StandardType.SVG, title="a.svg")
    widget = win.widget
    assert isinstance(widget, WebSvgView)
    canvas = widget._canvas
    html = canvas._props["innerHTML"]
    assert canvas._props["sanitize"]
    assert html.startswith("<svg ")
    assert 'viewBox="0 0 200 100"' in html  # to be scaled to the window
    # the IDs and the styles do not conflict with other images
    prefix = widget._id_prefix
    assert f'<linearGradient id="{prefix}g">' in html
    assert f'xlink:href="#{prefix}g"' in html
    assert f".{widget._scope_class} {{.st0 {{ fill: url(#{prefix}g); }}" in html
    assert widget._scope_class in canvas.classes
    other = web_ui.add_object(_SVG, type=StandardType.SVG).widget
    assert other._id_prefix != prefix
    assert other._scope_class != widget._scope_class

    assert widget.is_valid()
    assert widget._preview.visible and not widget._editor.visible
    assert widget.size_hint() == (560, 280)
    model = win.to_model()
    assert model.value == _SVG
    assert model.extension_default == ".svg"
    assert not win.is_modified

    control = widget.control_widget()
    control.set_view_mode("Raw")
    assert widget._editor.visible and not widget._preview.visible
    widget._editor.set_value("<svg><circle r='1'")  # emulate editing in the browser
    assert win.is_modified
    control.set_view_mode("Preview")
    # the last valid image is kept
    assert not widget.is_valid()
    assert widget._invalid_label.visible
    assert widget._invalid_label._props["title"].startswith("Invalid SVG")
    assert canvas._props["innerHTML"] == html
    assert win.to_model().value == "<svg><circle r='1'"

    new = '<svg viewBox="0 0 10 20"><circle r="1"/></svg>'
    control.set_view_mode("Raw")
    widget._editor.set_value(new)
    control.set_view_mode("Preview")
    assert widget.is_valid()
    assert not widget._invalid_label.visible
    assert canvas._props["innerHTML"] == (
        '<svg viewBox="0 0 10 20"><circle r="1"></circle></svg>'
    )
    assert widget.size_hint() == (280, 560)
    widget.set_modified(False)
    assert not win.is_modified
    widget.set_editable(False)
    assert not widget.is_editable()


def test_svg_view_registered(web_ui, tmp_path):
    from himena_builtins.web.widgets import WebSvgView

    path = tmp_path / "a.svg"
    path.write_text(_SVG)
    web_ui.read_file(path)
    assert isinstance(web_ui.current_window.widget, WebSvgView)


def test_inline_svg():
    from himena_builtins.web.widgets._svg import inline_svg

    svg = (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE svg [<!ENTITY ns "http://www.w3.org/2000/svg">]>\n'
        '<svg xmlns="&ns;" xmlns:xlink="http://www.w3.org/1999/xlink"'
        ' xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
        ' width="72pt" height="36pt" onload="alert(1)">'
        '<inkscape:namedview id="nv"/>'
        '<clipPath id="c"><rect width="1" height="1"/></clipPath>'
        "<g clip-path=\"url(#c)\" style=\"fill: url('#c')\" inkscape:label=\"x\">"
        '<a href=" javascript:alert(1)"><text xml:space="preserve">a &lt; b</text></a>'
        '<a href="https://example.com"><text>link</text></a>'
        "</g><script>alert(1)</script>tail</svg>"
    )
    assert inline_svg(svg, "p-", ".s") == (
        # entities are resolved, and the view box is added (pt to px)
        '<svg width="72pt" height="36pt" viewBox="0 0 96 48">'
        # the elements and attributes of unknown namespaces are removed
        '<clipPath id="p-c"><rect width="1" height="1"></rect></clipPath>'
        '<g clip-path="url(#p-c)" style="fill: url(#p-c)">'
        # scripts are removed
        '<a><text xml:space="preserve">a &lt; b</text></a>'
        '<a href="https://example.com"><text>link</text></a>'
        "</g>tail</svg>"
    )
    # the view box is kept as is
    assert inline_svg('<svg viewBox="0,0,1,2" width="5"/>', "p-", ".s") == (
        '<svg viewBox="0,0,1,2" width="5"></svg>'
    )
    with pytest.raises(ValueError):
        inline_svg("<svg>", "p-", ".s")
    with pytest.raises(ValueError):
        inline_svg("<html></html>", "p-", ".s")


@pytest.mark.parametrize(
    "css, scoped",
    [
        ("rect {fill: red}", ".s {rect {fill: red}\n}"),
        ("/* a { } */ a, b > c {x: 1}", ".s { a, b > c {x: 1}\n}"),
        ("a {content: '}'} b {x: 1}", ".s {a {content: '}'} b {x: 1}\n}"),
        ("@media print { a {x: 1} }", ".s {@media print { a {x: 1} }\n}"),
        # the rules for the whole page are removed
        ("@import url(x.css); a {x: 1}", ".s { a {x: 1}\n}"),
        # the rules that cannot be nested are left at the top level
        ("@font-face {font-family: f} a {x: 1}", "@font-face {font-family: f}.s { a {x: 1}\n}"),
        ("", ""),
    ],
)
def test_scope_css(css, scoped):
    from himena_builtins.web.widgets._svg import scope_css

    assert scope_css(css, ".s") == scoped


def test_json_edit(web_ui):
    import json

    from himena_builtins.web.widgets import WebJsonEdit

    text = '{\n    "a": 1,\n    "b": [1, 2]\n}\n'
    win = web_ui.add_object(text, type=StandardType.JSON, title="a.json")
    widget = win.widget
    assert isinstance(widget, WebJsonEdit)
    editor = widget._editor
    # the text is not reformatted by just opening it
    assert editor.properties["content"] == {"text": text}
    assert editor.properties["indentation"] == 4
    model = win.to_model()
    assert model.value == text
    assert model.type == StandardType.JSON
    assert model.extension_default == ".json"
    assert model.metadata.language == "JSON"
    assert model.metadata.spaces == 4
    assert not win.is_modified

    # emulate editing in the tree mode (the editor sends the parsed JSON)
    _emit(editor, "content_change", {"content": {"json": {"a": 2, "b": [1]}}})
    assert win.is_modified
    assert win.to_model().value == '{\n    "a": 2,\n    "b": [\n        1\n    ]\n}\n'
    widget.set_modified(False)
    assert not win.is_modified
    # emulate editing in the text mode
    _emit(editor, "content_change", {"content": {"text": '{"a": 3}'}})
    assert win.to_model().value == '{"a": 3}'
    assert win.is_modified

    # the content sent to the browser is kept up to date
    widget.set_editable(False)
    assert not widget.is_editable()
    assert editor.properties == {
        "content": {"text": '{"a": 3}'},
        "indentation": 4,
        "readOnly": True,
    }
    widget.set_editable(True)
    assert widget.is_editable()

    # invalid JSON can be opened as is (the editor offers to repair it)
    win = web_ui.add_object('{"a": 1,', type=StandardType.JSON)
    assert win.to_model().value == '{"a": 1,'

    # minified JSON stays minified
    win = web_ui.add_object('{"a": [1, 2]}', type=StandardType.JSON)
    _emit(win.widget._editor, "content_change", {"content": {"json": {"a": [1]}}})
    assert win.to_model().value == '{"a": [1]}'

    # other values are converted to JSON text
    win = web_ui.add_object({"x": [1, None]}, type=StandardType.JSON)
    assert json.loads(win.to_model().value) == {"x": [1, None]}


def test_guess_json_indent():
    from himena_builtins.web.widgets.json_edit import _guess_indent

    assert _guess_indent('{\n  "a": 1\n}') == 2
    assert _guess_indent('{\n\t"a": 1\n}') == "\t"
    assert _guess_indent('{"a": 1}') is None
    assert _guess_indent("[\n1\n]") is None
    assert _guess_indent("") == 2


@pytest.mark.parametrize(
    "text, url",
    [
        ("8000", "http://localhost:8000/"),
        (" 8888/lab?x=1 ", "http://localhost:8888/lab?x=1"),
        (":5000", "http://localhost:5000/"),
        ("localhost:8050/#/page", "http://localhost:8050/#/page"),
        ("127.0.0.1:6006", "http://127.0.0.1:6006/"),
        ("[::1]:8000", "http://[::1]:8000/"),
        ("https://[::1]:8443/a", "https://[::1]:8443/a"),
        ("http://app.localhost", "http://app.localhost/"),
        ("example.com", "https://example.com/"),
        ("example.com:8080/docs", "https://example.com:8080/docs"),
        ("http://192.168.0.1:8000", "http://192.168.0.1:8000/"),
        ("HTTPS://Example.com/A", "https://Example.com/A"),
    ],
)
def test_normalize_url(text, url):
    from himena_builtins.web.widgets.url import normalize_url

    assert normalize_url(text) == url


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "javascript:alert(1)",
        "data:text/html,<p>hi</p>",
        "file:///C:/a.html",
        "ftp://localhost/",
        "http://",
        "localhost:port",
    ],
)
def test_normalize_url_error(text):
    from himena_builtins.web.widgets.url import normalize_url

    with pytest.raises(ValueError):
        normalize_url(text)


def test_url_view(web_ui):
    from himena.plugins import AppActionRegistry
    from himena_builtins.web.widgets import WebUrlView

    # the command is shown in the "New" menu, and is enabled only in the web backend
    backend = web_ui._backend_main_window
    file_menu = backend._menubar._props["menus"][0]
    new_menu = next(c for c in file_menu["children"] if c.get("title") == "New ...")
    action = AppActionRegistry.instance()._actions["builtins:open-url"]
    assert action.title in [c.get("title") for c in new_menu["children"]]
    assert action.enablement.eval({"backend": "web"})
    assert not action.enablement.eval({"backend": "qt"})

    # an empty page is opened in a new tab
    web_ui.exec_action("builtins:open-url")
    assert len(web_ui.tabs) == 1
    tab = web_ui.tabs[0]
    assert tab.is_single_window
    win = tab[0]
    view = win.widget
    assert isinstance(view, WebUrlView)
    frame = view._frame
    control = view.control_widget()
    assert view.url == ""
    assert "src" not in frame._props
    assert not frame.visible and view._hint.visible
    assert control.url_edit.value == ""
    assert control.url_edit._props["autofocus"]
    assert win.to_model().value == ""
    view.reload()  # nothing to reload
    assert "key" not in frame._props

    # the URL is entered in the address bar
    control.url_edit.set_value("8888/lab")
    control._on_enter()
    assert view.url == frame._props["src"] == "http://localhost:8888/lab"
    assert control.url_edit.value == "http://localhost:8888/lab"
    assert not control.url_edit._props["autofocus"]
    assert frame.visible and not view._hint.visible
    assert "allow-scripts" in frame._props["sandbox"].split()
    # the page in the frame cannot navigate the application away
    assert "allow-top-navigation" not in frame._props["sandbox"]
    model = win.to_model()
    assert model.value == "http://localhost:8888/lab"
    assert model.type == StandardType.URL
    assert model.title == "localhost:8888/lab"
    assert not win._need_ask_save_before_close()

    # pages of other hosts
    control.url_edit.set_value("example.com/docs")
    control._on_enter()
    assert view.url == frame._props["src"] == "https://example.com/docs"
    control.url_edit.set_value("javascript:alert(1)")
    with pytest.raises(ValueError):
        control._on_enter()
    assert view.url == frame._props["src"] == "https://example.com/docs"

    # reloading creates a new frame
    key = frame._props.get("key")
    view.reload()
    assert frame._props["key"] != key

    # an empty URL clears the page
    control.url_edit.set_value("")
    control._on_enter()
    assert view.url == ""
    assert "src" not in frame._props
    assert not frame.visible and view._hint.visible

    # opened as a sub-window
    win = web_ui.add_object("http://127.0.0.1:8000", type=StandardType.URL)
    assert isinstance(win.widget, WebUrlView)
    assert win.widget.url == "http://127.0.0.1:8000/"
    with pytest.raises(ValueError):
        win.widget.update_model(
            WidgetDataModel(value="javascript:alert(1)", type=StandardType.URL)
        )


def test_read_url_file(web_ui, tmp_path):
    from himena_builtins.web.widgets import WebUrlView

    path = tmp_path / "page.url"
    path.write_text("[InternetShortcut]\nURL=https://example.com/a\n")
    web_ui.read_file(path)
    tab = web_ui.tabs.current()
    assert tab.is_single_window
    assert isinstance(tab[0].widget, WebUrlView)
    assert tab[0].widget.url == "https://example.com/a"


def test_dict_view(web_ui):
    from himena_builtins.web.widgets import WebDictView

    win = web_ui.add_object({"a": 1, "b": "xyz", "c": 2.5}, type=StandardType.DICT)
    view = win.widget
    assert isinstance(view, WebDictView)
    table = view._table
    assert not table._props["colHeader"]
    assert table._props["rowLabels"] == ["a", "b", "c"]
    assert table.data_shape == (3, 1)
    assert view._get_cells(0, 3, 0, 1) == [["1"], ["xyz"], ["2.5000"]]
    model = win.to_model()
    assert model.type == StandardType.DICT
    assert model.extension_default == ".json"
    assert model.value == {"a": 1, "b": "xyz", "c": 2.5}
    assert not view.is_editable()
    with pytest.raises(TypeError):
        view.update_model(WidgetDataModel(value=[1, 2], type=StandardType.DICT))


def test_function_edit(web_ui):
    from functools import partial

    from himena.standards.model_meta import FunctionMeta
    from himena_builtins.web.widgets import WebFunctionEdit

    win = web_ui.add_object(_sample_function, type=StandardType.FUNCTION)
    widget = win.widget
    assert isinstance(widget, WebFunctionEdit)
    assert widget._code.value.startswith("def _sample_function(")
    assert widget._code._props["language"] == "Python"
    assert not widget._code.enabled  # read-only
    model = win.to_model()
    assert model.value is _sample_function
    assert isinstance(model.metadata, FunctionMeta)
    assert model.metadata.source_code.startswith("def _sample_function(")
    control = widget.control_widget()
    assert control._type_label.text == "builtins.function"

    pfunc = partial(_sample_function, 1, c=3)
    win = web_ui.add_object(pfunc, type=StandardType.FUNCTION)
    widget = win.widget
    params = widget._parameter_widgets
    assert [p.label() for p in params] == ["a", "c"]
    assert [p.value() for p in params] == [1, 3]
    assert win.to_model().value is pfunc
    assert (
        widget.control_widget()._type_label.text
        == "functools.partial of builtins.function"
    )
    widget.set_editable(False)
    assert not widget.is_editable()
    assert not any(p._value_edit.enabled for p in params)

    # without source code
    win = web_ui.add_object(print, type=StandardType.FUNCTION)
    assert win.widget._code.value == repr(print)
    assert win.to_model().metadata.source_code is None


def _sample_function(a, b=2, c=0):
    return a + b + c


def test_dataframe_plot_view(web_ui):
    pytest.importorskip("matplotlib")
    import numpy as np

    from himena.standards import plotting as hplt
    from himena.standards.model_meta import DataFramePlotMeta
    from himena_builtins.web.widgets import WebDataFramePlotView

    df = {"x": np.arange(5), "y": np.arange(5) ** 2, "z": np.arange(5) * 3}
    win = web_ui.add_object(df, type=StandardType.DATAFRAME_PLOT)
    widget = win.widget
    assert isinstance(widget, WebDataFramePlotView)
    assert widget.control_widget() is widget.table_widget.control_widget()
    plot_models = widget.plot_widget._plot_models
    assert isinstance(plot_models, hplt.SingleAxes)
    lines = plot_models.axes.models
    assert [line.name for line in lines] == ["y", "z"]
    assert len(widget.plot_widget.figure.axes[0].lines) == 2
    # the toolbar of the plot is shown above the plot
    right = widget.plot_widget.parent_slot.parent
    assert right.default_slot.children == [
        widget.plot_widget.control_widget(),
        widget.plot_widget,
    ]

    # selecting the column "z" dims the other line
    table = widget.table_widget.table
    table.set_selections([(slice(0, 5), slice(2, 3))])
    assert [line.edge.alpha for line in lines] == [0.4, 1.0]
    table.set_selections([(slice(0, 1), slice(0, 1))])
    assert [line.edge.alpha for line in lines] == [1.0, 1.0]

    model = win.to_model()
    assert model.type == StandardType.DATAFRAME_PLOT
    assert isinstance(model.metadata, DataFramePlotMeta)
    assert model.metadata.plot_color_cycle[0].lower() == "#1f77b4"  # tab10
    assert list(model.value.keys()) == ["x", "y", "z"]

    # scatter plot of a single column
    meta = DataFramePlotMeta(plot_type="scatter")
    win = web_ui.add_object(
        {"y": np.arange(3)}, type=StandardType.DATAFRAME_PLOT, metadata=meta
    )
    models = win.widget.plot_widget._plot_models.axes.models
    assert len(models) == 1 and isinstance(models[0], hplt.Scatter)


def test_basic_widgets_are_registered():
    from himena.plugins.install import _install_one

    result = _install_one("himena_builtins.widget_impl.basic", False, "web")
    assert result is not None and result.error is None


def _emit(element, event_type: str, args):
    """Simulate an event emitted by the element in the browser."""
    from nicegui import events

    for listener in list(element._event_listeners.values()):
        if listener.type == event_type:
            ev = events.GenericEventArguments(
                sender=element, client=element.client, args=args
            )
            events.handle_event(listener.handler, ev)


def test_image_view(web_ui):
    import numpy as np
    from PIL import Image

    from himena.standards import roi
    from himena.standards.model_meta import DimAxis, ImageMeta
    from himena_builtins.web.widgets import WebImageView

    arr = np.arange(2 * 32 * 48, dtype=np.uint16).reshape(2, 32, 48)
    axes = [
        DimAxis(name="t"),
        DimAxis(name="y"),
        DimAxis(name="x", scale=0.5, unit="um"),
    ]
    rois = roi.RoiListModel(
        items=[roi.RectangleRoi(x=1, y=2, width=3, height=4, name="r0")],
        indices=np.array([[1]], dtype=np.int32),
        axis_names=["t"],
    )
    win = web_ui.add_object(
        arr,
        type=StandardType.IMAGE,
        metadata=ImageMeta(axes=axes, rois=rois),
        title="img",
    )
    view = win.widget
    assert isinstance(view, WebImageView)
    image = view.image
    # the slice is shown as a gray PIL image, which is sent as a file
    assert isinstance(image.source, Image.Image)
    assert image.source.size == (48, 32)
    assert image.source.mode == "L"
    assert not image._props["src"].startswith("data:")
    assert view.dims_slider.count() == 1
    assert view.dims_slider.axis_names() == ["t"]
    assert view.current_channel().clim == (0, 32 * 48 - 1)

    # slider
    src_0 = image._props["src"]
    view.set_indices(1)
    assert view.dims_slider.value() == (1,)
    assert image._props["src"] != src_0

    # hover: the element of 96x80 px shows the image at 2x, with margins of 8 px in y
    _emit(image, "mousemove", [7.0, 12.4, 96.0, 80.0])
    info = view.control_widget()._hover_info.text
    assert info.startswith("x=3 (1.50 um), y=2 (2.0)")
    assert f"value={32 * 48 + 2 * 48 + 3}" in info
    _emit(image, "mousemove", [7.0, 2.0, 96.0, 80.0])  # in the margin
    assert view.control_widget()._hover_info.text.startswith("(2, 32, 48), uint16")
    _emit(image, "mousemove", [7.0, 12.4, 96.0, 80.0])
    _emit(image, "mouseleave", None)
    assert view.control_widget()._hover_info.text.startswith("(2, 32, 48), uint16")

    # interpolation
    assert "himena-pixelated" in image.classes
    view.control_widget()._toggle_interpolation()
    assert "himena-pixelated" not in image.classes

    # round trip (ROIs are not shown, but kept in the model)
    model = win.to_model()
    assert model.metadata.current_indices == (1, None, None)
    assert [a.name for a in model.metadata.axes] == ["t", "y", "x"]
    assert model.metadata.interpolation == "linear"
    assert [r.name for r in model.metadata.unwrap_rois()] == ["r0"]
    win2 = web_ui.add_data_model(model)
    view2 = win2.widget
    assert view2.dims_slider.value() == (1,)
    assert view2.current_channel().clim == view.current_channel().clim
    assert "himena-pixelated" not in view2.image.classes
    assert [r.name for r in win2.to_model().metadata.unwrap_rois()] == ["r0"]


def test_image_view_channels(web_ui):
    import numpy as np

    from himena.standards.model_meta import ImageMeta
    from himena_builtins.web.widgets import WebImageView

    arr = np.zeros((3, 8, 10), dtype=np.float32)
    arr[0] = 1.0
    arr[1, 2:4] = 2.0
    win = web_ui.add_object(
        arr, type=StandardType.IMAGE, metadata=ImageMeta(channel_axis=0)
    )
    view = win.widget
    assert isinstance(view, WebImageView)
    ctrl = view.control_widget()
    assert ctrl._chn_mode.value == "Comp."
    assert len(ctrl._chn_switches) == 3
    assert [ch.colormap.name for ch in view._channels] == [
        "cmap:green", "cmap:magenta", "cmap:cyan"
    ]  # fmt: skip
    assert all(im.visible for im in view._current_image_slices)
    ctrl.toggle_channel(2)
    assert [im.visible for im in view._current_image_slices] == [True, False, True]
    ctrl.toggle_channel(0)
    assert all(im.visible for im in view._current_image_slices)
    ctrl._chn_mode.set_value("Mono")
    assert [im.visible for im in view._current_image_slices] == [True, False, False]
    view.set_indices(1)
    assert [im.visible for im in view._current_image_slices] == [False, True, False]
    ctrl._chn_mode.set_value("Gray")
    assert ctrl.is_gray_mode()
    model = win.to_model()
    assert model.metadata.channel_axis == 0
    assert len(model.metadata.channels) == 3

    # RGB
    rgb = np.zeros((8, 10, 3), dtype=np.uint8)
    rgb[..., 0] = 255
    win = web_ui.add_object(
        rgb, type=StandardType.IMAGE, metadata=ImageMeta(is_rgb=True)
    )
    view = win.widget
    ctrl = view.control_widget()
    assert ctrl._chn_mode.value == "Color"
    assert not ctrl._chn_vis.visible
    assert view.dims_slider.count() == 0
    assert view.image.source.size == (10, 8)
    assert view.image.source.mode == "RGB"
    model = win.to_model()
    assert model.metadata.is_rgb
    assert len(model.metadata.axes) == 3

    # complex
    cpx = np.ones((4, 5), dtype=np.complex64) * (3 + 4j)
    win = web_ui.add_object(cpx, type=StandardType.IMAGE)
    ctrl = win.widget.control_widget()
    assert ctrl._cmp_mode.visible
    assert win.widget.current_channel().clim == (5.0, 5.0)


def test_image_conversion():
    import numpy as np
    from cmap import Colormap

    from himena_builtins._image_utils import ChannelInfo
    from himena_builtins.web.widgets._image import apply_colormap, to_pil_image

    rng = np.random.default_rng(0)
    for arr, clim in [
        (rng.integers(0, 4000, (16, 20)).astype(np.uint16), (100.0, 3000.0)),
        (rng.normal(0, 1, (16, 20)).astype(np.float32), (-1.5, 2.0)),
    ]:
        for name in ["gray", "viridis", "cmap:magenta"]:
            ch = ChannelInfo(name="", clim=clim, colormap=Colormap(name))
            expected = ch.transform_image_2d(arr, np.abs)
            np.testing.assert_array_equal(
                apply_colormap(arr, clim, Colormap(name)), expected
            )
    nan = np.array([[np.nan, 1.0]])
    assert apply_colormap(nan, (0, 1), Colormap("gray")).tolist() == [
        [[0, 0, 0, 0], [255, 255, 255, 255]]
    ]
    assert apply_colormap(nan, (1, 1), Colormap("gray")) is None

    # channels are reduced, and the PNG is compressed fast
    rgba = np.full((4, 5, 4), 255, dtype=np.uint8)
    assert to_pil_image(rgba).mode == "L"
    rgba[0, 0, 0] = 0
    assert to_pil_image(rgba).mode == "RGB"
    rgba[0, 0, 3] = 0
    img = to_pil_image(rgba)
    assert img.mode == "RGBA"
    assert img.encoderinfo == {"compress_level": 1}


def test_image_label_view(web_ui):
    import numpy as np

    from himena_builtins.web.widgets import WebImageLabelView

    labels = np.zeros((10, 12), dtype=np.uint8)
    labels[2:5, 3:6] = 1
    labels[6:8, 1:9] = 2
    win = web_ui.add_object(labels, type=StandardType.IMAGE_LABELS)
    view = win.widget
    assert isinstance(view, WebImageLabelView)
    assert view.image.source.mode == "RGBA"
    rgba = view._composite(view._current_image_slices)
    assert rgba[0, 0, 3] == 0
    assert rgba[3, 4, 3] == round(255 * 0.6)
    view.control_widget()._opacity.set_value(1.0)
    rgba = view._composite(view._current_image_slices)
    assert rgba[3, 4, 3] == 255
    assert win.to_model().type == StandardType.IMAGE_LABELS


def test_image_widgets_are_registered():
    from himena.plugins.install import _install_one

    result = _install_one("himena_builtins.widget_impl.image", False, "web")
    assert result is not None and result.error is None
    # ROIs are not supported in the web backend
    assert _install_one("himena_builtins.widget_impl.rois", False, "web") is None


def test_settings_dialog(web_ui):
    from app_model.types import KeyBinding
    from nicegui import json as ng_json

    from himena.web.settings import SettingsDialog, show_settings_dialog

    web_ui.app_profile.model_copy(
        update={"startup_commands": [("new-tab", {"x": 1})]}
    ).save()
    dialog = show_settings_dialog(web_ui)
    assert isinstance(dialog, SettingsDialog)
    assert dialog.tab_names == [
        "Appearance",
        "Plugins",
        "Startup",
        "Keybindings",
        "Configurations",
        "Warnings",
    ]
    for name in dialog.tab_names:
        assert dialog.select(name) is dialog.panel(name)
    # all the elements can be sent to the browser
    for element in list(web_ui._backend_main_window._client.elements.values()):
        ng_json.dumps(element._to_dict())

    # appearance
    dialog.panel("Appearance").set_theme("dark-green")
    assert web_ui.theme.name == "dark-green"
    assert web_ui.app_profile.theme == "dark-green"

    # keybindings (the text depends on the OS, e.g. "Control+Option+K" on macOS)
    ctrl_alt_k = KeyBinding.from_str("Ctrl+Alt+K")
    edit = dialog.panel("Keybindings")
    edit.select_command("open-file")
    assert edit.selected_command_id() == "open-file"
    edit.record(ctrl_alt_k.to_text())
    edit.apply_pending()
    kbd = web_ui.model_app.keybindings.get_keybinding("open-file")
    assert kbd.keybinding == ctrl_alt_k
    assert web_ui.app_profile.keybinding_overrides
    # the browser reports the physical modifiers on any OS
    assert "Ctrl+Alt+KeyK" in web_ui._backend_main_window._menubar._props["keymap"]
    edit.restore_default()
    assert not web_ui.app_profile.keybinding_overrides
    kbd = web_ui.model_app.keybindings.get_keybinding("open-file")
    assert kbd.keybinding != ctrl_alt_k

    # plugin configurations
    configs = dialog.panel("Configurations")
    assert "builtins:WebSpreadsheet" in configs._groups
    configs.filter_configs("no-such-config-xyz")
    assert not any(configs.is_visible(key) for key in configs._groups)
    configs.filter_configs("")
    assert all(configs.is_visible(key) for key in configs._groups)

    # startup commands
    startup = dialog.panel("Startup")
    assert startup.text == "new-tab"
    startup.set_text("new-tab\n\n unknown-command-xyz \n")
    startup.apply_changes()
    assert "unknown-command-xyz" in startup._msg.text
    assert web_ui.app_profile.startup_commands == [
        ("new-tab", {"x": 1}),
        ("unknown-command-xyz", None),
    ]
    startup.set_text("new-tab\n")
    startup.apply_changes()
    assert web_ui.app_profile.startup_commands == [("new-tab", {"x": 1})]

    # warning filters
    warnings_panel = dialog.panel("Warnings")
    row = warnings_panel.add_filter()
    row.message.set_value("abc(")  # invalid regex
    warnings_panel.apply_changes()
    assert web_ui.app_profile.warning_filters == []
    row.message.set_value("abc")
    row.category.set_value("UserWarning")
    warnings_panel.apply_changes()
    assert len(web_ui.app_profile.warning_filters) == 1

    # plugins
    plugins = dialog.panel("Plugins")
    assert "himena_builtins.new" in plugins.plugin_list()
    plugins.set_checked("himena_builtins.new", False)
    assert "himena_builtins.new" not in plugins.plugin_list()
    plugins.apply_changes()
    assert "himena_builtins.new" not in web_ui.app_profile.plugins

    # open the JSON file of the profile
    dialog.open_json()
    assert len(list(web_ui.iter_windows())) == 1


def test_output_command_shared_by_backends():
    # Commands are registered in the registry shared by all the main windows. The Qt
    # and the web plugins share one registration of the command, so that both can be
    # installed in the same process (e.g. when the Qt tests run before these tests).
    import himena_builtins.qt.output as qt_output
    import himena_builtins.web.output as web_output
    from himena.plugins import AppActionRegistry

    assert qt_output.install_output_widget is web_output.install_output_widget
    assert "builtins:output" in AppActionRegistry.instance()._actions


def test_output_widget(web_ui):
    import logging

    from himena_builtins._output import OutputConfig
    from himena_builtins.web.output._widget import OutputInterface, WebLogView

    root = logging.getLogger()
    orig_stdout = sys.stdout
    orig_handlers = root.handlers.copy()
    orig_level = root.level
    try:
        web_ui.exec_action("builtins:output")
        dock = web_ui.dock_widgets[0]
        interf = dock.widget
        assert isinstance(interf, OutputInterface)
        widget = interf._widget
        assert sys.stdout is interf._stdout_stream
        assert root.handlers == [interf]

        # stdout (lines are not split by `print` calls)
        print("Hello")
        print("a", end="")
        print("b")
        print()
        assert widget._stdout.lines() == ["Hello", "ab", ""]

        # logging (one entry for one record)
        interf.update_configs(OutputConfig(format="%(levelname)s\n%(message)s"))
        logging.getLogger("test").warning("Hello")
        logging.getLogger("test").info("World")
        assert widget._logger.lines() == ["WARNING\nHello", "INFO\nWorld"]
        first = widget._logger.default_slot.children[0]
        assert "himena-log-warning" in first.classes

        # log level
        widget._log_level.set_value("ERROR")
        assert root.level == logging.ERROR
        logging.getLogger("test").warning("not shown")
        assert len(widget._logger.lines()) == 2
        widget._log_level.set_value("INFO")

        # log filter (logger name)
        widget._log_filter.set_value("himena")
        logging.getLogger("test").warning("not shown")
        logging.getLogger("himena.xyz").warning("shown")
        assert widget._logger.lines()[2:] == ["WARNING\nshown"]
        widget._log_filter.set_value("")
        assert not interf.filters

        # output during the update of the widget is not sent to the widget
        interf._updating.value = True
        print("not shown")
        logging.getLogger("test").warning("not shown")
        interf._updating.value = False
        assert widget._stdout.lines() == ["Hello", "ab", ""]
        assert len(widget._logger.lines()) == 3

        # logging.config.dictConfig closes all the existing handlers
        interf.close()
        assert sys.stdout is interf._stdout_stream
        assert interf in root.handlers

        # stdout and the handlers are restored when the widget is deleted
        del web_ui.dock_widgets[0]
        assert sys.stdout is orig_stdout
        assert root.handlers == orig_handlers
    finally:
        sys.stdout = orig_stdout
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in orig_handlers:
            root.addHandler(handler)
        root.setLevel(orig_level)

    # max lines
    with web_ui._backend_main_window._in_staging():
        view = WebLogView(max_lines=3)
    view.write("a\nb\nc\nd")
    assert view.lines() == ["b", "c", "d"]
    view.write("\ne\n")  # "d" was not finished by a newline
    view.add_entry("f\ng")
    assert view.lines() == ["d", "e", "f\ng"]
    view.clear()
    assert view.lines() == []


def test_js_key_to_keybinding():
    from app_model.types import KeyBinding

    from himena.web.settings._keybind_edit import js_key_to_keybinding

    def as_text(key: str) -> str:
        # the text depends on the OS, e.g. "Control+K" on macOS
        return KeyBinding.from_str(key).to_text()

    assert js_key_to_keybinding("KeyK", ctrl=True) == as_text("Ctrl+K")
    assert js_key_to_keybinding("Digit1", shift=True, alt=True) == as_text(
        "Shift+Alt+1"
    )
    assert js_key_to_keybinding("ArrowUp") == as_text("Up")
    assert js_key_to_keybinding("F5") == "F5"
    assert js_key_to_keybinding("NoSuchKey") is None
    # the text is parsed back to the same keybinding on any OS
    text = js_key_to_keybinding("KeyK", ctrl=True, alt=True, meta=True)
    assert KeyBinding.from_str(text) == KeyBinding.from_str("Ctrl+Alt+Meta+K")


def test_record_chord_keybinding(web_ui):
    from types import SimpleNamespace

    from app_model.types import KeyBinding

    from himena.web.settings import show_settings_dialog
    from himena.web.settings._keybind_edit import CHORD_INTERVAL_MS

    def as_text(key: str) -> str:
        # the text depends on the OS, e.g. "Control+K" on macOS
        return KeyBinding.from_str(key).to_text()

    edit = show_settings_dialog(web_ui).panel("Keybindings")
    edit.select_command("open-file")

    def press(code: str, time: float, **mods):
        edit._on_key(SimpleNamespace(args={"code": code, "time": time, **mods}))

    # the second keys pressed soon after the first make a chord
    press("KeyK", 1000.0, ctrl=True)
    assert edit._pending == as_text("Ctrl+K")
    press("ControlLeft", 1500.0, ctrl=True)
    assert edit._recorder.value == as_text("Ctrl+K") + " Ctrl+"
    press("KeyO", 1500.0 + CHORD_INTERVAL_MS - 1, ctrl=True)
    chord = as_text("Ctrl+K Ctrl+O")
    assert edit._pending == chord
    assert edit._recorder.value == chord
    # chords have at most two parts
    press("KeyP", 2500.0, ctrl=True)
    assert edit._pending == as_text("Ctrl+P")
    # a key pressed later starts a new keybinding
    press("KeyQ", 2500.0 + CHORD_INTERVAL_MS + 1, ctrl=True)
    assert edit._pending == as_text("Ctrl+Q")
    # no time (older frontend) does not make a chord
    press("KeyR", None, ctrl=True)  # type: ignore
    assert edit._pending == as_text("Ctrl+R")

    press("KeyK", 10000.0, ctrl=True)
    press("F2", 10100.0)
    edit.apply_pending()
    kbd = web_ui.model_app.keybindings.get_keybinding("open-file")
    assert kbd.keybinding == KeyBinding.from_str("Ctrl+K F2")
    assert web_ui.app_profile.keybinding_overrides[-1].key == as_text("Ctrl+K F2")
    keymap = web_ui._backend_main_window._menubar._props["keymap"]
    assert "Ctrl+KeyK F2" in keymap
    edit.restore_default()
    assert "Ctrl+KeyK F2" not in web_ui._backend_main_window._menubar._props["keymap"]


def test_excel_edit(web_ui):
    from himena.standards.model_meta import DictMeta
    from himena_builtins.web.widgets import WebExcelEdit

    win = web_ui.add_object(
        {"a": [["1", "2"], ["3", "4"]], "b": [["x"]]},
        type=StandardType.EXCEL,
        title="book",
        metadata=DictMeta(current_tab="b"),
    )
    excel = win.widget
    assert isinstance(excel, WebExcelEdit)
    assert excel.sheet_names() == ["a", "b"]
    assert excel.current_index() == 1
    assert not excel.is_modified()
    model = win.to_model()
    assert model.type == StandardType.EXCEL
    assert list(model.value) == ["a", "b"]
    assert model.value["a"].tolist() == [["1", "2"], ["3", "4"]]
    assert model.metadata.current_tab == "b"

    # sheets
    excel.add_new_tab()
    assert excel.sheet_names() == ["a", "b", "Sheet-3"]
    assert excel.current_index() == 2
    assert excel.is_modified()
    excel.rename_sheet(2, "c")
    with pytest.raises(ValueError):
        excel.rename_sheet(2, "a")
    assert excel.sheet_names() == ["a", "b", "c"]
    excel.remove_sheet(2)
    assert excel.sheet_names() == ["a", "b"]
    assert excel.current_index() == 1
    excel.set_modified(False)

    # edit the cell from the control widget
    excel.set_current_index(0)
    sheet = excel.current_sheet()
    sheet.table.table.set_selections([], current=(1, 0))
    control = excel.control_widget()
    control._update_value()
    assert control.value_edit.value == "3"
    control.value_edit.set_value("30")
    control.commit_value()
    assert win.to_model().value["a"].tolist() == [["1", "2"], ["30", "4"]]
    assert excel.is_modified()
    excel.set_modified(False)
    assert not excel.is_modified()

    # tabs are drag sources
    listeners = excel.sheets[0].tab._event_listeners.values()
    assert any(listener.type == "pointerdown" for listener in listeners)

    excel.set_editable(False)
    assert not excel.is_editable()
    assert not excel._add_btn.enabled


def test_excel_drag_and_drop(web_ui):
    import asyncio

    from himena.web._drag import ACCEPT_CLASS, drag_manager_for

    backend = web_ui._backend_main_window
    manager = drag_manager_for(backend._client)
    book = web_ui.add_object(
        {"a": [["1", "2"]], "b": [["x"]]}, type=StandardType.EXCEL, title="book"
    )
    table = web_ui.add_object([["5", "6"]], type=StandardType.TABLE, title="t")
    book_frame = backend._sub_for(book._frontend_widget()).frame
    table_frame = backend._sub_for(table._frontend_widget()).frame

    # drag the table window to the Excel window
    backend._on_window_drag_started(backend._sub_for(table._frontend_widget()))
    assert manager.source.window is table
    assert ACCEPT_CLASS in book_frame.classes
    assert ACCEPT_CLASS not in table_frame.classes
    asyncio.run(manager.drop({"kind": "element", "id": book_frame.id}))
    assert manager.source is None
    assert ACCEPT_CLASS not in book_frame.classes
    assert book.widget.sheet_names() == ["a", "b", "t"]
    assert not table.is_alive  # input is deleted

    # drag a sheet to the empty space of the tab
    source = book.widget._drag_source(book.widget.sheets[1])
    assert source.type == StandardType.TABLE
    manager.start(source)
    assert ACCEPT_CLASS not in book_frame.classes  # dragged from the window
    asyncio.run(manager.drop({"kind": "area", "x": 300, "y": 200}))
    new_win = web_ui.current_window
    assert new_win is not book
    assert new_win.model_type() == StandardType.TABLE
    assert new_win.to_model().value.tolist() == [["x"]]
    rect = new_win.rect
    assert rect.left == 300 - rect.width // 2
    assert book.is_alive
    assert book.to_model().workflow  # the sheet was dragged by a command
    steps = new_win.to_model().workflow.steps
    assert steps[-1].command_id == "builtins:QDictOfWidgetEdit:select-tab"

    # drag a sheet to a new tab
    manager.start(book.widget._drag_source(book.widget.sheets[0]))
    asyncio.run(manager.drop({"kind": "newtab"}))
    assert len(web_ui.tabs) == 2
    assert web_ui.tabs[1][0].to_model().value.tolist() == [["1", "2"]]


def _lazy_text(calls: list, text: str, title: str):
    def _load():
        calls.append(title)
        return WidgetDataModel(value=text, type=StandardType.TEXT, title=title)

    return WidgetDataModel(value=_load, type=StandardType.LAZY, title=title)


def test_model_stack(web_ui):
    from himena_builtins.web.widgets import WebModelStack, WebSpreadsheet, WebTextEdit

    calls = []
    models = [
        WidgetDataModel(value="abc", type=StandardType.TEXT, title="a.txt"),
        WidgetDataModel(value=[["1", "2"]], type=StandardType.TABLE, title="t"),
        _lazy_text(calls, "lazy text", "lazy.txt"),
    ]
    win = web_ui.add_object(models, type=StandardType.MODELS, title="stack")
    stack = win.widget
    assert isinstance(stack, WebModelStack)
    assert stack.names() == ["a.txt", "t", "lazy.txt"]
    assert stack.current_index() == 0
    assert isinstance(stack.current_widget(), WebTextEdit)
    # the widgets are created when they are shown
    assert stack.items[1].widget is None
    assert [item.type_label.text for item in stack.items] == ["text", "table", ""]
    assert "Type: (not loaded yet)" in stack.items[2].row._props["title"]
    # the control widget of the current item is in the control widget of the stack
    item0 = stack.items[0]
    assert item0.control.parent_slot.parent is stack.control_widget()
    assert item0.control.visible

    stack.set_current_index(1)
    assert isinstance(stack.current_widget(), WebSpreadsheet)
    assert not item0.front.visible and not item0.control.visible
    assert stack.items[1].front.visible

    # a lazy item is loaded when it is shown ...
    stack.set_current_index(2)
    assert calls == ["lazy.txt"]
    assert stack.current_widget().to_model().value == "lazy text"
    assert stack.items[2].type_label.text == "text"
    # ... and discarded when another item is shown
    stack.set_current_index(0)
    assert stack.items[2].widget is None
    stack.set_current_index(2)
    assert calls == ["lazy.txt"] * 2
    # ... unless it is modified
    stack.current_widget()._editor.value = "edited"
    stack.set_current_index(0)
    assert stack.items[2].widget is not None
    stack.set_current_index(2)
    assert calls == ["lazy.txt"] * 2

    stack.rename_item(1, "table")
    model = win.to_model()
    assert model.type == StandardType.MODELS
    assert model.extension_default == ".zip"
    assert [m.title for m in model.value] == ["a.txt", "table", "lazy.txt"]
    assert [m.type for m in model.value] == ["text", "table", "text"]
    assert model.value[2].value == "edited"

    stack.remove_item(2)  # the current item
    assert stack.names() == ["a.txt", "table"]
    assert stack.current_index() == 1
    stack.remove_item(1)
    stack.remove_item(0)
    assert stack.current_index() == -1
    assert stack._hint.visible
    assert "No items" in stack._hint.text
    assert not stack._save_btn.enabled

    # a model is added when dropped to the window
    stack.dropped_callback(WidgetDataModel(value="x", type=StandardType.TEXT, title="x"))
    assert stack.names() == ["x"]
    assert stack.current_index() == 0
    assert not stack._hint.visible

    # nested model stack
    inner = WidgetDataModel(value=models[:1], type=StandardType.MODELS, title="inner")
    stack.update_model(WidgetDataModel(value={"in": inner}, type=StandardType.MODELS))
    assert stack.names() == ["in"]
    assert isinstance(stack.current_widget(), WebModelStack)
    assert stack.current_widget().names() == ["a.txt"]

    stack.set_editable(False)
    assert not stack._delete_btn.enabled


def test_model_stack_errors(web_ui):
    def _fail():
        raise OSError("cannot read")

    lazy = WidgetDataModel(value=_fail, type=StandardType.LAZY, title="bad")
    win = web_ui.add_object([lazy], type=StandardType.MODELS)
    item = win.widget.items[0]
    assert item.widget is None
    assert "cannot read" in item.front.text
    assert "OSError" in item.error


def test_model_stack_list_keys(web_ui):
    models = [
        WidgetDataModel(value=str(i), type=StandardType.TEXT, title=f"m{i}")
        for i in range(3)
    ]
    stack = web_ui.add_object(models, type=StandardType.MODELS).widget
    _emit(stack._list, "keydown", "ArrowDown")
    assert stack.current_index() == 1
    _emit(stack._list, "keydown", "End")
    assert stack.current_index() == 2
    _emit(stack._list, "keydown", "ArrowDown")
    assert stack.current_index() == 2
    _emit(stack._list, "keydown", "Home")
    assert stack.current_index() == 0

    # Ctrl and Shift select multiple items
    _emit(stack.items[2].row, "click", {"ctrlKey": True})
    assert stack.selected_indices() == [0, 2]
    assert stack.current_index() == 0
    _emit(stack.items[2].row, "click", {"ctrlKey": True})
    assert stack.selected_indices() == [0]
    _emit(stack.items[1].row, "click", {"shiftKey": True})
    assert stack.selected_indices() == [0, 1]
    _emit(stack.items[2].row, "click", {})
    assert stack.selected_indices() == [2]
    assert stack.current_index() == 2


def test_model_stack_save_and_delete(web_ui, tmp_path):
    import asyncio

    from himena.testing import choose_one_dialog_response, file_dialog_response

    models = [
        WidgetDataModel(value="abc", type=StandardType.TEXT, title="a.txt"),
        WidgetDataModel(value="def", type=StandardType.TEXT, title="b.txt"),
    ]
    stack = web_ui.add_object(models, type=StandardType.MODELS).widget
    item = stack.items[0]
    item.widget._editor.value = "edited"
    assert item.is_modified()

    # canceled
    with choose_one_dialog_response(web_ui, "Cancel"):
        asyncio.run(stack._delete_item(item))
    assert stack.names() == ["a.txt", "b.txt"]

    # saved before deleted
    path = tmp_path / "saved.txt"
    with (
        choose_one_dialog_response(web_ui, "Yes"),
        file_dialog_response(web_ui, path),
    ):
        asyncio.run(stack._delete_item(item))
    assert path.read_text() == "edited"
    assert stack.names() == ["b.txt"]

    # save the current item
    path2 = tmp_path / "b.txt"
    with file_dialog_response(web_ui, path2):
        asyncio.run(stack._save_btn_clicked())
    assert path2.read_text() == "def"

    # not modified: deleted without asking
    asyncio.run(stack._delete_btn_clicked())
    assert stack.names() == []


def test_model_stack_drag_and_drop(web_ui):
    import asyncio

    from himena.web._drag import ACCEPT_CLASS, drag_manager_for

    backend = web_ui._backend_main_window
    manager = drag_manager_for(backend._client)
    calls = []
    models = [
        WidgetDataModel(value=[["1", "2"]], type=StandardType.TABLE, title="t"),
        WidgetDataModel(value="abc", type=StandardType.TEXT, title="a.txt"),
        _lazy_text(calls, "lazy text", "lazy.txt"),
    ]
    win = web_ui.add_object(models, type=StandardType.MODELS, title="stack")
    stack = win.widget

    # drag one item to the empty space of the tab
    source = stack._drag_source(stack.items[0])
    assert source.type == StandardType.TABLE
    assert stack._drag_source(stack.items[2]).type is None  # not loaded yet
    manager.start(source)
    asyncio.run(manager.drop({"kind": "area", "x": 300, "y": 200}))
    new_win = web_ui.current_window
    assert new_win is not win
    assert new_win.title == "t"
    assert new_win.to_model().value.tolist() == [["1", "2"]]
    steps = new_win.to_model().workflow.steps
    assert steps[-1].command_id == "builtins:QModelStack:choose-one"

    # drag the selected items to a new tab
    stack._selected = stack.items[1:]
    source = stack._drag_source(stack.items[2])
    assert source.type == StandardType.MODELS
    manager.start(source)
    asyncio.run(manager.drop({"kind": "newtab"}))
    dropped = web_ui.tabs[1][0]
    assert dropped.model_type() == StandardType.MODELS
    assert dropped.widget.names() == ["a.txt", "lazy.txt"]
    assert "lazy.txt" in calls  # loaded to be dragged

    # drop a window to the stack
    text_win = web_ui.tabs[0].add_data_model(
        WidgetDataModel(value="new", type=StandardType.TEXT, title="new.txt")
    )
    backend._on_window_drag_started(backend._sub_for(text_win._frontend_widget()))
    frame = backend._sub_for(win._frontend_widget()).frame
    assert ACCEPT_CLASS in frame.classes
    asyncio.run(manager.drop({"kind": "element", "id": frame.id}))
    assert stack.names() == ["t", "a.txt", "lazy.txt", "new.txt"]
    assert stack.current_index() == 3
    assert stack.current_widget().to_model().value == "new"


def test_model_stack_drop_to_inner_widget(web_ui):
    import asyncio

    from himena.web._drag import ACCEPT_CLASS, drag_manager_for

    backend = web_ui._backend_main_window
    manager = drag_manager_for(backend._client)
    book = WidgetDataModel(value={"a": [["1"]]}, type=StandardType.EXCEL, title="book")
    win = web_ui.add_object([book], type=StandardType.MODELS, title="stack")
    stack = win.widget
    table = web_ui.add_object([["5", "6"]], type=StandardType.TABLE, title="t")

    backend._on_window_drag_started(backend._sub_for(table._frontend_widget()))
    # the Excel editor in the stack accepts the table
    assert ACCEPT_CLASS in stack._content.classes
    asyncio.run(manager.drop({"kind": "element", "id": stack._content.id}))
    assert stack.current_widget().sheet_names() == ["a", "t"]
    assert stack.names() == ["book"]  # not added as an item
    assert not table.is_alive  # input is deleted

    # the text editor does not accept anything
    text = web_ui.add_object("x", type=StandardType.TEXT)
    stack.dropped_callback(WidgetDataModel(value="y", type=StandardType.TEXT))
    backend._on_window_drag_started(backend._sub_for(text._frontend_widget()))
    assert ACCEPT_CLASS not in stack._content.classes
    manager.clear()


def test_read_folder_as_model_stack(web_ui, tmp_path):
    from himena_builtins.web.widgets import WebModelStack

    folder = tmp_path / "folder"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.txt").write_text("A")
    (folder / "b.txt").write_text("B")
    web_ui.read_file(folder)
    stack = web_ui.current_window.widget
    assert isinstance(stack, WebModelStack)
    assert stack.names() == ["sub", "a.txt", "b.txt"]
    assert all(item.is_lazy for item in stack.items)
    stack.set_current_index(1)
    assert stack.current_widget().to_model().value == "A"


def test_reader_not_found(web_ui, tmp_path):
    import asyncio

    from himena_builtins.web.widgets import WebReaderNotFound, WebTextEdit

    path = tmp_path / "data.aaa"
    path.write_bytes(b"line 1\nline 2\n")
    web_ui.read_file(path)
    win = web_ui.current_window
    widget = win.widget
    assert isinstance(widget, WebReaderNotFound)
    assert win.model_type() == StandardType.READER_NOT_FOUND
    assert win.to_model().value == path
    assert widget._title.text == "data.aaa"
    assert "'.aaa'" in widget._message.text
    infos = [label.text for label in widget._info]
    assert infos[:4] == ["Folder", str(tmp_path), "Size", "14 B"]
    assert widget.preview_text == "line 1\nline 2"
    assert "text" in widget._preview_title.text
    assert widget._open_btn.enabled

    asyncio.run(widget._open_as_text())
    assert not win.is_alive
    new_win = web_ui.current_window
    assert isinstance(new_win.widget, WebTextEdit)
    assert new_win.to_model().value == "line 1\nline 2\n"
    assert new_win.to_model().extension_default == ".aaa"


def test_reader_not_found_preview(web_ui, tmp_path):
    from himena_builtins.web.widgets.reader_not_found import PREVIEW_BYTES

    binary = tmp_path / "data.bin"
    binary.write_bytes(bytes(range(20)))
    web_ui.read_file(binary)
    widget = web_ui.current_window.widget
    assert widget.preview_text.splitlines() == [
        "00000000  00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f  |................|",
        "00000010  10 11 12 13                                      |....|",
    ]
    assert "binary" in widget._preview_title.text

    # only the beginning of a long file is shown
    long = tmp_path / "long.aaa"
    long.write_text("".join(f"line {i}\n" for i in range(PREVIEW_BYTES)))
    web_ui.read_file(long)
    lines = web_ui.current_window.widget.preview_text.splitlines()
    assert lines[0] == "line 0"
    assert lines[-1] == "..."
    assert len(lines) == 41

    empty = tmp_path / "empty.aaa"
    empty.write_text("")
    web_ui.read_file(empty)
    widget = web_ui.current_window.widget
    assert not widget._preview.visible
    assert widget._preview_title.text == "The file is empty."

    # multiple files
    widget.update_model(
        WidgetDataModel(value=[binary, long], type=StandardType.READER_NOT_FOUND)
    )
    assert widget._title.text == "2 files"
    assert widget.preview_text == "data.bin\nlong.aaa"
    assert not widget._open_btn.enabled
    assert widget.to_model().value == [binary, long]


def test_drag_windows(web_ui):
    import asyncio

    from himena.web._drag import drag_manager_for

    backend = web_ui._backend_main_window
    manager = drag_manager_for(backend._client)
    win0 = web_ui.add_object("abc", type=StandardType.TEXT, title="text")
    web_ui.add_tab("tab-1")
    assert len(web_ui.tabs) == 2

    # to another tab
    backend._on_window_drag_started(backend._sub_for(win0._frontend_widget()))
    asyncio.run(manager.drop({"kind": "tab", "index": 1}))
    assert len(web_ui.tabs[0]) == 0
    assert web_ui.tabs[1][0] is win0

    # to a new tab
    backend._on_window_drag_started(backend._sub_for(win0._frontend_widget()))
    asyncio.run(manager.drop({"kind": "newtab"}))
    assert len(web_ui.tabs) == 3
    assert web_ui.tabs[2][0] is win0

    # a window dropped to the empty space does nothing
    backend._on_window_drag_started(backend._sub_for(win0._frontend_widget()))
    asyncio.run(manager.drop({"kind": "area", "x": 10, "y": 10}))
    assert web_ui.tabs[2][0] is win0

    # invalid targets
    backend._on_window_drag_started(backend._sub_for(win0._frontend_widget()))
    asyncio.run(manager.drop({"kind": "tab", "index": 10}))
    asyncio.run(manager.drop(None))
    assert web_ui.tabs[2][0] is win0


def test_drag_window_to_magicgui_fields(web_ui):
    import asyncio

    from himena.web._drag import ACCEPT_CLASS, drag_manager_for
    from himena.web.magicgui import ModelDrop, SubWindowDrop, use_nicegui_app

    backend = web_ui._backend_main_window
    manager = drag_manager_for(backend._client)
    win0 = web_ui.add_object("abc", type=StandardType.TEXT, title="text")
    win1 = web_ui.add_object([[1, 2]], type=StandardType.TABLE, title="table")
    with backend._in_staging(), use_nicegui_app():
        win_drop = SubWindowDrop(types=[StandardType.TABLE])
        model_drop = ModelDrop(types=[StandardType.TEXT])
    web_ui.add_widget(win_drop.native, title="drop")
    web_ui.add_widget(model_drop.native, title="drop2")

    backend._on_window_drag_started(backend._sub_for(win0._frontend_widget()))
    assert ACCEPT_CLASS in model_drop.native.classes
    assert ACCEPT_CLASS not in win_drop.native.classes
    asyncio.run(manager.drop({"kind": "element", "id": model_drop.native.id}))
    assert model_drop.value.value == "abc"
    assert win0.is_alive

    backend._on_window_drag_started(backend._sub_for(win1._frontend_widget()))
    assert ACCEPT_CLASS in win_drop.native.classes
    asyncio.run(manager.drop({"kind": "element", "id": win_drop.native.id}))
    assert win_drop.value is win1


def test_tab_area(web_ui):
    from himena.web._elements import TabArea

    backend = web_ui._backend_main_window
    web_ui.add_tab("tab")
    area = backend._tabs[0].area
    assert isinstance(area, TabArea)
    assert "himena-tab-area" in area.classes
    _emit(area, "resized", [800, 600])
    assert area.size == (800, 600)


def test_workflow_view(web_ui, tmp_path):
    import asyncio

    from himena.style import get_global_styles
    from himena.workflow import CommandExecution, LocalReaderMethod, UserInput
    from himena_builtins.web.widgets import WebWorkflowView
    from himena_builtins.web.widgets.workflow import mermaid_label

    path = tmp_path / "a.txt"
    path.write_text("xyz")
    src = web_ui.read_file(path)
    web_ui.exec_action("duplicate-window")
    dup = web_ui.current_window
    wf = dup.to_model().workflow
    assert isinstance(wf[0], LocalReaderMethod)
    assert isinstance(wf[-1], CommandExecution)

    win = web_ui.add_object(wf, type=StandardType.WORKFLOW, title="wf")
    view = win.widget
    assert isinstance(view, WebWorkflowView)
    source = view.mermaid_source()
    assert source.startswith("flowchart TD")
    assert "s0 --> s1" in source
    assert "[Local File]" in source
    assert view.selected_step is None
    assert not view._btn_execute.enabled

    # select a node by clicking
    _emit(view._chart, "node_click", "s1")
    assert view.selected_step is wf[-1]
    assert "stroke:#FF3030" in view.mermaid_source()
    assert view._detail_title.text.startswith("[Command]")
    assert "command_id = 'duplicate-window'" in view._detail_lines.text
    assert view._btn_execute.enabled
    assert not view._btn_edit.enabled
    assert not view._chk_added.enabled  # the last step

    # execute the workflow (the file is read again)
    _emit(view._chart, "node_click", "s0")
    n_windows = len(list(web_ui.iter_windows()))
    asyncio.run(view.execute_upto())
    assert len(list(web_ui.iter_windows())) == n_windows + 1
    assert web_ui.current_window.to_model().value == "xyz"

    # find the window
    view.find_window()
    assert web_ui.current_window is src

    # mark the step
    view.set_to_be_added(True)
    assert wf[0].process_output
    assert view.is_modified()
    assert "fill:#A3F020" in view.mermaid_source()

    # replace with a model input
    view.replace_with_input("model")
    assert isinstance(view.selected_step, UserInput)
    assert view.model_type() == StandardType.WORKFLOW_PARAMETRIC
    assert view._btn_edit.enabled
    assert not view._btn_execute.enabled
    view.set_user_input(view.selected_step.id, "Input text", "doc")
    assert view.selected_step.label == "Input text"
    model = win.to_model()
    assert model.type == StandardType.WORKFLOW_PARAMETRIC
    assert model.extension_default == ".workflow.json"

    view.set_editable(False)
    assert not view._btn_model.enabled
    view.replace_with_input("file")  # nothing happens
    assert view.selected_step.how == "model"

    # dark theme
    view.theme_changed_callback(get_global_styles()["dark-green"])
    assert view.mermaid_source().startswith('%%{init: {"theme": "dark"}}%%')

    assert mermaid_label('a "b" <c>\n#1') == "a #quot;b#quot; #lt;c#gt;<br/>#35;1"


def test_stack_widgets_are_registered():
    from himena.plugins.install import _install_one

    result = _install_one("himena_builtins.widget_impl.stack", False, "web")
    assert result is not None and result.error is None


def test_startup_page(web_ui, tmp_path):
    import asyncio
    from himena._open_recent import (
        RecentFileManager,
        RecentSessionManager,
        _title_for_file,
    )

    backend = web_ui._backend_main_window
    page = backend._startup_page
    tree = backend._startup_tree
    assert page.visible
    assert not backend._tabbar.visible
    sections = page._props["sections"]
    start_ids = [tree.command_id(item["k"]) for item in sections["start"]]
    assert {"open-file", "open-folder", "new", "load-session"} <= set(start_ids)
    others = [tree.command_id(item["k"]) for item in sections["recent_others"]]
    assert others == ["open-recent"]
    assert sections["files"] == []
    assert sections["sessions"] == []

    # tabs replace the startup page
    web_ui.add_tab("tab")
    assert not page.visible
    assert backend._tabbar.visible
    del web_ui.tabs[0]
    assert page.visible
    assert not backend._tabbar.visible

    # the recent files and sessions are updated in the session
    file_a = tmp_path / "a.txt"
    file_a.write_text("abc")
    file_b = tmp_path / "b.txt"
    file_b.write_text("b")
    app = web_ui.model_app
    id_a = RecentFileManager.default(app).id_title_for_file(file_a)[0]
    id_b = RecentFileManager.default(app).id_title_for_file(file_b)[0]
    id_ab = RecentFileManager.default(app).id_title_for_file([file_a, file_b])[0]
    id_session = RecentSessionManager.default(app).id_title_for_file(
        tmp_path / "s.zip"
    )[0]
    web_ui._recent_manager.append_recent_files(
        [(file_a, None), (file_b, None), ([file_a, file_b], None)]
    )
    web_ui._recent_session_manager.append_recent_files([(tmp_path / "s.zip", None)])

    def _recent_ids(name: str) -> list[str]:
        return [tree.command_id(item["k"]) for item in page._props["sections"][name]]

    assert _recent_ids("files") == [id_ab, id_b, id_a]
    assert _recent_ids("sessions") == [id_session]
    files = page._props["sections"]["files"]
    assert files[2]["name"] == "a.txt"
    assert files[2]["dir"] == _title_for_file(tmp_path)
    assert files[2]["tooltip"] == file_a.as_posix()
    assert files[0]["name"] == "a.txt (+1 more)"
    assert page._props["sections"]["sessions"][0]["name"] == "s.zip"

    # clicking a recent file opens it, and moves it to the top
    asyncio.run(backend._on_startup_command(files[2]["k"]))
    assert len(web_ui.tabs) == 1
    assert web_ui.tabs[0][0].to_model().value == "abc"
    assert not page.visible
    assert _recent_ids("files") == [id_a, id_ab, id_b]

    # the managers of another main window of the same app replace the actions
    other = RecentFileManager.default(app)
    other.update_menu()
    other.append_recent_files([(file_b, None)])
    assert _recent_ids("files") == [id_b, id_a, id_ab]
    assert id_b in app._dynamic_command_ids
