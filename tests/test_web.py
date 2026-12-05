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
