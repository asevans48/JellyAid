"""One generic QRunnable: runs fn(ctx) off the UI thread and reports through signals."""
from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(object)  # the exception
    progress = Signal(int, int, str)
    message = Signal(object)  # free-form payload for per-item status
    finished = Signal()


class WorkContext:
    """Passed to the worker function: cancel event plus thread-safe reporting."""

    def __init__(self, signals: WorkerSignals, cancel: threading.Event) -> None:
        self._signals = signals
        self.cancel = cancel

    def progress(self, done: int, total: int, text: str = "") -> None:
        self._signals.progress.emit(done, total, text)

    def message(self, payload: Any) -> None:
        self._signals.message.emit(payload)


class Worker(QRunnable):
    def __init__(self, fn: Callable[[WorkContext], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            value = self.fn(WorkContext(self.signals, self.cancel_event))
        except Exception as exc:  # reported to the UI, never swallowed silently
            log.error("Background task failed: %s\n%s", exc, traceback.format_exc())
            self.signals.error.emit(exc)
        else:
            self.signals.result.emit(value)
        finally:
            self.signals.finished.emit()

    def cancel(self) -> None:
        self.cancel_event.set()


_live: set[Worker] = set()


def run_in_background(fn: Callable[[WorkContext], Any], on_result: Callable | None = None,
                      on_error: Callable | None = None, on_progress: Callable | None = None,
                      on_message: Callable | None = None,
                      pool: QThreadPool | None = None) -> Worker:
    """Start fn(ctx) in the pool. Callbacks run on the UI thread."""
    worker = Worker(fn)
    if on_result:
        worker.signals.result.connect(on_result)
    if on_error:
        worker.signals.error.connect(on_error)
    if on_progress:
        worker.signals.progress.connect(on_progress)
    if on_message:
        worker.signals.message.connect(on_message)
    _live.add(worker)
    worker.signals.finished.connect(lambda: _live.discard(worker))
    (pool or QThreadPool.globalInstance()).start(worker)
    return worker


class JobBridge(QObject):
    """Carries JobQueue callbacks (worker threads) onto the UI thread."""

    state = Signal(object, str)
    done = Signal(object, object)
    error = Signal(object, object)
    call = Signal(object)  # run a callable on the UI thread

    def __init__(self) -> None:
        super().__init__()
        self.call.connect(lambda fn: fn())


_bridge: JobBridge | None = None


def bridge() -> JobBridge:
    global _bridge
    if _bridge is None:
        _bridge = JobBridge()
    return _bridge


def on_ui(fn: Callable[[], Any]) -> None:
    """Schedule fn on the UI thread (safe to call from any thread)."""
    bridge().call.emit(fn)


def ask_on_ui(fn: Callable[[], Any], timeout: float | None = None) -> Any:
    """Run fn on the UI thread and block the calling worker thread until it returns."""
    box: dict = {}
    done = threading.Event()

    def wrapped():
        try:
            box["value"] = fn()
        finally:
            done.set()

    on_ui(wrapped)
    done.wait(timeout)
    return box.get("value")
