from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from weakref import WeakKeyDictionary
from app_model.types import Action
from logging import getLogger
import json
from himena.consts import MenuId, ActionCategory, ActionGroup, NO_RECORDING_FIELD
from himena.profile import data_dir
from himena.plugins import get_global_config
from datetime import datetime

if TYPE_CHECKING:
    from himena.widgets._main_window import MainWindow
    from himena._app_model import HimenaApplication

    _PathInput = Path | list[Path]
    _GuiThreadCaller = Callable[[Callable[[], None]], None]

_LOGGER = getLogger(__name__)


class OpenRecentFunction:
    """Function that open a recent file using the specified plugin."""

    def __init__(self, file: _PathInput, plugin: str | None = None):
        self._file = file
        self._plugin = plugin
        setattr(self, NO_RECORDING_FIELD, True)  # don't record "open" command

    @property
    def file(self) -> _PathInput:
        """The file (or list of files) to open."""
        return self._file

    def __call__(self, ui: MainWindow):
        _LOGGER.debug("Calling OpenRecentFunction for %s", self._file)
        ui.read_file(self._file, plugin=self._plugin)

    def to_str(self) -> str:
        return f"Open {self._file.as_posix()}"


class OpenSessionFunction:
    def __init__(self, file: _PathInput):
        self._file = file

    @property
    def file(self) -> _PathInput:
        """The session file to load."""
        return self._file

    def __call__(self, ui: MainWindow):
        ui.load_session(self._file)

    def to_str(self) -> str:
        return f"Load session {self._file.as_posix()}"


@dataclass
class _RegisteredActions:
    ids: list[str]
    dispose: Callable[[], None]


class RecentFileManager:
    # The actions registered for each application. Each main window has its own
    # manager, so this is shared by the managers of the same application to replace
    # (not register twice) the actions of the other managers.
    _REGISTERED: WeakKeyDictionary[HimenaApplication, _RegisteredActions] = (
        WeakKeyDictionary()
    )

    def __init__(
        self,
        app: HimenaApplication,
        menu_id: MenuId = MenuId.FILE_RECENT,
        dir_name: str = "recent",
        group: str = ActionGroup.RECENT_FILE,
        n_history: int = 60,
        call_in_gui_thread: _GuiThreadCaller | None = None,
    ):
        self._app = app
        # Files may be read in worker threads, while the menus are built from the
        # registries in the GUI thread, so the menus are updated in the GUI thread of
        # the main window that owns this manager.
        self._call_in_gui_thread = call_in_gui_thread
        self._menu_id = menu_id
        self._dir_name = dir_name
        self._group = group
        self._n_history = n_history

    def update_menu(self):
        """Update the menu for the recent file list."""
        file_args = self._list_args_for_recent()[::-1]
        if len(file_args) == 0:
            return
        num_recent = self.num_recent_in_menu()
        actions = [
            self.action_for_file(path, plugin, in_menu=i < num_recent)
            for i, (path, plugin) in enumerate(file_args)
        ]
        menus_changed = self._app.menus.menus_changed
        # each action emits the signal when registered or disposed; emit it only once
        with menus_changed.blocked():
            if old := self._REGISTERED.pop(self._app, None):
                old.dispose()
                self._app._dynamic_command_ids.difference_update(old.ids)
            disposer = self._app.register_actions(actions)
        ids = [action.id for action in actions]
        self._REGISTERED[self._app] = _RegisteredActions(ids, disposer)
        self._app._dynamic_command_ids.update(ids)
        _LOGGER.debug("Recent files updated: %r", [p for p, _ in file_args[:3]])
        menus_changed.emit({self._menu_id, MenuId.RECENT_ALL})

    def num_recent_in_menu(self) -> int:
        return get_global_config().num_recent_files_to_show

    @classmethod
    def default(
        cls,
        app: HimenaApplication,
        call_in_gui_thread: _GuiThreadCaller | None = None,
    ) -> RecentFileManager:
        return cls(app, call_in_gui_thread=call_in_gui_thread)

    def _list_args_for_recent(self) -> list[tuple[_PathInput, str | None]]:
        """List the recent files (older first)."""

        _path = self.recent_json_path()
        if not _path.exists():
            return []
        with open(_path) as f:
            js = json.load(f)
        if not isinstance(js, list):
            return []
        out: list[tuple[_PathInput, str | None]] = []
        for each in js:
            if not isinstance(each, dict):
                continue
            if "type" not in each:
                continue
            if each["type"] == "group":
                out.append(([Path(p) for p in each["path"]], each.get("plugin")))
            elif each["type"] == "file":
                out.append((Path(each["path"]), each.get("plugin")))
            elif each["type"] == "folder":
                out.append((Path(each["path"]), each.get("plugin")))
        return out

    def append_recent_files(
        self,
        inputs: list[tuple[_PathInput, str | None]],
    ):
        """Append file(s) with plugin to the user history (duplication OK)."""
        _path = self.recent_json_path()
        if _path.exists():
            with open(_path) as f:
                all_info = json.load(f)
            if not isinstance(all_info, list):
                all_info = []
        else:
            all_info = []
        existing_paths = [each["path"] for each in all_info]
        to_remove: list[int] = []
        now = datetime.now().strftime(get_global_config().datetime_format)
        for each_path_input, plugin in inputs:
            if plugin == "himena_builtins.io.read_as_unknown":
                # This plugin should not be used again from the open recent menu.
                plugin = None
            each = _norm_path_input(each_path_input)
            if each in existing_paths:
                to_remove.append(existing_paths.index(each))
            if isinstance(each, list):
                all_info.append(_make_info("group", each, plugin, now))
            elif Path(each).is_file():
                all_info.append(_make_info("file", each, plugin, now))
            else:
                all_info.append(_make_info("folder", each, plugin, now))
        for i in sorted(to_remove, reverse=True):
            all_info.pop(i)
        if len(all_info) > self._n_history:
            all_info = all_info[-self._n_history :]
        _path.write_text(json.dumps(all_info, indent=2))

        if self._call_in_gui_thread is None:
            self.update_menu()
        else:
            self._call_in_gui_thread(self.update_menu)

    def action_for_file(
        self,
        file: _PathInput,
        plugin: str | None = None,
        in_menu: bool = True,
    ) -> Action:
        """Make an Action for opening a file."""
        id, title = self.id_title_for_file(file)
        if in_menu:
            menus = [
                {"id": MenuId.RECENT_ALL},
                {"id": self._menu_id, "group": self._group},
            ]
        else:
            menus = [{"id": MenuId.RECENT_ALL}]
        return Action(
            id=id,
            title=title,
            callback=self.to_callback(file, plugin),
            menus=menus,
            category=ActionCategory.OPEN_RECENT,
            palette=False,
        )

    def to_callback(self, file, plugin: str | None = None):
        return _update_annotation(OpenRecentFunction(file, plugin))

    def id_title_for_file(self, file: _PathInput) -> tuple[str, str]:
        """Return ID and title for the file."""
        if isinstance(file, Path):
            title = _title_for_file(file)
            id = f"open-{title}"
        else:
            name = ";".join([f.name for f in file])
            id = f"open-{name}"
            title = f"{len(file)} files such as {file[0]}"
        return id, title

    def recent_json_path(self):
        """Path to the JSON file that stores the recent file list."""
        _data_dir = data_dir()
        _recent_dir = _data_dir / self._dir_name
        if not _recent_dir.exists():
            _recent_dir.mkdir(parents=True, exist_ok=True)
        return _recent_dir / f"{self._app.name}.json"


class RecentSessionManager(RecentFileManager):
    _REGISTERED: WeakKeyDictionary[HimenaApplication, _RegisteredActions] = (
        WeakKeyDictionary()
    )

    @classmethod
    def default(
        cls,
        app: HimenaApplication,
        call_in_gui_thread: _GuiThreadCaller | None = None,
    ) -> RecentSessionManager:
        return cls(
            app,
            dir_name="recent_sessions",
            group=ActionGroup.RECENT_SESSION,
            n_history=20,
            call_in_gui_thread=call_in_gui_thread,
        )

    def num_recent_in_menu(self) -> int:
        return get_global_config().num_recent_sessions_to_show

    def to_callback(self, file, plugin: str | None = None):
        return _update_annotation(OpenSessionFunction(file))

    def id_title_for_file(self, file: Path) -> tuple[str, str]:
        """Return the ID for the file."""
        fp = _title_for_file(file)
        id = f"load-session-{fp}"
        title = f"{fp} [Session]"
        return id, title


def _norm_path_input(each: _PathInput) -> str | list[str]:
    if isinstance(each, list):
        return [p.as_posix() for p in each]
    else:
        return each.as_posix()


def _title_for_file(file: Path) -> str:
    home = Path.home()
    if file.is_relative_to(home):
        title = ("~" / file.relative_to(home)).as_posix()
    else:
        title = file.as_posix()
    return title


def _update_annotation(obj):
    from himena import MainWindow

    obj.__annotations__ = {"ui": MainWindow}
    return obj


def _make_info(typ: str, path, plugin: str | None, now: str) -> dict:
    return {"type": typ, "path": path, "plugin": plugin, "time": now}
