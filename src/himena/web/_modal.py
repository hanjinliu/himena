"""Run synchronous code that waits for dialogs shown in the browser.

himena commands are synchronous: `ui.exec_file_dialog()` returns only after the user
closes the dialog. In the web backend, dialogs are shown by the asyncio event loop,
which must not be blocked while a dialog is open. Commands are therefore run in a
worker thread that takes turns with the event loop thread:

- While the worker runs, the event loop thread waits for it. The worker can update the
  NiceGUI elements as if it were the event loop thread, because nothing else runs.
- When the worker asks for a dialog, the worker waits and the event loop runs until the
  dialog is closed. Then the result is passed back to the worker.

Only one of the two threads runs at a time.
"""

from __future__ import annotations

import threading
from typing import Any, Awaitable, Callable, TypeVar

_T = TypeVar("_T")
_local = threading.local()


class _Turn:
    """Synchronization between the event loop thread and a worker thread."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._request: Callable[[], Awaitable[Any]] | None = None
        self._response: tuple[Any, BaseException | None] = (None, None)
        self._done = False
        self._value: Any = None
        self._error: BaseException | None = None

    # called in the worker thread

    def run_worker(self, func: Callable[[], Any]) -> None:
        _local.turn = self
        try:
            self._value = func()
        except BaseException as exc:
            self._error = exc
        finally:
            _local.turn = None
            with self._cond:
                self._done = True
                self._cond.notify_all()

    def request(self, show: Callable[[], Awaitable[_T]]) -> _T:
        with self._cond:
            self._request = show
            self._cond.notify_all()
            while self._request is not None:
                self._cond.wait()
            value, error = self._response
            self._response = (None, None)
        if error is not None:
            raise error
        return value

    # called in the event loop thread

    def wait_for_worker(self) -> Callable[[], Awaitable[Any]] | None:
        """Block until the worker finishes (None) or requests a dialog."""
        with self._cond:
            while not self._done and self._request is None:
                self._cond.wait()
            return None if self._done else self._request

    def resume(self, value: Any, error: BaseException | None) -> None:
        with self._cond:
            self._response = (value, error)
            self._request = None
            self._cond.notify_all()

    def result(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._value


async def run_with_dialogs(func: Callable[[], _T]) -> _T:
    """Run `func()` so that it can call `wait_for_dialog`.

    This coroutine must be awaited in the event loop thread. It blocks the event loop
    while `func` is running, except while `func` waits for a dialog.
    """
    turn = _Turn()
    thread = threading.Thread(
        target=turn.run_worker, args=(func,), name="himena-command", daemon=True
    )
    thread.start()
    while (show := turn.wait_for_worker()) is not None:
        try:
            value = await show()
        except BaseException as exc:
            turn.resume(None, exc)
        else:
            turn.resume(value, None)
    thread.join()
    return turn.result()


def can_wait_for_dialog() -> bool:
    """True if the current thread is a worker started by `run_with_dialogs`."""
    return getattr(_local, "turn", None) is not None


def wait_for_dialog(show: Callable[[], Awaitable[_T]]) -> _T:
    """Let the event loop run `await show()` and return its result.

    Must be called in a worker started by `run_with_dialogs`.
    """
    turn: _Turn | None = getattr(_local, "turn", None)
    if turn is None:
        raise RuntimeError("wait_for_dialog() must be called in a command.")
    return turn.request(show)
