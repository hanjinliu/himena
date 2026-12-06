from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys
from typing import Any, Iterable, Literal
import warnings
from platformdirs import user_data_dir
from pydantic import BaseModel, Field, field_validator
import importlib.metadata
from packaging.version import Version
from himena.consts import ALLOWED_LETTERS


# Name of the marker file that installer/build.py writes into the root of the
# stand-alone bundle, next to the bundled "python" directory.
STANDALONE_MARKER = "himena-standalone"


def is_standalone_app() -> bool:
    """Whether himena is running from the stand-alone (installer) app."""
    root = Path(sys.prefix).parent
    if (root / STANDALONE_MARKER).is_file():
        return True
    return False


def _default_user_data_dir() -> Path:
    # The stand-alone app keeps all user data (profiles, recent files, plugin
    # data, ...) inside its own directory so that it is self-contained.
    _user_data_dir = Path(user_data_dir("himena"))
    if is_standalone_app():
        _user_data_dir = _user_data_dir / "himena-standalone"
    return _user_data_dir


USER_DATA_DIR = _default_user_data_dir()


@contextmanager
def patch_user_data_dir(path: str | Path):
    """Change the user data directory to avoid pytest updates the local state."""
    global USER_DATA_DIR
    old = USER_DATA_DIR
    USER_DATA_DIR = Path(path)
    try:
        yield
    finally:
        USER_DATA_DIR = old


def data_dir() -> Path:
    """Get the user data directory."""
    if not USER_DATA_DIR.exists():
        USER_DATA_DIR.mkdir(parents=True)
    return USER_DATA_DIR


def profile_dir() -> Path:
    _dir = data_dir() / "profiles"
    if not _dir.exists():
        _dir.mkdir(parents=True)
    return _dir


# Plugin place and the version added.
# NOTE: The version that added this `DEFAULT_PLUGINS` variable is 0.0.8.
DEFAULT_PLUGINS: list[tuple[str, Version]] = [
    # Dock widgets
    ("himena_builtins.widget_impl.console", Version("0.0.0")),
    ("himena_builtins.widget_impl.explorer", Version("0.0.0")),
    ("himena_builtins.widget_impl.favorites", Version("0.0.9")),
    ("himena_builtins.widget_impl.history", Version("0.0.0")),
    ("himena_builtins.widget_impl.output", Version("0.0.0")),
    ("himena_builtins.widget_impl.full_workflow", Version("0.0.13")),
    # Matplotlib
    ("himena_builtins.widget_impl.plot", Version("0.0.0")),
    # Widgets
    ("himena_builtins.widget_impl.array", Version("0.0.8")),
    ("himena_builtins.widget_impl.basic", Version("0.0.8")),
    ("himena_builtins.widget_impl.dataframe", Version("0.0.8")),
    ("himena_builtins.widget_impl.image", Version("0.0.8")),
    ("himena_builtins.widget_impl.ipynb", Version("0.0.8")),
    ("himena_builtins.widget_impl.rois", Version("0.0.8")),
    ("himena_builtins.widget_impl.stack", Version("0.0.8")),
    ("himena_builtins.widget_impl.table", Version("0.0.8")),
    ("himena_builtins.widget_impl.text", Version("0.0.8")),
    # Tools
    ("himena_builtins.tools.array", Version("0.0.8")),
    ("himena_builtins.tools.conversions", Version("0.0.8")),
    ("himena_builtins.tools.dataframe", Version("0.0.8")),
    ("himena_builtins.tools.dict", Version("0.0.8")),
    ("himena_builtins.tools.image", Version("0.0.8")),
    ("himena_builtins.tools.others", Version("0.0.8")),
    ("himena_builtins.tools.plot", Version("0.0.8")),
    ("himena_builtins.tools.table", Version("0.0.8")),
    ("himena_builtins.tools.text", Version("0.0.8")),
    # Others
    ("himena_builtins.io", Version("0.0.0")),
    ("himena_builtins.new", Version("0.0.0")),
    ("himena_builtins.user_modifications", Version("0.0.8")),
]


def _default_plugins() -> list[str]:
    """Factory function for the default plugin list."""
    return [place for place, _ in DEFAULT_PLUGINS]


_OLD_WIDGET_PLUGIN_PREFIX = "himena_builtins.qt."
_WIDGET_IMPL_PREFIX = "himena_builtins.widget_impl."


def _migrate_plugin_names(plugins: Iterable[str]) -> list[str]:
    """Update the plugin names saved by older versions.

    The built-in widget plugins such as "himena_builtins.qt.text" were renamed to
    "himena_builtins.widget_impl.text", which selects the implementation for the
    GUI backend.
    """
    defaults = set(_default_plugins())
    out: list[str] = []
    for name in plugins:
        if name.startswith(_OLD_WIDGET_PLUGIN_PREFIX):
            new_name = _WIDGET_IMPL_PREFIX + name[len(_OLD_WIDGET_PLUGIN_PREFIX) :]
            if new_name in defaults:
                name = new_name
        if name not in out:
            out.append(name)
    return out


def _current_version() -> str:
    """Get the current version of himena."""
    try:
        return importlib.metadata.version("himena")
    except Exception:
        return "0.0.1"


class KeyBindingOverride(BaseModel):
    key: str
    command_id: str

    def to_normed_str(self) -> str:
        return self.key.replace(", ", " ")


class WarningFilter(BaseModel):
    """Filter that determines whether a warning is shown in the GUI."""

    category: str = Field(
        default="",
        description="Name of the warning category, such as `DeprecationWarning` or "
        "the fully qualified name `numpy.exceptions.VisibleDeprecationWarning`. "
        "Subclasses of the category also match. An empty string matches any category.",
    )
    message: str = Field(
        default="",
        description="Regular expression searched in the warning message. An empty "
        "string matches any message.",
    )
    module: str = Field(
        default="",
        description="Regular expression searched in the path of the file that raised "
        "the warning. An empty string matches any file.",
    )

    def matches(self, warning: warnings.WarningMessage) -> bool:
        """True if the given warning matches this filter."""
        return (
            self._matches_category(warning.category)
            and _regex_search(self.message, str(warning.message))
            and _regex_search(self.module, _norm_path(warning.filename))
        )

    def _matches_category(self, category: Any) -> bool:
        if not self.category:
            return True
        if not (isinstance(category, type) and issubclass(category, Warning)):
            return False
        for cls in category.__mro__:
            if not issubclass(cls, Warning):
                continue  # BaseException, Exception and object
            if self.category in (cls.__name__, f"{cls.__module__}.{cls.__qualname__}"):
                return True
        return False


def _regex_search(pattern: str, text: str) -> bool:
    """True if `pattern` is empty or is found in `text`."""
    if not pattern:
        return True
    try:
        return re.search(pattern, text) is not None
    except re.error:
        # An invalid regular expression should not break the notification.
        return False


def _norm_path(path: Any) -> str:
    return str(path).replace("\\", "/")


class AppProfile(BaseModel):
    """Model of a profile."""

    name: str = Field(
        default="default",
        description="Name of the profile.",
        frozen=True,
    )
    version: str = Field(
        default_factory=_current_version,
        description="Version of this profile created.",
        frozen=True,
    )
    backend: str = Field(
        default="qt",
        description="GUI backend of the application. Fixed when the profile is created.",
        frozen=True,
    )
    plugins: list[str] = Field(
        default_factory=_default_plugins, description="List of plugins to load."
    )
    theme: str = Field(default="light-green", description="Theme to use.")
    startup_commands: list[tuple[str, dict[str, Any] | None]] = Field(
        default_factory=list,
        description="Startup commands that will be executed when the app starts.",
    )
    keybinding_overrides: list[KeyBindingOverride] = Field(default_factory=list)
    plugin_configs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    warning_filters: list[WarningFilter] = Field(
        default_factory=list,
        description="Filters that determine which warnings are shown in the GUI.",
    )

    @classmethod
    def from_json(cls, path) -> "AppProfile":
        """Construct an AppProfile from a json file."""
        with open(path) as f:
            data = json.load(f)
        version_saved = Version(data.get("version", "0.0.1"))
        if "plugins" in data:
            data["plugins"] = _migrate_plugin_names(data["plugins"])
        self = cls(**data)
        if version_saved < Version(_current_version()):
            for place, version_added in DEFAULT_PLUGINS:
                if version_added > version_saved and place not in self.plugins:
                    # Add the default plugin that is implemented after the profile was
                    # saved.
                    self.plugins.append(place)
        return self

    @classmethod
    def default(cls, save: bool = False) -> "AppProfile":
        """Return the default profile."""
        prof = AppProfile()
        if save and not (profile_dir() / f"{prof.name}.json").exists():
            prof.save()
        return prof

    def save(self, path: str | Path | None = None) -> None:
        """Save profile as a json file."""
        if path is None:
            path = self.profile_path()
        json_string = json.dumps(self.model_dump(), indent=4)
        with open(path, "w") as f:
            f.write(json_string)
        return None

    def profile_path(self) -> Path:
        """Path to this profile."""
        return profile_dir() / f"{self.name}.json"

    def with_name(self, name: str) -> "AppProfile":
        """Return a new profile with a new name."""
        return self.model_copy(update={"name": name})

    def with_plugins(self, plugins: list[str]) -> "AppProfile":
        """Return a new profile with new plugins."""
        return self.model_copy(update={"plugins": plugins})

    def with_plugin_configs(self, configs: dict[str, dict[str, Any]]) -> "AppProfile":
        """Return a new profile with new plugin configs."""
        return self.model_copy(update={"plugin_configs": configs})

    def with_startup_commands(self, command_ids: Iterable[str]) -> "AppProfile":
        """Return a new profile with new startup commands.

        The parameters of the commands that are already in the startup commands are
        kept, and new commands are executed without parameters.
        """
        params = dict(self.startup_commands)
        commands = [(cmd, params.get(cmd)) for cmd in command_ids]
        return self.model_copy(update={"startup_commands": commands})

    def with_warning_filters(self, filters: list[WarningFilter]) -> "AppProfile":
        """Return a new profile with new warning filters."""
        return self.model_copy(update={"warning_filters": list(filters)})

    def is_warning_filtered(self, warning: warnings.WarningMessage) -> bool:
        """True if the warning should not be shown in the GUI.

        Filters are checked in order and the first matched one determines the result,
        just like the filters of the built-in `warnings` module.
        """
        for filt in self.warning_filters:
            if filt.matches(warning):
                return True
        return False

    def with_keybinding_override(self, key: str, command_id: str) -> "AppProfile":
        """Return a new profile with new keybind overrides."""
        _overrides = self.keybinding_overrides.copy()
        for entry in _overrides:
            if entry.command_id == command_id:
                if key:
                    entry.key = key
                else:
                    _overrides.remove(entry)
                break
        else:
            if key:
                _overrides.append(KeyBindingOverride(key=key, command_id=command_id))
        return self.model_copy(update={"keybinding_overrides": _overrides})

    def update_plugin_config(self, plugin_id: str, **kwargs) -> None:
        """Update the config of the plugin specified by `plugin_id`"""
        from himena.plugins import AppActionRegistry
        from himena.plugins.widget_plugins import WidgetCallbackBase

        reg = AppActionRegistry.instance()
        configs = self.plugin_configs.copy()
        # NOTE: during development, keys of cur_config and configs[plugin_id] may
        # differ. `cur_config` has all the keys that should exist in the current
        # implementation.
        cur_config = reg._plugin_default_configs[plugin_id].as_dict()
        if plugin_id in configs:
            # Profile already has the plugin config
            for ckey, cval in configs[plugin_id].items():
                if ckey in cur_config:
                    cur_config[ckey] = cval
        for k, v in kwargs.items():
            if k in cur_config:
                cur_config[k]["value"] = v
        configs[plugin_id] = cur_config
        self.with_plugin_configs(configs).save()

        # update existing dock widgets with the new config
        params = {}
        for key, opt in cur_config.items():
            params[key] = opt["value"]
        if cb := WidgetCallbackBase.instance_for_command_id(plugin_id):
            for dock in cb._all_widgets:
                # the internal widget should always has the method "update_configs"
                dock.update_configs(params)

    @field_validator("startup_commands", mode="before")
    def _validate_startup_commands(cls, value):
        # The settings dialog of older versions saved the command IDs only.
        if isinstance(value, list):
            return [(each, None) if isinstance(each, str) else each for each in value]
        return value

    @field_validator("name")
    def _validate_name(cls, value):
        # check if value is a valid file name
        if not all(c in ALLOWED_LETTERS for c in value):
            raise ValueError(f"Invalid profile name: {value}")
        return value


def load_app_profile(name: str, *, create_default: bool = False) -> AppProfile:
    path = profile_dir() / f"{name}.json"
    if path.exists():
        try:
            prof = AppProfile.from_json(path)
        except json.JSONDecodeError as e:
            raise ValueError(
                f"Could not load profile {name!r}. Probably the file is corrupted. "
                f"Please manually fix {path}.\nOriginal error ... \n\n"
                f"{type(e).__name__}: {e}",
            ) from None
        return prof
    if create_default:
        AppProfile.default().with_name(name).save(path)
        return AppProfile.from_json(path)
    raise ValueError(
        f"Profile {name!r} does not exist. Please create a new profile with:\n"
        f"$ himena --new {name}"
    )


def iter_app_profiles() -> Iterable[AppProfile]:
    for path in profile_dir().glob("*.json"):
        try:
            yield AppProfile.from_json(path)
        except Exception:
            warnings.warn(f"Could not load profile {path}.")


def new_app_profile(name: str, backend: Literal["qt", "web"] = "qt") -> AppProfile:
    """Create a new profile that uses the given GUI backend."""
    path = profile_dir() / f"{name}.json"
    if path.exists():
        raise ValueError(f"Profile {name!r} already exists.")
    profile = AppProfile(name=name, backend=backend)
    profile.save(path)
    return profile


def parse_profile_spec(spec: str) -> tuple[str, Literal["qt", "web", "web.native"]]:
    """Parse "name[backend]" (such as "myprof[web]") into the name and the backend.

    The backend is "qt" if not given.
    """
    _allowed = ("qt", "web", "web.native")
    if match := re.fullmatch(r"(.*)\[([^\[\]]*)\]", spec.strip()):
        name, backend = match.group(1).strip(), match.group(2).strip().lower()
        if backend not in _allowed:
            raise ValueError(
                f"Unknown backend {backend!r} in {spec!r}. Must be one of {_allowed}."
            )
        return name, backend
    return spec.strip(), "qt"


def remove_app_profile(name: str) -> None:
    """Remove an existing profile."""
    path = profile_dir() / f"{name}.json"
    return path.unlink()
