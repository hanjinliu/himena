"""File dialog of the web backend.

The browser cannot give the path of a local file, so the dialog browses the file
system of the server (the himena process), like the file dialog of a desktop
application. The server is usually the same computer as the browser.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import string
import sys
from typing import Any, Callable, Literal

from nicegui import ui
from nicegui.element import Element
from nicegui.events import GenericEventArguments

FileDialogMode = Literal["r", "w", "rm", "d"]

_DEFAULT_CAPTIONS = {
    "r": "Open File",
    "rm": "Open Files",
    "w": "Save File",
    "d": "Open Directory",
}
_ACCEPT_LABELS = {"r": "Open", "rm": "Open", "w": "Save", "d": "Select Folder"}
_ALL_FILES = "All Files (*)"


class FileDialog(Element, component="components/filedialog.js"):
    """Contents of the file dialog.

    `on_done` is called with the selected path(s), or None if canceled.
    """

    def __init__(
        self,
        mode: FileDialogMode,
        *,
        caption: str | None = None,
        start_path: str | Path | None = None,
        allowed_extensions: list[str] | None = None,
        extension_default: str | None = None,
        on_done: Callable[[Path | list[Path] | None], Any] | None = None,
    ) -> None:
        super().__init__()
        if mode not in _ACCEPT_LABELS:
            raise ValueError(f"Invalid file dialog mode {mode!r}.")
        self._mode = mode
        self._extension_default = extension_default
        self._filters = _make_filters(allowed_extensions)
        self._filter_index = 0
        self._on_done = on_done
        self._pending: Path | None = None  # path waiting for overwrite confirmation
        directory, filename = _split_start_path(start_path, mode)
        self._dir = directory
        self._props["mode"] = mode
        self._props["caption"] = caption or _DEFAULT_CAPTIONS[mode]
        self._props["acceptLabel"] = _ACCEPT_LABELS[mode]
        self._props["filters"] = [label for label, _ in self._filters]
        self._props["filter"] = 0
        self._props["filename"] = filename
        self._props["places"] = _places()
        self._props["path"] = str(directory)
        self._props["parent"] = ""
        self._props["entries"] = []
        self._props["error"] = ""
        self._props["confirm"] = ""
        self.on("navigate", self._on_navigate)
        self.on("filter", self._on_filter)
        self.on("accept", self._on_accept)
        self.on("confirm", self._on_confirm)
        self.on("cancel", lambda: self._finish(None))
        if not self.list_directory(directory):
            self.list_directory(Path.home())

    @property
    def directory(self) -> Path:
        """The directory shown in the dialog."""
        return self._dir

    def list_directory(self, path: Path) -> bool:
        """Show the contents of the directory (False if it cannot be read)."""
        _, patterns = self._filters[self._filter_index]
        try:
            entries = _scan(path, dirs_only=self._mode == "d", patterns=patterns)
        except OSError as e:
            self._set_error(f"Cannot open {path}: {e.strerror or e}")
            return False
        self._dir = path
        parent = path.parent
        self._props["path"] = str(path)
        self._props["parent"] = "" if parent == path else str(parent)
        self._props["entries"] = entries
        self._props["error"] = ""
        self._props["confirm"] = ""
        self._pending = None
        self.update()
        return True

    def accept(self, text: str) -> None:
        """Accept the file name text (same as clicking the accept button)."""
        text = text.strip()
        mode = self._mode
        if mode == "d":
            target = self._resolve(text) if text else self._dir
            if not target.is_dir():
                return self._set_error(f"{target} is not a folder.")
            return self._finish(target)
        if mode == "rm":
            names = _split_names(text)
            if not names:
                return self._set_error("Select one or more files.")
            paths = [self._resolve(name) for name in names]
            if len(paths) == 1 and paths[0].is_dir():
                self.list_directory(paths[0])
                return None
            if missing := [p.name for p in paths if not p.is_file()]:
                return self._set_error(f"File not found: {', '.join(missing)}")
            return self._finish(paths)
        if not text:
            return self._set_error("Enter a file name.")
        path = self._resolve(text)
        if path.is_dir():
            self.list_directory(path)
            return None
        if mode == "r":
            if not path.is_file():
                return self._set_error(f"File not found: {path.name}")
            return self._finish(path)
        # mode == "w"
        if path.suffix == "" and self._extension_default:
            path = path.with_suffix(self._extension_default)
        if not path.parent.is_dir():
            return self._set_error(f"Folder not found: {path.parent}")
        if path.exists():
            self._pending = path
            self._props["confirm"] = f"{path.name} already exists. Replace it?"
            self._props["error"] = ""
            self.update()
            return None
        return self._finish(path)

    def _resolve(self, text: str) -> Path:
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = self._dir / path
        return path

    def _set_error(self, message: str) -> None:
        self._props["error"] = message
        self.update()

    def _finish(self, result: Path | list[Path] | None) -> None:
        if self._on_done is not None:
            self._on_done(result)

    def _on_navigate(self, e: GenericEventArguments) -> None:
        args = e.args or {}
        if name := args.get("name"):
            path = self._dir / name
        else:
            path = Path(str(args.get("path", ""))).expanduser()
            if not path.is_absolute():
                path = self._dir / path
        if path.is_dir():
            self.list_directory(path)
        else:
            self._set_error(f"{path} is not a folder.")

    def _on_filter(self, e: GenericEventArguments) -> None:
        index = int(e.args)
        if 0 <= index < len(self._filters):
            self._filter_index = index
            self._props["filter"] = index
            self.list_directory(self._dir)

    def _on_accept(self, e: GenericEventArguments) -> None:
        self.accept(str(e.args or ""))

    def _on_confirm(self, e: GenericEventArguments) -> None:
        path, self._pending = self._pending, None
        self._props["confirm"] = ""
        self.update()
        if e.args and path is not None:
            self._finish(path)


async def exec_file_dialog(
    mode: FileDialogMode,
    **kwargs,
) -> Path | list[Path] | None:
    """Show the file dialog and wait for the result.

    Must be called in the context of the client (and the slot to place the dialog).
    """
    with ui.dialog() as dialog, ui.card().classes("himena-file-dialog-card"):
        FileDialog(mode, on_done=dialog.submit, **kwargs)
    try:
        return await dialog
    finally:
        dialog.delete()


def _normalize_extension(ext: str) -> str:
    ext = ext.strip().lstrip("*")
    if ext and not ext.startswith("."):
        ext = "." + ext
    return ext


def _make_filters(allowed: list[str] | None) -> list[tuple[str, list[str]]]:
    """List of (label, extensions) of the file filters."""
    filters: list[tuple[str, list[str]]] = []
    if allowed:
        exts = [e for e in (_normalize_extension(ext) for ext in allowed) if e]
        if exts:
            filters.append((" ".join(f"*{e}" for e in exts), exts))
    filters.append((_ALL_FILES, []))
    return filters


def _split_start_path(
    start_path: str | Path | None, mode: FileDialogMode
) -> tuple[Path, str]:
    """Split the start path into (directory, file name)."""
    if start_path is None:
        return Path.cwd(), ""
    path = Path(start_path).expanduser().absolute()
    if path.is_dir():
        return path, ""
    if path.parent.is_dir():
        return path.parent, path.name if mode == "w" else ""
    return Path.cwd(), path.name if mode == "w" else ""


def _split_names(text: str) -> list[str]:
    """Split the file name text: `"a.txt" "b.txt"` -> ["a.txt", "b.txt"]."""
    if '"' in text:
        return [name for name in re.findall(r'"([^"]+)"', text) if name.strip()]
    return [text] if text else []


def _is_hidden(name: str, st: os.stat_result | None) -> bool:
    if name.startswith("."):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def _scan(path: Path, dirs_only: bool, patterns: list[str]) -> list[list[Any]]:
    """List the entries as [name, is_dir, size, mtime] (folders first)."""
    lower_patterns = [p.lower() for p in patterns]
    out: list[list[Any]] = []
    with os.scandir(path) as it:
        for entry in it:
            try:
                st = entry.stat()
                is_dir = entry.is_dir()
            except OSError:
                continue
            if _is_hidden(entry.name, st):
                continue
            if not is_dir:
                if dirs_only:
                    continue
                if lower_patterns and not entry.name.lower().endswith(
                    tuple(lower_patterns)
                ):
                    continue
            out.append(
                [entry.name, int(is_dir), -1 if is_dir else st.st_size, st.st_mtime]
            )
    out.sort(key=lambda e: (not e[1], e[0].lower()))
    return out


def _places() -> list[dict[str, str]]:
    """Shortcuts to the common folders and the drives."""
    home = Path.home()
    places = [{"label": "Home", "path": str(home)}]
    for name in ["Desktop", "Documents", "Downloads"]:
        if (home / name).is_dir():
            places.append({"label": name, "path": str(home / name)})
    if sys.platform == "win32":
        if listdrives := getattr(os, "listdrives", None):
            drives = listdrives()
        else:
            drives = [
                f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")
            ]
        places.extend({"label": d.rstrip("\\"), "path": d} for d in drives)
    else:
        places.append({"label": "/", "path": "/"})
    return places
