"""Serialize connection requests, retries and cleanup outside the UI thread."""

import os
import threading
from functools import partial

from .adb import AdbConnection, SetupRequired
from .model import TITLES, Options
from .streaming import StreamingSession


def platform_backend(options, video, stop, emit):
    if os.name == "nt":
        from .windows import Backend

        return Backend(options, video, stop, emit)
    from .linux import backend

    return backend(options, video, stop, emit)


class HostController:
    """One owner thread finishes teardown before starting the latest request."""

    def __init__(
        self, callback, connection_factory=AdbConnection, backend_factory=platform_backend
    ):
        self.callback = callback
        self.connection_factory = connection_factory
        self.backend_factory = backend_factory
        self.condition = threading.Condition(threading.RLock())
        self.publish_lock = threading.RLock()
        self.generation = self.sequence = 0
        self.enabled = self.shutting_down = False
        self.options = Options()
        self.cancel = self.runtime = None
        self.thread = threading.Thread(target=self._run, name="SidecarHost", daemon=True)
        self.thread.start()

    def _emit(self, state, detail, generation=None, **values):
        with self.publish_lock:
            with self.condition:
                if generation is not None and generation != self.generation:
                    return
                self.sequence += 1
                event = dict(
                    state=state,
                    title=TITLES[state],
                    detail=detail,
                    sequence=self.sequence,
                    generation=self.generation,
                    active=self.enabled,
                    **values,
                )
            try:
                self.callback(event)
            except Exception:
                # A closed UI must not prevent socket/display cleanup.
                pass

    def _cancel_current(self):
        if self.cancel:
            self.cancel.set()
        if self.runtime:
            self.runtime.interrupt()
        self.condition.notify_all()

    def start(self, options):
        options = options if isinstance(options, Options) else Options.parse(options)
        with self.condition:
            self.options = options
            self.enabled = True
            self.generation += 1
            generation = self.generation
            self._cancel_current()
        self._emit("preparing", "화면 설정을 적용하고 있어요…", generation)

    def pause(self):
        with self.condition:
            self.enabled = False
            self.generation += 1
            self._cancel_current()
        self._emit("paused", "다시 시작하면 태블릿을 자동으로 찾습니다.")

    def close(self, wait=True):
        self.pause()
        with self.condition:
            self.shutting_down = True
            self.condition.notify_all()
        if wait:
            self.thread.join(timeout=12)

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.enabled or self.shutting_down)
                if self.shutting_down:
                    return
                generation = self.generation
                cancel = self.cancel = threading.Event()
                emit = partial(self._emit, generation=generation)
                runtime = self.runtime = StreamingSession(
                    self.options,
                    cancel,
                    emit,
                    self.connection_factory,
                    self.backend_factory,
                )
            try:
                runtime.run()
            except SetupRequired as error:
                with self.condition:
                    if generation == self.generation:
                        self.enabled = False
                emit("error", str(error))
            except Exception as error:
                if not cancel.is_set():
                    emit("error", str(error) or "연결이 종료됐어요. 다시 연결합니다.")
                    cancel.wait(2)
            finally:
                with self.condition:
                    if self.cancel is cancel:
                        self.cancel = self.runtime = None
            with self.condition:
                if generation == self.generation and self.enabled and not cancel.is_set():
                    self.condition.wait(timeout=1)
