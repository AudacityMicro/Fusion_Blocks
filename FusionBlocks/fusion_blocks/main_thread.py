"""Run functions on Fusion's main thread from the server thread.

Fusion's API may only be used from its main thread. The server thread puts a
job on a queue and fires a Fusion custom event; Fusion calls our handler on the
main thread, which runs every queued job and wakes the waiting server thread.
"""

import queue
import threading
import traceback

import adsk.core

from . import config
from .server import RemoteCallError


class _Job:
    __slots__ = ("fn", "kwargs", "done", "result", "error", "cancelled")

    def __init__(self, fn, kwargs):
        self.fn = fn
        self.kwargs = kwargs
        self.done = threading.Event()
        self.result = None
        self.error = None
        self.cancelled = False


class MainThreadDispatcher:
    def __init__(self, app, event_id=config.MAIN_THREAD_EVENT_ID,
                 timeout=config.MAIN_THREAD_TIMEOUT_S):
        self._app = app
        self._event_id = event_id
        self._timeout = timeout
        self._queue = queue.Queue()
        self._main_thread = threading.current_thread()
        # A stale registration from a crashed run would make register fail.
        try:
            app.unregisterCustomEvent(event_id)
        except Exception:  # noqa: BLE001
            pass
        self._event = app.registerCustomEvent(event_id)
        self._handler = _Handler(self)
        self._event.add(self._handler)

    def call(self, fn, _timeout=None, **kwargs):
        """Run fn(**kwargs) on the main thread and return its result."""
        if threading.current_thread() is self._main_thread:
            return fn(**kwargs)  # already there; firing an event would deadlock
        timeout = _timeout or self._timeout
        job = _Job(fn, kwargs)
        self._queue.put(job)
        self._app.fireCustomEvent(self._event_id, "")
        if not job.done.wait(timeout):
            job.cancelled = True
            raise RemoteCallError(
                "Fusion did not respond within {} s (is a dialog open?)".format(timeout),
                error_type="Timeout")
        if job.error is not None:
            raise job.error
        return job.result

    def drain(self):
        """Run all queued jobs. Called on the main thread by the event handler."""
        while True:
            try:
                job = self._queue.get_nowait()
            except queue.Empty:
                return
            if job.cancelled:
                continue
            try:
                job.result = job.fn(**job.kwargs)
            except TypeError as e:
                # Bad parameters from the editor; keep the type so the server
                # answers 400 instead of 500.
                job.error = e
            except Exception as e:  # noqa: BLE001
                job.error = RemoteCallError(str(e), traceback.format_exc(), type(e).__name__)
            finally:
                job.done.set()

    def stop(self):
        try:
            self._event.remove(self._handler)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._app.unregisterCustomEvent(self._event_id)
        except Exception:  # noqa: BLE001
            pass
        # Release anyone still waiting.
        while True:
            try:
                job = self._queue.get_nowait()
            except queue.Empty:
                break
            job.error = RemoteCallError("Add-in is stopping", error_type="Stopped")
            job.done.set()


class _Handler(adsk.core.CustomEventHandler):
    def __init__(self, dispatcher):
        super().__init__()
        self._dispatcher = dispatcher

    def notify(self, args):
        self._dispatcher.drain()
