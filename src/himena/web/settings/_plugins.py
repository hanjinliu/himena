from __future__ import annotations

from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nicegui import ui

from himena.plugins import AppActionRegistry
from himena.utils.entries import iter_plugin_info
from himena.web.settings._shared import MessageLabel, footer, instruction

if TYPE_CHECKING:
    from himena.widgets import MainWindow

_DIST_PREFIX = "dist:"


class PluginListEditor(ui.element):
    """Panel to choose the plugins to be installed (applied after restart)."""

    def __init__(self, main: MainWindow) -> None:
        super().__init__("div")
        self.classes("himena-settings-panel")
        self._main = main
        app_name = escape(main.model_app.name)
        nodes, self._places, ticked = _plugin_tree(
            AppActionRegistry.instance().installed_plugins
        )
        py_files = [
            name
            for name in main.app_profile.plugins
            if name.endswith(".py") and Path(name).exists()
        ]
        with self:
            instruction(
                f"Select plugins to be included in <b><code>himena {app_name}</code>"
                "</b>.<br>Click <b>Apply</b> to save changes (applied after restart)."
            )
            self._filter = ui.input(placeholder="Filter plugins by name ...")
            self._filter.props("dense outlined clearable").classes(
                "w-full himena-compact-field"
            )
            with ui.element("div").classes("himena-settings-scroll"):
                self._tree = ui.tree(
                    nodes, tick_strategy="leaf", on_tick=self._on_changed
                ).props("dense")
            instruction("List of '.py' files as unpackaged plugins.")
            self._py_list = ui.textarea(
                value="\n".join(py_files), placeholder="e.g. path/to/file.py"
            )
            self._py_list.props("dense outlined rows=3").classes(
                "w-full himena-settings-monospace"
            )
            with footer():
                self._msg = MessageLabel()
                self._apply_btn = ui.button("Apply", on_click=self.apply_changes)
                self._apply_btn.props("no-caps dense unelevated")
        self._tree.tick(ticked)
        self._tree.expand()
        self._tree.bind_filter_from(self._filter, "value")
        self._py_list.on_value_change(self._on_changed)
        self._apply_btn.disable()

    def plugin_list(self) -> list[str]:
        """The checked plugins, in the order of the tree."""
        ticked = set(self._tree._props.get("ticked", []))
        return [place for place in self._places if place in ticked]

    def set_checked(self, place: str, checked: bool) -> None:
        """Check or uncheck a plugin (as the user does)."""
        if checked:
            self._tree.tick([place])
        else:
            self._tree.untick([place])
        self._on_changed()

    def apply_changes(self) -> None:
        prof = self._main.app_profile
        plugins = self.plugin_list()
        # Plugins that are in the profile but not listed in the tree (e.g. installed
        # without an entry point, or stale package metadata) must not be dropped.
        listed = set(self._places)
        for name in prof.plugins:
            if name not in listed and not name.endswith(".py"):
                plugins.append(name)
        for line in (self._py_list.value or "").splitlines():
            if line := line.strip():
                plugins.append(line)
        new_prof = prof.with_plugins(plugins)
        AppActionRegistry.instance().install_to(self._main.model_app)
        new_prof.save()
        self._apply_btn.disable()
        self._msg.show("Saved. Restart the application to apply the changes.")

    def _on_changed(self, *_: Any) -> None:
        self._apply_btn.enable()
        self._msg.clear_message()


def _plugin_tree(
    installed: list[str],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Return the nodes of the tree, the plugin places and the installed places."""
    nodes: list[dict[str, Any]] = []
    places: list[str] = []
    by_dist: dict[str, dict[str, Any]] = {}
    installed_set = set(installed)
    for info in iter_plugin_info():
        if info.place in places:
            continue  # the same plugin found twice (e.g. duplicated metadata)
        if (dist_node := by_dist.get(info.distribution)) is None:
            dist_node = {
                "id": _DIST_PREFIX + info.distribution,
                "label": info.distribution,
                "children": [],
            }
            by_dist[info.distribution] = dist_node
            nodes.append(dist_node)
        dist_node["children"].append(
            {"id": info.place, "label": f"{info.name} ({info.place})"}
        )
        places.append(info.place)
    ticked = [place for place in places if place in installed_set]
    return nodes, places, ticked
