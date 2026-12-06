"""Server-side plumbing of the web backend.

Threading model
---------------
The asyncio event loop that runs the NiceGUI (uvicorn) server plays the role of the Qt
main thread: all the browser events are handled in that thread and all the NiceGUI
elements must be updated from that thread. Calls from other threads (e.g. the done
callback of a future) must be scheduled with `call_in_gui_thread`.

Before the server starts, the thread that constructs the main window is regarded as
the GUI thread, so that the main window can be prepared in a script before calling
`ui.show(run=True)`.

Persistent client
-----------------
NiceGUI usually creates a new client (a new set of elements) for every page request.
A himena main window must keep its state while the browser reloads the page or opens
the page in another tab, so the web backend creates one client per main window and
serves it for all the requests to the page path.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import sys
from typing import TYPE_CHECKING, Any, Callable

from himena.app import EventLoopHandler

# NOTE: FastAPI resolves the annotation of the route function at runtime.
from fastapi import Request

if TYPE_CHECKING:
    from nicegui import Client

_LOGGER = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 49280

# NiceGUI deletes a client if the browser does not reconnect within this time. The
# client of a himena main window must survive page reloads and closing the browser tab,
# so the timeout is effectively infinite.
_RECONNECT_TIMEOUT_FOREVER = 60 * 60 * 24 * 365 * 10


def gui_loop() -> asyncio.AbstractEventLoop | None:
    """Return the running event loop of the NiceGUI server, if any."""
    from nicegui import core

    loop = core.loop
    if loop is not None and loop.is_running():
        return loop
    return None


def in_gui_thread() -> bool:
    """True if the current thread is the GUI thread."""
    loop = gui_loop()
    if loop is None:
        return True
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


def call_in_gui_thread(
    func: Callable[..., Any],
    *args,
    client: Client | None = None,
) -> None:
    """Call `func(*args)` in the GUI thread (immediately if already in it).

    If `client` is given, the function is called in the context of the client so that
    NiceGUI elements created in the function are added to the client.
    """

    def _run():
        if client is None:
            return func(*args)
        if client.is_deleted:
            return None
        with client:
            return func(*args)

    if in_gui_thread():
        _run()
    else:
        gui_loop().call_soon_threadsafe(_run)
    return None


def create_persistent_client(path: str, title: str = "himena") -> Client:
    """Create a NiceGUI client that is served for every request to `path`."""
    from nicegui import Client, core
    from nicegui.page import page
    from fastapi.responses import Response

    page_obj = page(path, title=title, reconnect_timeout=_RECONNECT_TIMEOUT_FOREVER)
    client = Client(page_obj)

    async def _serve(request: Request) -> Response:
        if client.is_deleted:
            return Response("This himena window was closed.", status_code=410)
        # NOTE: These are private attributes of NiceGUI. `_request` is used to resolve
        # the client IP etc. and `_pinned_tab_id` restricts the client to the browser
        # tab that connected first. A himena window is shared by all the tabs that open
        # the page (as a desktop application is shared by all the screens), so we
        # unpin it every time the page is requested.
        client._request = request
        client._pinned_tab_id = None
        return client.build_response(request)

    core.app.remove_route(path)
    core.app.add_api_route(path, _serve, methods=["GET"], include_in_schema=False)
    return client


class WebEventLoopHandler(EventLoopHandler):
    """Event loop handler that runs the NiceGUI server."""

    _web_instances: dict[str, WebEventLoopHandler] = {}

    def __init__(self, name: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        # NOTE: EventLoopHandler.__init__ is not called because it registers the
        # instance to the registry shared with the Qt handler. The inter-process socket
        # of the Qt application is not used (port=-1).
        self._name = name
        self._server_socket = None
        self._host = "localhost"
        self._port = -1
        self._web_host = host
        self._web_port = port
        self._page_path = "/"
        self._open_browser = True
        self._is_running = False
        self._is_native = False

    @classmethod
    def create(cls, name: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        if name not in cls._web_instances:
            cls._web_instances[name] = cls(name, host, port)
        return cls._web_instances[name]

    @property
    def url(self) -> str:
        """URL of the main window page."""
        return f"http://{self._web_host}:{self._web_port}{self._page_path}"

    def get_app(self):
        """Return the FastAPI app of NiceGUI."""
        from nicegui import app

        return app

    def run_app(self):
        """Start the NiceGUI server and block until it stops."""
        from nicegui import app, ui

        if self._is_running or gui_loop() is not None:
            return None
        self._is_running = True
        if self._is_native:
            icon = _native_icon_path()
            # NiceGUI sets the favicon as the window icon only on Windows. pywebview
            # also reads this argument (GTK, Qt and WinForms).
            app.native.start_args.setdefault("icon", str(icon))
        else:
            icon = _icon_path()
        try:
            ui.run(
                host=self._web_host,
                port=self._web_port,
                title="himena",
                favicon=icon,
                reload=False,
                show=self._page_path if self._open_browser else False,
                show_welcome_message=True,
                reconnect_timeout=_RECONNECT_TIMEOUT_FOREVER,
                native=self._is_native,
                window_size=(1000, 720) if self._is_native else None,
            )
        finally:
            self._is_running = False

    def process_events(self):
        """Nothing to do; updates are sent by the server loop."""


class WebNativeEventLoopHandler(WebEventLoopHandler):
    """Event loop handler that runs the NiceGUI server in native mode."""

    @classmethod
    def create(cls, name: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        if name not in cls._web_instances:
            self = cls(name, host, port)
            self._is_native = True
            cls._web_instances[name] = self
        return cls._web_instances[name]


_RESOURCES = Path(__file__).parent.parent / "resources"


def _icon_path() -> Path:
    """Path of the icon of the browser tab."""
    return _RESOURCES / "icon.svg"


def _native_icon_path() -> Path:
    """Path of the icon of the native window.

    The window icon cannot be an SVG file. On Windows, it must be an ICO file, because
    both NiceGUI (`LoadImageW` of the Win32 API) and pywebview (WinForms) read it as an
    icon file.
    """
    if sys.platform == "win32":
        return _RESOURCES / "icon.ico"
    return _RESOURCES / "icon-96x96.png"
