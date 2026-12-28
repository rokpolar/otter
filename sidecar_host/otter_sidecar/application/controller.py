"""Serialize connection requests, retries, and cleanup outside the UI thread."""

import threading
from dataclasses import replace
from functools import partial

from ..backends import create_camera_sink, create_mic_sink, create_platform_backend
from ..domain.errors import SetupRequired
from ..domain.model import TITLES, Options
from ..i18n import _
from ..network.service import WifiService
from ..transport.adb import AdbConnection
from .diagnostics import DiagnosticsReport, EventLog
from .streaming import StreamingSession


class HostController:
    """Single-owner worker thread that finishes teardown before starting the latest request."""

    def __init__(
        self,
        callback,
        connection_factory=AdbConnection,
        backend_factory=create_platform_backend,
        wifi_connection_factory=None,
        camera_factory=create_camera_sink,
        mic_factory=create_mic_sink,
    ):
        self.callback = callback
        self.connection_factory = connection_factory
        self.wifi = WifiService(self._wifi_status)
        self.wifi_connection_factory = wifi_connection_factory or self.wifi.connection
        self.backend_factory = backend_factory
        self.camera_factory = camera_factory
        self.mic_factory = mic_factory
        self.condition = threading.Condition(threading.RLock())
        self.publish_lock = threading.RLock()
        self.generation = 0
        self.sequence = 0
        self.enabled = False
        self.shutting_down = False
        self.options = Options()
        self.cancel: threading.Event | None = None
        self.runtime: StreamingSession | None = None
        self.log = EventLog()
        self.thread = threading.Thread(target=self._run, name="OtterSidecarHost", daemon=True)
        self.thread.start()

    def _wifi_status(self, status):
        # Invitations are confined to the UI channel. Never append the status payload to EventLog.
        with self.publish_lock:
            if self.shutting_down:
                return
            try:
                self.callback(dict(state="wifi", wifi=status))
            except Exception:
                pass  # As in _emit: a failing UI must not end the Wi-Fi worker.

    def _media_status(self, kind: str, status: dict) -> None:
        """The state and format of the tablet's "camera" or "mic". Pictures and sound never leave
        the pipeline."""
        with self.publish_lock:
            if self.shutting_down:
                return
            if status:
                self.log.add(f"{kind}: " + ", ".join(f"{k}={v}" for k, v in status.items()))
            try:
                self.callback({"state": kind, kind: status})
            except Exception:
                pass  # As in _emit: a closed UI must not prevent cleanup.

    def wifi_command(self, action, value=None):
        if action == "disconnect" and self.options.transport.is_wifi:
            self.pause()
        if action == "lower":
            if self.enabled and self.options.transport.is_wifi:
                self.start(replace(self.options, bitrate=4, fps=30))
        else:
            self.wifi.command(action, value)

    def _emit(self, state: str, detail: str, generation: int | None = None, **values) -> None:
        with self.publish_lock:
            with self.condition:
                if generation is not None and generation != self.generation:
                    return
                self.sequence += 1
                event = dict(
                    state=state,
                    title=_(TITLES[state]),
                    detail=detail,
                    sequence=self.sequence,
                    generation=self.generation,
                    active=self.enabled,
                    **values,
                )
            if "rtt" in values:
                self.log.add(
                    f"Wi-Fi RTT {values['rtt']} ms, queue {values['queueMs']} ms, write {values['writeMs']} ms, drops {values['dropped']}, receive {values['report']}"
                )
            self.log.add(f"{state}: {event['title']} | {detail}")
            try:
                self.callback(event)
            except Exception:
                # A closed UI must not prevent socket/display cleanup.
                pass

    def _cancel_current(self) -> None:
        if self.cancel:
            self.cancel.set()
        if self.runtime:
            self.runtime.interrupt()
        self.condition.notify_all()

    def diagnostics(self, options) -> str:
        """Plain text for the user to copy: environment, settings, and recent events."""
        return DiagnosticsReport.build(options, self.log.recent())

    def start(self, options) -> None:
        parsed = options if isinstance(options, Options) else Options.parse(options)
        with self.condition:
            self.options = parsed
            if parsed.transport.is_wifi and parsed.transport.port != self.wifi.port:
                self.wifi.command("port", parsed.transport.port)
            self.enabled = True
            self.generation += 1
            generation = self.generation
            self._cancel_current()
        # `starting`: no tablet has answered yet, so the UI can keep saying it is waiting for one.
        self._emit("preparing", _("Applying display settings…"), generation, starting=True)

    def pause(self) -> None:
        if self.wifi.worker:
            self.wifi.command("cancel")
        with self.condition:
            self.enabled = False
            self.generation += 1
            self._cancel_current()
        self._emit("paused", "")

    def close(self, wait: bool = True) -> None:
        self.pause()
        with self.condition:
            self.shutting_down = True
            self.condition.notify_all()
        self.wifi.close(wait)
        if wait:
            self.thread.join(timeout=12)

    def _run(self) -> None:
        previous_generation = None
        previous_serial = ""
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.enabled or self.shutting_down)
                if self.shutting_down:
                    return
                generation = self.generation
                if generation != previous_generation:
                    previous_generation = generation
                    retries = 0
                cancel = self.cancel = threading.Event()
                emit = partial(self._emit, generation=generation)
                runtime = self.runtime = StreamingSession(
                    self.options,
                    cancel,
                    emit,
                    self.connection_factory,
                    self.backend_factory,
                    self.wifi_connection_factory,
                    self.wifi,
                    self.camera_factory,
                    partial(self._media_status, "camera"),
                    self.mic_factory,
                    partial(self._media_status, "mic"),
                )
                runtime.previous_serial = previous_serial
            delay = 1
            try:
                runtime.run()
            except SetupRequired as error:
                with self.condition:
                    if generation == self.generation:
                        self.enabled = False
                emit("error", str(error))
            except Exception as error:
                if not cancel.is_set():
                    emit("error", str(error) or _("The connection closed. Reconnecting."))
                    if runtime.first_frame.is_set():
                        retries = 0
                    delay = 0.4 if retries == 0 else 3
                    retries += 1
            finally:
                if isinstance(runtime.connection, AdbConnection) and runtime.connection.serial:
                    previous_serial = runtime.connection.serial
                with self.condition:
                    if self.cancel is cancel:
                        self.cancel = None
                        self.runtime = None
            with self.condition:
                if generation == self.generation and self.enabled and not cancel.is_set():
                    self.condition.wait(timeout=delay)
