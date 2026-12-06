"""Viewer of a web page (web backend)."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

from nicegui import ui

from himena._descriptors import NoNeedToSave
from himena.consts import StandardType
from himena.plugins import validate_protocol
from himena.types import WidgetDataModel

# The page in the frame can do almost everything it can do in a browser tab, except
# navigating the page of the application away ("allow-top-navigation" is not given).
_SANDBOX = " ".join(
    [
        "allow-downloads",
        "allow-forms",
        "allow-modals",
        "allow-popups",
        "allow-popups-to-escape-sandbox",
        "allow-same-origin",
        "allow-scripts",
    ]
)
_PERMISSIONS = "clipboard-read; clipboard-write; fullscreen"
_HINT = "Enter a URL, or the port number of a server on this computer, above."
# a port number at the beginning, such as "8000" or "8888/lab"
_PORT_FIRST = re.compile(r"\d+([/?#]|$)")
# a scheme such as "https:" or "javascript:" ("localhost:8000" has no scheme)
_SCHEME = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)")


def normalize_url(text: str) -> str:
    """Normalize the user input into an http(s) URL.

    The scheme is "http" for the local host and "https" for the others, if not given.
    A port number alone means a server on the local host.

    >>> normalize_url("8888/lab")
    'http://localhost:8888/lab'
    >>> normalize_url("example.com/docs")
    'https://example.com/docs'
    """
    text = text.strip()
    if text == "":
        raise ValueError("URL is empty.")
    if _PORT_FIRST.match(text):
        text = f"localhost:{text}"
    elif text.startswith(":"):
        text = f"localhost{text}"
    if not _SCHEME.match(text):
        scheme = "http" if _is_local_host(urlsplit(f"//{text}").hostname) else "https"
        text = f"{scheme}://{text}"
    parts = urlsplit(text)
    # NOTE: other schemes such as "javascript:" must not be shown in the frame
    if parts.scheme not in ("http", "https"):
        raise ValueError(f"Only http or https URLs are allowed, got {text!r}.")
    if not parts.hostname:
        raise ValueError(f"{text!r} has no host name.")
    try:
        parts.port  # noqa: B018 (raises ValueError if the port is invalid)
    except ValueError:
        raise ValueError(f"{text!r} has an invalid port number.") from None
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path or "/", parts.query, parts.fragment)
    )


def url_title(url: str) -> str:
    """Short title for the URL, such as "localhost:8000/lab"."""
    parts = urlsplit(url)
    path = "" if parts.path == "/" else parts.path
    return f"{parts.netloc}{path}"


def _is_local_host(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class WebUrlView(ui.element):
    """Viewer of a web page, such as a dashboard served on this computer.

    The model value is the URL (an empty string for no page). Enter the URL, or the
    port number of a server on this computer, in the address bar of the control widget.

    The page is shown in a frame of the browser, so "localhost" is the computer on
    which the browser runs. Some web sites refuse to be shown in a frame; open them in
    the browser with the control widget.
    """

    __himena_widget_id__ = "builtins:WebUrlView"
    __himena_display_name__ = "Built-in Web Page Viewer"

    def __init__(self):
        super().__init__("div")
        self.classes("himena-url-view")
        self._url = ""
        self._reload_count = 0
        with self:
            self._frame = ui.element("iframe").classes("himena-url-frame")
            self._hint = ui.label(_HINT).classes("himena-url-hint")
        self._frame._props["sandbox"] = _SANDBOX
        self._frame._props["allow"] = _PERMISSIONS
        self._frame.set_visibility(False)
        self._control = WebUrlViewControl(self)

    @property
    def url(self) -> str:
        """URL of the page shown (empty if no page is shown)."""
        return self._url

    def set_url(self, url: str) -> None:
        """Show the page of the URL (an empty string to show nothing)."""
        if url.strip() == "":
            self._url = ""
            self._frame._props.pop("src", None)
        else:
            self._url = normalize_url(url)
            self._frame._props["src"] = self._url
        self._frame.set_visibility(bool(self._url))
        self._hint.set_visibility(not self._url)
        self._control.set_url_text(self._url)

    def reload(self) -> None:
        """Load the page of the URL again."""
        if not self._url:
            return
        # A new frame (of a new key) is created by Vue. Setting the same "src" does not
        # reload the page, and the page in the frame of another origin cannot be
        # reloaded from the application.
        self._reload_count += 1
        self._frame._props["key"] = f"{self._frame.id}-{self._reload_count}"

    @validate_protocol
    def update_model(self, model: WidgetDataModel[str]):
        if not isinstance(model.value, str):
            raise TypeError(f"Input value must be a URL string, got {model.value!r}.")
        self.set_url(model.value)

    @validate_protocol
    def to_model(self) -> WidgetDataModel[str]:
        return WidgetDataModel(
            value=self._url,
            type=self.model_type(),
            title=url_title(self._url) if self._url else None,
            save_behavior_override=NoNeedToSave(),
        )

    @validate_protocol
    def model_type(self) -> str:
        return StandardType.URL

    @validate_protocol
    def size_hint(self) -> tuple[int, int]:
        return 640, 480

    @validate_protocol
    def control_widget(self) -> WebUrlViewControl:
        return self._control


class WebUrlViewControl(ui.element):
    """Address bar of the web page viewer."""

    def __init__(self, view: WebUrlView):
        super().__init__("div")
        self.classes("himena-control himena-url-control")
        self._view = view
        with self:
            self._url_edit = ui.input(placeholder="URL or port number")
            self._url_edit.props("dense outlined").classes("himena-url-edit")
            self._reload_btn = self._button("refresh", "Reload", view.reload)
            self._open_btn = self._button("open_in_new", "Open in Browser", None)
        self._url_edit.on("keydown.enter", self._on_enter)
        # open the page from the browser (a popup opened by the server is blocked)
        self._open_btn.on(
            "click",
            js_handler=(
                f"() => {{ const f = getHtmlElement({view._frame.id});"
                " if (f && f.src) window.open(f.src, '_blank', 'noopener'); }"
            ),
        )

    @property
    def url_edit(self) -> ui.input:
        return self._url_edit

    def set_url_text(self, url: str) -> None:
        self._url_edit.set_value(url)
        # the address bar of an empty page gets the focus when shown
        self._url_edit._props["autofocus"] = url == ""

    def _on_enter(self) -> None:
        self._view.set_url(self._url_edit.value or "")

    def _button(self, icon: str, tooltip: str, on_click) -> ui.button:
        btn = ui.button(icon=icon, on_click=on_click, color=None)
        btn.props("flat dense size=sm").classes("himena-control-button")
        btn.tooltip(tooltip)
        return btn
