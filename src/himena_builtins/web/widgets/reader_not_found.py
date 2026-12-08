"""Widget of the files that no reader plugin can read, for the web backend."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from nicegui import ui

from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.types import WidgetDataModel
from himena.web import _modal
from himena.workflow import RemoteReaderMethod

if TYPE_CHECKING:
    from himena.widgets import MainWindow, SubWindow

CMD_OPEN_AS_TEXT = "builtins:open-as-text-anyway"
PREVIEW_BYTES = 4096  # bytes read for the preview
_PREVIEW_LINES = 40
_HEX_BYTES = 256  # bytes shown in the hex dump of a binary file
_MAX_LISTED_FILES = 10


class WebReaderNotFound(ui.element):
    """No reader function is defined for the file.

    The content of the file is not read yet. The file information and the beginning of
    the file are shown, to tell what the file is. "Open as Text" does not guarantee that
    the file can be opened as text and does not check the file size. Please make sure
    the file is actually a text file by yourself (the preview tells it).

    Remote files are also supported (without the preview).
    """

    __himena_widget_id__ = "builtins:WebReaderNotFound"
    __himena_display_name__ = "Reader Not Found"

    def __init__(self, himena_ui: MainWindow | None = None):
        super().__init__("div")
        self.classes("himena-reader-not-found")
        self._ui = himena_ui
        self._value: Path | list[Path] | None = None
        with self:
            with ui.element("div").classes("himena-rnf-header"):
                ui.icon("help_outline").classes("himena-rnf-icon")
                with ui.element("div").classes("himena-rnf-heading"):
                    self._title = ui.label("").classes("himena-rnf-title")
                    self._message = ui.label("").classes("himena-rnf-message")
            self._info = ui.element("div").classes("himena-rnf-info")
            with ui.element("div").classes("himena-rnf-buttons"):
                self._open_btn = ui.button(
                    "Open as Text", icon="article", on_click=self._open_as_text
                )
                self._open_btn.props("outline dense no-caps size=sm")
            self._preview_title = ui.label("").classes("himena-rnf-preview-title")
            self._preview = ui.label("").classes("himena-rnf-preview")

    @validate_protocol
    def update_model(self, model: WidgetDataModel[Path | list[Path]]):
        value = model.value
        if isinstance(value, (list, tuple)):
            paths = [Path(p) for p in value]
            self._value = paths
        elif isinstance(value, (str, Path)):
            paths = [Path(value)]
            self._value = paths[0]
        else:
            raise TypeError(f"Expected a path or a list of paths, got {type(value)}")
        remote = _remote_reader(model)
        self._info.clear()
        if len(paths) == 1:
            self._show_file(paths[0], remote)
        else:
            self._show_files(paths)

    @validate_protocol
    def to_model(self) -> WidgetDataModel[Path | list[Path]]:
        # NOTE: "Open as Text" closes the window before the command finishes, so the
        # title must be known without asking the (closed) window.
        return WidgetDataModel(
            value=self._value, type=self.model_type(), title=self._title.text or None
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.READER_NOT_FOUND

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 420, 360

    @property
    def file_paths(self) -> list[Path]:
        if self._value is None:
            return []
        if isinstance(self._value, list):
            return list(self._value)
        return [self._value]

    @property
    def preview_text(self) -> str:
        """The text shown as the preview of the file."""
        return self._preview.text

    def _show_file(self, path: Path, remote: RemoteReaderMethod | None) -> None:
        self._title.set_text(path.name)
        if path.suffix:
            msg = f"No reader plugin is available for the {path.suffix!r} files."
        else:
            msg = "No reader plugin is available for this file."
        self._message.set_text(msg)
        self._open_btn.set_enabled(True)
        self._set_tooltip(self._open_btn, "Read the file as a text file")
        if remote is not None:
            self._add_info("Host", f"{remote.username}@{remote.host}")
            self._add_info("Path", path.as_posix())
            self._set_preview("", "The content of a remote file is not previewed.")
            return
        self._add_info("Folder", str(path.parent))
        try:
            stat = path.stat()
        except OSError:
            self._add_info("Size", "unknown")
            self._set_preview("", "The file is not found.")
            return
        self._add_info("Size", _format_size(stat.st_size))
        modified = datetime.fromtimestamp(stat.st_mtime)
        self._add_info("Modified", modified.strftime("%Y-%m-%d %H:%M:%S"))
        if not path.is_file():
            self._set_preview("", "")
            return
        try:
            with path.open("rb") as f:
                head = f.read(PREVIEW_BYTES)
        except OSError as e:
            self._set_preview("", f"The file cannot be read ({e}).")
            return
        truncated = stat.st_size > len(head)
        if not head:
            self._set_preview("", "The file is empty.")
        elif _looks_binary(head):
            self._set_preview(
                hex_dump(head[:_HEX_BYTES]),
                f"First {min(len(head), _HEX_BYTES)} bytes (binary file)",
            )
            self._set_tooltip(
                self._open_btn, "The file looks binary, but it is read as text anyway"
            )
        else:
            text, encoding = _decode(head)
            lines = text.splitlines()
            if len(lines) > _PREVIEW_LINES:
                lines = lines[:_PREVIEW_LINES]
                truncated = True
            elif truncated and len(lines) > 1:
                lines = lines[:-1]  # the last line may be cut in the middle
            text = "\n".join(lines)
            if truncated:
                text += "\n..."
            self._set_preview(text, f"Beginning of the file (text, {encoding})")

    def _show_files(self, paths: list[Path]) -> None:
        self._title.set_text(f"{len(paths)} files")
        self._message.set_text("No reader plugin can read these files together.")
        self._open_btn.set_enabled(False)
        self._set_tooltip(self._open_btn, "Only one file can be opened as text")
        if parents := {p.parent for p in paths}:
            if len(parents) == 1:
                self._add_info("Folder", str(next(iter(parents))))
        names = [p.name for p in paths[:_MAX_LISTED_FILES]]
        if (rest := len(paths) - len(names)) > 0:
            names.append(f"... and {rest} more")
        self._set_preview("\n".join(names), "Files")

    def _add_info(self, key: str, value: str) -> None:
        with self._info:
            ui.label(key).classes("himena-rnf-key")
            ui.label(value).classes("himena-rnf-value")

    def _set_preview(self, text: str, title: str) -> None:
        self._preview.set_text(text)
        self._preview.set_visibility(bool(text))
        self._preview_title.set_text(title)
        self._preview_title.set_visibility(bool(title))

    def _set_tooltip(self, element: ui.element, text: str) -> None:
        element._props["title"] = text
        element.update()

    def _window(self) -> SubWindow | None:
        if self._ui is None:
            return None
        for win in self._ui.iter_windows():
            if win.widget is self:
                return win
        return None

    async def _open_as_text(self) -> None:
        if (win := self._window()) is None:
            return
        ui_ = self._ui
        await _run_as_command(
            ui_, lambda: ui_.exec_action(CMD_OPEN_AS_TEXT, window_context=win)
        )


async def _run_as_command(himena_ui: MainWindow, func: Callable[[], Any]) -> None:
    """Run the function as a command is (in a worker, with dialogs allowed)."""
    backend = getattr(himena_ui, "_backend_main_window", None)
    if backend is None or not hasattr(backend, "_call_reporting_errors"):
        func()
        return
    await _modal.run_with_dialogs(lambda: backend._call_reporting_errors(func))


def _remote_reader(model: WidgetDataModel) -> RemoteReaderMethod | None:
    try:
        step = model.workflow.last()
    except Exception:
        return None
    return step if isinstance(step, RemoteReaderMethod) else None


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    for unit in ("KB", "MB", "GB"):
        size /= 1024
        if size < 1024:
            break
    return f"{size:.2f} {unit}"


def _looks_binary(head: bytes) -> bool:
    """Guess if the bytes are of a binary file, as `file` or `grep` does."""
    if b"\x00" in head:
        return True
    # control characters other than the white spaces are rare in text files
    controls = sum(1 for b in head if b < 32 and b not in (9, 10, 12, 13, 27))
    return controls > len(head) * 0.1


def _decode(head: bytes) -> tuple[str, str]:
    """Decode the head of a file (the last character may be incomplete)."""
    import chardet

    encoding = chardet.detect(head).get("encoding") or "utf-8"
    if encoding == "ascii":
        encoding = "utf-8"
    try:
        return head.decode(encoding, errors="replace"), encoding
    except LookupError:
        return head.decode("utf-8", errors="replace"), "utf-8"


def hex_dump(data: bytes, width: int = 16) -> str:
    """Hex dump of the bytes, as `hexdump -C` shows."""
    lines = []
    for offset in range(0, len(data), width):
        chunk = data[offset : offset + width]
        hexes = " ".join(f"{b:02x}" for b in chunk)
        chars = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{offset:08x}  {hexes:<{width * 3 - 1}}  |{chars}|")
    return "\n".join(lines)
