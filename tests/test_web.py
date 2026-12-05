"""Tests of the web (NiceGUI) backend.

The main window is created without starting the server. Run them in an environment
with `himena[web]` installed. Without Qt bindings, disable the Qt pytest plugin of
himena with `-p no:himena`.
"""

import pytest

pytest.importorskip("nicegui", minversion="4.1")

from himena import StandardType  # noqa: E402
from himena.standards.model_meta import TextMeta  # noqa: E402
from himena.types import WindowRect  # noqa: E402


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
        "himena_builtins.qt.text",
        "himena_builtins.qt.basic",
        "himena_builtins.tools.text",
        "himena_builtins.tools.image",
        "my_plugin.qt.widgets",
    ]
    assert _plugins_for_backend(plugins, "qt") == plugins
    assert _plugins_for_backend(plugins, "web") == [
        "himena_builtins.web.text",
        "himena_builtins.tools.text",
    ]


def test_keybinding_to_js():
    from app_model.types import KeyBinding

    from himena.web._menus import keybinding_to_js

    assert keybinding_to_js(KeyBinding.from_str("Ctrl+O")) == "Ctrl+KeyO"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+Shift+S")) == "Ctrl+Shift+KeyS"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+,")) == "Ctrl+Comma"
    assert keybinding_to_js(KeyBinding.from_str("F11")) == "F11"
    assert keybinding_to_js(KeyBinding.from_str("Ctrl+K Ctrl+O")) is None


def test_cli_web_flags():
    from himena._cli import HimenaArgumentParser

    args = HimenaArgumentParser().parse_args(["--web"])
    assert args.web
    assert args.web_host == "127.0.0.1"
    assert args.web_port == 49280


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
