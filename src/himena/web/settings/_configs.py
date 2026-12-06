from __future__ import annotations

from typing import TYPE_CHECKING, Any
import warnings

from magicgui import widgets as mgw
from nicegui import ui
from nicegui.element import Element

from himena.plugins import AppActionRegistry
from himena.web.magicgui import get_type_map, use_nicegui_app
from himena.web.magicgui._backend import root_element

if TYPE_CHECKING:
    from himena.widgets import MainWindow


class PluginConfigs(ui.element):
    """Panel to edit the plugin configs (applied immediately).

    All the built-in and user-defined plugins are listed here. Any dict-like objects,
    including dataclass and pydantic.BaseModel, can be used as the config and will be
    converted into a widget by magicgui.
    """

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        # plugin ID -> (group element, title, container)
        self._groups: dict[str, tuple[Element, str, mgw.Container]] = {}
        with self:
            self._filter = ui.input(placeholder="Type to filter ...")
            self._filter.props("dense outlined clearable").classes(
                "w-full himena-compact-field"
            )
            self._filter.tooltip("Filter plugin config parameters by label text.")
            self._body = ui.element("div").classes("himena-settings-scroll")
        self._filter.on_value_change(lambda e: self.filter_configs(e.value or ""))
        self._add_config_forms()

    def container(self, plugin_id: str) -> mgw.Container:
        """The magicgui container of the plugin config."""
        return self._groups[plugin_id][2]

    def is_visible(self, plugin_id: str) -> bool:
        return self._groups[plugin_id][0].visible

    def filter_configs(self, text: str) -> None:
        """Show only the parameters whose label (or plugin title) contains `text`."""
        text = text.strip().lower()
        for group, title, container in self._groups.values():
            title_match = text in title.lower()
            any_visible = False
            for child in container:
                visible = title_match or text in (child.label or "").lower()
                child.visible = visible
                any_visible = any_visible or visible
            group.set_visibility(any_visible)

    def _add_config_forms(self) -> None:
        reg = AppActionRegistry.instance()
        type_map = get_type_map()
        for plugin_id, plugin_config in self._main.app_profile.plugin_configs.items():
            if (default := reg._plugin_default_configs.get(plugin_id)) is None:
                warnings.warn(
                    f"Plugin {plugin_id!r} registered in AppProfile but not found in "
                    "AppActionRegistry.",
                    UserWarning,
                    stacklevel=2,
                )
                continue
            with self._body:
                group = ui.element("div").classes("himena-settings-config-group")
            try:
                with group:
                    ui.label(default.title).classes("himena-settings-config-title")
                    with use_nicegui_app():
                        widgets = [
                            _create_widget(type_map, param, opt)
                            for param, opt in plugin_config.items()
                        ]
                        container = mgw.Container(widgets=widgets, name=plugin_id)
                    container.margins = (0, 0, 0, 0)
                root_element(container).move(group)
            except Exception as e:
                group.delete()
                warnings.warn(f"Failed to create config for {plugin_id}: {e}")
                continue
            container.changed.connect(self._update_configs)
            self._groups[plugin_id] = (group, default.title, container)

    def _update_configs(self, container: mgw.Container) -> None:
        self._main.app_profile.update_plugin_config(
            container.name, **container.asdict()
        )


def _create_widget(type_map, param: str, opt: Any) -> mgw.Widget:
    if not isinstance(opt, dict):
        raise TypeError(f"Invalid config: {param}")
    _opt = opt.copy()
    value = _opt.pop("value")
    annotation = _opt.pop("annotation", None)
    widget_type = None
    if "choices" in _opt:
        annotation = None
        widget_type = "ComboBox"
    label = _opt.pop("label", param.replace("_", " ").capitalize())
    widget = type_map.create_widget(
        value=value,
        annotation=annotation,
        widget_type=widget_type,
        label=label,
        options=_opt,
        name=param,
    )
    if isinstance(widget, mgw.EmptyWidget):
        warnings.warn(
            f"Plugin config {param!r} returned an empty widget.",
            UserWarning,
            stacklevel=2,
        )
    return widget
