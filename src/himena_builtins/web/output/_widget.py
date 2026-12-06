"""Output dock widget of the web backend (standard output and logging)."""

from __future__ import annotations

import io
import logging
import sys
import threading
from typing import TYPE_CHECKING, Any, Callable, TextIO

from nicegui import ui

from himena.plugins import validate_protocol
from himena.web import _server
from himena_builtins._output import LOG_LEVELS

if TYPE_CHECKING:
    from himena_builtins._output import OutputConfig

# Number of the items kept in a log view (the oldest ones are dropped)
MAX_LINES = 5000


def _level_class(levelno: int) -> str:
    """CSS class of a log entry of the given level."""
    if levelno >= logging.ERROR:
        return "himena-log-error"
    if levelno >= logging.WARNING:
        return "himena-log-warning"
    if levelno < logging.INFO:
        return "himena-log-debug"
    return ""


class WebLogView(ui.log):
    """A read-only text view to which text is appended.

    Text can be written as a stream (`write`): a line is not finished until a newline
    is written, so `print("a", end="")` and `print("b")` make one line "ab". Log
    entries (`add_entry`) are added as one item even if they have multiple lines.
    """

    def __init__(self, max_lines: int | None = MAX_LINES) -> None:
        super().__init__(max_lines=max_lines)
        self.classes("himena-log-view")
        self._open_line: ui.label | None = None

    def write(self, text: str) -> None:
        """Write text as a stream."""
        parts = text.split("\n")
        last = len(parts) - 1
        for i, part in enumerate(parts):
            # NOTE: an empty part between two newlines is an empty line
            if part or (i < last and self._open_line is None):
                if self._open_line is None:
                    self._open_line = self._add_item(part)
                else:
                    self._open_line.set_text(self._open_line.text + part)
            if i < last:
                self._open_line = None
        self._trim()

    def add_entry(self, text: str, classes: str = "") -> None:
        """Add an entry (may have multiple lines) as a new item."""
        self._open_line = None
        self._add_item(text, classes)
        self._trim()

    def lines(self) -> list[str]:
        """Return the text of the items."""
        return [item.text for item in self.default_slot.children]

    def clear(self) -> WebLogView:
        self._open_line = None
        return super().clear()

    def _add_item(self, text: str, classes: str = "") -> ui.label:
        with self:
            label = ui.label(text)
        if classes:
            label.classes(classes)
        return label

    def _trim(self) -> None:
        children = self.default_slot.children
        while self.max_lines is not None and len(children) > self.max_lines:
            if children[0] is self._open_line:
                self._open_line = None
            self.remove(0)


class WebOutputWidget(ui.element):
    """The frontend of the output widget, with the "stdout" and "log" tabs."""

    def __init__(self) -> None:
        super().__init__("div")
        self.classes("himena-output")
        self._on_delete: Callable[[], Any] | None = None
        with self:
            self._tabs = ui.tabs(value="stdout")
            # NOTE: tabs are justified below the breakpoint width by default
            self._tabs.props("dense no-caps align=left breakpoint=0")
            self._tabs.classes("himena-output-tabs")
            with self._tabs:
                ui.tab("stdout")
                ui.tab("log")
            with ui.tab_panels(self._tabs, value="stdout", animated=False) as panels:
                panels.classes("himena-output-panels")
                with ui.tab_panel("stdout"):
                    self._stdout = WebLogView()
                with ui.tab_panel("log"):
                    with ui.element("div").classes("himena-output-log-options"):
                        self._log_level = ui.select(LOG_LEVELS, value="INFO")
                        self._log_level.props("dense outlined options-dense")
                        self._log_level.classes("himena-compact-field")
                        self._log_level.tooltip("Minimum level of the logs to show")
                        self._log_filter = ui.input(placeholder="Log filter text")
                        self._log_filter.props("dense outlined clearable")
                        self._log_filter.classes("himena-compact-field")
                        self._log_filter.tooltip(
                            "Only show the logs of this logger and its children "
                            "(such as 'himena')"
                        )
                    self._logger = WebLogView()

    def _handle_delete(self) -> None:
        # NOTE: this may be called before __init__ finishes
        if callback := getattr(self, "_on_delete", None):
            self._on_delete = None
            callback()
        super()._handle_delete()


class _StdoutStream(io.TextIOBase):
    """A file-like object that sends the written text to the output widget."""

    def __init__(self, interface: OutputInterface) -> None:
        super().__init__()
        self._interface = interface

    @property
    def encoding(self) -> str:
        return "utf-8"

    def writable(self) -> bool:
        return True

    def write(self, msg: str) -> int:
        """Handle the print event."""
        self._interface._write_stdout(msg)
        return len(msg)

    def flush(self) -> None:
        """Do nothing."""


class OutputInterface(logging.Handler):
    """A widget for displaying the standard output and logs.

    When this widget is opened, all the outputs to the standard output and loggings
    are redirected to this widget. In the logging tab, you can filter the logs by
    the log level and the module name.
    """

    _instances: dict[str, OutputInterface] = {}

    def __init__(self) -> None:
        super().__init__()
        self._widget = WebOutputWidget()
        self._client = self._widget.client
        self._logger = logging.getLogger()
        self._stdout_stream = _StdoutStream(self)
        self._prev_stdout: TextIO | None = None
        self._default_handlers = self._logger.handlers.copy()
        self._logger.setLevel(logging.INFO)
        # True while the widget is being updated (in the GUI thread). Any output during
        # the update is not sent to the widget to avoid infinite recursion.
        self._updating = threading.local()
        self._widget._on_delete = self.disconnect
        self._widget._log_level.on_value_change(lambda e: self.set_log_level(e.value))
        self._widget._log_filter.on_value_change(
            lambda e: self.set_log_filter(e.value or "")
        )

    def emit(self, record: logging.LogRecord) -> None:
        """Handle the logging event."""
        try:
            log_entry = self.format(record)
        except Exception:
            self.handleError(record)
            return
        cls = _level_class(record.levelno)
        self._send(self._widget._logger.add_entry, log_entry, cls)

    def set_log_level(self, level: str) -> None:
        log_level = getattr(logging, level)
        self._logger.setLevel(log_level)

    def set_log_filter(self, text: str) -> None:
        text = text.strip()
        for hnd in self._logger.handlers:
            hnd.filters.clear()
            if text:
                hnd.addFilter(logging.Filter(text))

    def connect_stdout(self) -> None:
        if sys.stdout is not self._stdout_stream:
            self._prev_stdout = sys.stdout
            sys.stdout = self._stdout_stream

    def disconnect_stdout(self) -> None:
        if sys.stdout is self._stdout_stream:
            sys.stdout = self._prev_stdout or sys.__stdout__

    def connect_logger(self) -> None:
        default = self._logger
        for handler in list(default.handlers):
            default.removeHandler(handler)
        default.addHandler(self)

    def disconnect_logger(self) -> None:
        default = self._logger
        if self not in default.handlers:
            return  # the handlers were already changed by others
        default.removeHandler(self)
        for handler in self._default_handlers:
            if handler not in default.handlers:
                default.addHandler(handler)

    def disconnect(self) -> None:
        """Restore the standard output and the handlers of the root logger."""
        self.disconnect_logger()
        self.disconnect_stdout()

    # NOTE: `close` is not overridden to disconnect, because `logging.Handler.close` is
    # called for all the handlers by `logging.config.dictConfig` (uvicorn calls it when
    # the server starts) and at exit.

    @validate_protocol
    def native_widget(self) -> WebOutputWidget:
        return self._widget

    def update_configs(self, cfg: OutputConfig) -> None:
        fmt = cfg.format.encode("utf-8").decode("unicode_escape")
        self.setFormatter(logging.Formatter(fmt=fmt, datefmt=cfg.date_format))

    def _write_stdout(self, text: str) -> None:
        if not self._send(self._widget._stdout.write, text):
            if (prev := self._prev_stdout) is not None:
                prev.write(text)

    def _send(self, func: Callable[..., Any], *args: Any) -> bool:
        """Call `func(*args)` in the GUI thread; False if it cannot be sent."""
        if self._widget.is_deleted or getattr(self._updating, "value", False):
            return False

        def _run():
            if self._widget.is_deleted:
                return
            self._updating.value = True
            try:
                func(*args)
            finally:
                self._updating.value = False

        _server.call_in_gui_thread(_run, client=self._client)
        return True


def get_widget(id: str = "default") -> OutputInterface:
    interf = OutputInterface()
    interf.connect_stdout()
    interf.connect_logger()
    OutputInterface._instances[id] = interf
    return interf
