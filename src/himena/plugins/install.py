from __future__ import annotations

import logging
import traceback
from importlib import import_module
from typing import TYPE_CHECKING, Callable, Any
from pathlib import Path
from timeit import default_timer as timer
from app_model.types import KeyBindingRule, KeyBinding
from dataclasses import dataclass, field
from himena.plugins.config import config_field

if TYPE_CHECKING:
    from himena.widgets import MainWindow
    from himena.profile import AppProfile
    from himena._app_model import HimenaApplication
    from himena.plugins.widget_class import PluginConfigType, PluginConfigTuple

_LOGGER = logging.getLogger(__name__)


# Name of the module variable of a plugin that maps the GUI backends to the modules
# that implement the plugin, such as {"qt": "my_plugin.qt.widgets", "web": ...}. The
# module for the backend in use is installed instead (nothing, if not in the map).
BACKEND_IMPL_VARIABLE = "__himena_backend_impl__"


def install_plugins(
    app: HimenaApplication,
    plugins: list[str],
    backend: str = "qt",
) -> list[PluginInstallResult]:
    """Install plugins to the application for the GUI backend."""
    from himena.plugins import AppActionRegistry
    from himena.profile import load_app_profile

    reg = AppActionRegistry.instance()
    results = []
    show_import_time = app.attributes.get("print_import_time", False)
    if show_import_time:
        print("======================")
        print("  Plugin import time ")
        print("======================")
    # the mock backend uses the plugins for Qt
    if backend in ("qt", "mock"):
        impl_backend = "qt"
    else:
        impl_backend = backend
    for name in plugins:
        if (name, impl_backend) in reg._installed_plugin_keys:
            continue
        if install_result := _install_one(name, show_import_time, impl_backend):
            results.append(install_result)
        reg._installed_plugin_keys.add((name, impl_backend))
    reg.install_to(app)
    reg._installed_plugins.extend(p for p in plugins if p not in reg._installed_plugins)
    prof = load_app_profile(app.name)

    _resolve_config_conflict(prof.plugin_configs, reg._plugin_default_configs)
    prof.save()
    return results


def _resolve_config_conflict(
    incoming: dict[str, dict[str, Any]],
    default: dict[str, PluginConfigTuple],
):
    for cfg_key, cfg in default.items():
        cfg_dict = cfg.as_dict()
        cfg_dict_old = incoming.get(cfg_key, {})
        if "value" in cfg_dict_old:
            cfg_dict["value"] = cfg_dict_old["value"]
        for k, new_dict in cfg_dict.items():
            if k in cfg_dict_old:
                old_dict = cfg_dict_old[k]
                if "value" in old_dict:
                    new_dict["value"] = old_dict["value"]
        incoming[cfg_key] = cfg_dict


def _install_one(
    name: str, show_import_time: bool, backend: str = "qt"
) -> PluginInstallResult | None:
    _time_0 = timer()
    _exc = None
    if isinstance(name, str):
        if name.endswith(".py"):
            if not Path(name).exists():
                _LOGGER.error(
                    f"Plugin file {name} does not exists but is listed in the "
                    "application profile."
                )
                return None
            import runpy

            mod_namespace = runpy.run_path(name)
        else:
            mod_namespace = _import_plugin_module(name)
            if mod_namespace is None:
                return None
            if (impls := mod_namespace.get(BACKEND_IMPL_VARIABLE)) is not None:
                backend_group = backend.split(".")[0]
                if (impl_name := impls.get(backend_group)) is None:
                    _LOGGER.info(
                        "Plugin %r is not implemented for the %s backend.",
                        name,
                        backend_group,
                    )
                    return None
                mod_namespace = _import_plugin_module(impl_name)
                if mod_namespace is None:
                    return None
    else:
        raise TypeError(f"Invalid plugin type: {type(name)}")

    startup_callback = mod_namespace.get("on_himena_startup", None)
    teardown_callback = mod_namespace.get("on_himena_teardown", None)

    _msec = (timer() - _time_0) * 1000
    if show_import_time and _exc is None:
        color = _color_for_time(_msec)
        print(f"{color}{name}\t{_msec:.3f} msec\033[0m")
    return PluginInstallResult(
        name, _msec, _exc, startup=startup_callback, teardown=teardown_callback
    )


def _import_plugin_module(name: str) -> dict[str, Any] | None:
    """Import the plugin module and return its namespace (None if failed)."""
    try:
        mod = import_module(name)
    except ModuleNotFoundError:
        _LOGGER.error(
            f"Plugin module {name} is not installed but is listed in the "
            "application profile."
        )
        return None
    except Exception as e:
        msg = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        _LOGGER.error(f"Error installing plugin {name}, traceback follows:\n{msg}")
        return None
    return vars(mod)


def override_keybindings(app: HimenaApplication, prof: AppProfile) -> None:
    """Override keybindings in the application."""
    for ko in prof.keybinding_overrides:
        kb_int = KeyBinding.from_str(ko.to_normed_str()).to_int()
        app.keybindings._keymap.pop(kb_int, None)
        # alias commands must share the keybinding with the original command
        for command_id in app.command_id_and_aliases(ko.command_id):
            app.keybindings.register_keybinding_rule(
                command_id,
                KeyBindingRule(primary=ko.to_normed_str()),
            )


def find_conflicting_commands(
    app: HimenaApplication,
    keybinding: str,
    except_for: str,
) -> list[str]:
    """Command IDs that already use the keybinding (aliases of `except_for` excluded).

    `keybinding` is the text representation of app-model, such as "Ctrl+Shift+K".
    """
    out: list[str] = []
    ignored = set(app.command_id_and_aliases(except_for))
    for kbd in app.keybindings:
        if kbd.command_id in ignored:
            continue
        if kbd.keybinding.to_text() == keybinding:
            # TODO: check "when" to avoid listing independent keybindings.
            out.append(kbd.command_id)
    return out


def update_keybinding(app: HimenaApplication, command_id: str, keybinding: str) -> bool:
    """Replace the keybinding of the command (and its aliases) in the application.

    `keybinding` is the text representation of app-model, such as "Ctrl+Shift+K", or
    "Ctrl+K, Ctrl+O" for a chord. An empty string removes the keybinding. Return True
    if the keybinding was changed. The profile is not updated by this function.
    """
    current = app.keybindings.get_keybinding(command_id)
    if current is not None and current.keybinding.to_text() == keybinding:
        return False
    if current is None and not keybinding:
        return False
    if current is not None:
        app.keybindings._keymap.pop(current.keybinding.to_int(), None)
    if keybinding:
        rule = KeyBindingRule(primary=keybinding.replace(", ", " "))
        # alias commands must share the keybinding with the original command
        for cmd_id in app.command_id_and_aliases(command_id):
            app.keybindings.register_keybinding_rule(cmd_id, rule)
    return True


def restore_default_keybindings(app: HimenaApplication, prof: AppProfile) -> None:
    """Remove the keybinding overrides from the application and the profile."""
    overridden: list[str] = []
    for ko in prof.keybinding_overrides:
        for command_id in app.command_id_and_aliases(ko.command_id):
            if keybind := app.keybindings.get_keybinding(command_id):
                app.keybindings._keymap.pop(keybind.keybinding.to_int(), None)
            overridden.append(command_id)
    prof.keybinding_overrides.clear()
    prof.save()
    # re-register the default keybindings of the commands that were overridden
    for command_id in overridden:
        if action := app.registered_actions.get(command_id):
            for kb in action.keybindings or []:
                if kb.primary:
                    app.keybindings.register_keybinding_rule(
                        action.id, KeyBindingRule(primary=kb.primary)
                    )


@dataclass
class GlobalConfig:
    num_recent_files_to_show: int = config_field(default=10)
    num_recent_sessions_to_show: int = config_field(default=3)
    subwindow_bar_height: int = config_field(default=18, min=10, max=45)
    datetime_format: str = config_field(
        default="%Y-%m-%d %H:%M:%S", tooltip="Preferred datetime format."
    )


def install_default_configs() -> None:
    register_config("himena", "Global Settings", GlobalConfig)


def register_config(plugin_id: str, title: str, cfg: PluginConfigType) -> None:
    """Register a plugin-specific configuration.

    Registered options can be accessed by the `get_config` function. Note that a plugin
    configuration is not used as a global variable. If changing the config leads to a
    different output, it is not what we expect. What a plugin config usually does is
    "path to some-app executable", "cache directory", etc.

    Parameters
    ----------
    plugin_id : str
        The unique identifier for the plugin.
    title : str
        The title of the configuration shown in the setting dialog.
    cfg : PluginConfigType
        The configuration class (dict, dataclass or pydantic.BaseModel) that defines
        the plugin's settings.

    Examples
    --------
    ```python
    from dataclasses import dataclass
    from himena.plugins import register_config, config_field

    @dataclass
    class MyPluginConfig:
        my_option: str = config_field(default="default_value")

    register_config("my-plugin-id", "My Plugin Settings", MyPluginConfig)
    ```

    """
    from himena.plugins.actions import AppActionRegistry, PluginConfigTuple

    reg = AppActionRegistry.instance()
    tup = PluginConfigTuple(title, cfg, type(cfg))
    cfg_dict = tup.as_dict()
    for key, value_dict in cfg_dict.items():
        assert isinstance(value_dict, dict)
        if value_dict.get("value") is None and "choices" not in value_dict:
            # Unlike using magicgui in runtime, no annotations can be saved to the
            # config field.
            raise ValueError(
                f"Key {key!r} ofr config {cfg!r} must have a default value or choices. "
                f"Equivalent dict was:\n{cfg_dict!r}"
            )
    reg._plugin_default_configs[plugin_id] = PluginConfigTuple(title, cfg, type(cfg))


@dataclass
class PluginInstallResult:
    plugin: str
    time: float = field(default=0.0)
    error: Exception | None = None
    startup: Callable[[MainWindow], None] | None = None
    teardown: Callable[[MainWindow], None] | None = None

    def call_startup(self, ui: MainWindow):
        if self.startup is not None:
            try:
                self.startup(ui)
            except Exception as e:
                _LOGGER.error(
                    f"Error calling on_himena_startup of plugin {self.plugin}: {e!r}"
                )

    def call_teardown(self, ui: MainWindow):
        if self.teardown is not None:
            try:
                self.teardown(ui)
            except Exception as e:
                _LOGGER.error(
                    f"Error calling on_himena_teardown of plugin {self.plugin}: {e!r}"
                )


def _color_for_time(msec: float) -> str:
    """Return a color code for the given time in milliseconds."""
    if msec < 80:
        return "\033[92m"  # green
    elif msec < 700:
        return "\033[93m"  # yellow
    else:
        return "\033[91m"  # red
