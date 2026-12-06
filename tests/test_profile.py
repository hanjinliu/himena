"""Tests of the GUI backend of the profiles and the backend-specific plugins.

These tests do not depend on the GUI backends.
"""

import pydantic
import pytest

from himena.profile import (
    AppProfile,
    load_app_profile,
    new_app_profile,
    parse_profile_spec,
    patch_user_data_dir,
)


def test_parse_profile_spec():
    assert parse_profile_spec("abc") == ("abc", "qt")
    assert parse_profile_spec("abc[web]") == ("abc", "web")
    assert parse_profile_spec(" abc [Qt] ") == ("abc", "qt")
    with pytest.raises(ValueError):
        parse_profile_spec("abc[gtk]")


def test_profile_backend(tmp_path):
    with patch_user_data_dir(tmp_path):
        assert new_app_profile("qt-prof").backend == "qt"
        prof = new_app_profile("web-prof", backend="web")
        assert load_app_profile("web-prof").backend == "web"
        assert prof.with_plugins([]).backend == "web"
        with pytest.raises(pydantic.ValidationError):
            prof.backend = "qt"


def test_old_plugin_names_are_migrated(tmp_path):
    import json

    from himena.profile import _current_version

    path = tmp_path / "old.json"
    plugins = [
        "himena_builtins.qt.text",
        "himena_builtins.widget_impl.text",
        "himena_builtins.qt.widgets",
        "himena_builtins.io",
    ]
    data = {"name": "old", "version": _current_version(), "plugins": plugins}
    path.write_text(json.dumps(data))
    prof = AppProfile.from_json(path)
    assert prof.backend == "qt"
    assert prof.plugins == [
        "himena_builtins.widget_impl.text",
        "himena_builtins.qt.widgets",  # not a default plugin
        "himena_builtins.io",
    ]


def test_old_startup_commands_are_migrated(tmp_path):
    import json

    from himena.profile import _current_version

    # the settings dialog of older versions saved the command IDs only
    path = tmp_path / "old.json"
    data = {
        "name": "old",
        "version": _current_version(),
        "startup_commands": ["new-tab", ["show-about", {"a": 1}]],
    }
    path.write_text(json.dumps(data))
    prof = AppProfile.from_json(path)
    assert prof.startup_commands == [("new-tab", None), ("show-about", {"a": 1})]

    prof = prof.with_startup_commands(["show-about", "new-window"])
    assert prof.startup_commands == [("show-about", {"a": 1}), ("new-window", None)]


def test_default_widget_plugins_are_backend_independent():
    from importlib import import_module

    from himena.plugins.install import BACKEND_IMPL_VARIABLE
    from himena.profile import _default_plugins

    widget_plugins = [p for p in _default_plugins() if ".widget_impl." in p]
    assert len(widget_plugins) > 0
    for name in widget_plugins:
        impls = getattr(import_module(name), BACKEND_IMPL_VARIABLE)
        assert impls["qt"].startswith("himena_builtins.qt.")
        if web_impl := impls.get("web"):
            assert web_impl.startswith("himena_builtins.web.")


def test_backend_impl_plugin(tmp_path, monkeypatch):
    from himena.plugins.install import _install_one

    pkg = tmp_path / "my_backend_plugin"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "widgets.py").write_text(
        '__himena_backend_impl__ = {"qt": "my_backend_plugin._qt"}\n'
    )
    (pkg / "_qt.py").write_text("def on_himena_startup(ui):\n    pass\n")
    monkeypatch.syspath_prepend(tmp_path)

    result = _install_one("my_backend_plugin.widgets", False, "qt")
    assert result is not None
    assert result.plugin == "my_backend_plugin.widgets"
    assert result.startup is not None
    assert result.startup.__module__ == "my_backend_plugin._qt"
    # not implemented for the web backend
    assert _install_one("my_backend_plugin.widgets", False, "web") is None
