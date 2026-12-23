"""The settings and the connection that the main window and the settings window share."""

import os
import threading
from dataclasses import replace

from gi.repository import GLib
from otter_sidecar import i18n
from otter_sidecar.application.controller import HostController
from otter_sidecar.domain.model import Options, TransportConfig

from .camera import Setup, inspect, run_helper
from .settings import SidecarSettingsStore
from .status import ConnectionMemory, HostStatus, host_status, priority

STARTING = {"state": "preparing", "detail": "", "starting": True}
LOWER_QUALITY = {"bitrate": 4, "fps": 30}


class HostSession:
    def __init__(self):
        self.store = SidecarSettingsStore()
        self.options = self.store.load() or Options()
        self.language = self.store.load_language()  # "" follows the system.
        if self.language:
            self._apply_language()
        self._shown_language = i18n.current_language()
        self.memory = ConnectionMemory()
        self.wifi: dict = {}
        self.camera: dict = {}  # The tablet camera in this connection; empty when not offered.
        self.camera_problem = ""
        self.preparing_camera = False
        self.mic: dict = {}  # The tablet microphone, likewise.
        self.active = True
        self.save_failed = False
        self.listeners: list = []
        self._event = STARTING
        self._video: dict | None = None
        self._code_wanted = False
        self._sharing_requested = False
        self._return_to_usb = False  # Only the open code moved the connection to Wi-Fi.
        self._running = self.options.transport.kind  # The connection method the host last got.
        self._timers = {"restart": 0, "limit": 0}
        self._closed = False
        self.controller = HostController(lambda event: GLib.idle_add(self._apply, event))

    @property
    def status(self) -> HostStatus:
        return host_status(
            self._event, self.active, self.wifi, self.memory, self.options, self._video
        )

    @property
    def priority(self) -> int | None:
        """None at the 4 Mbps of "Lower quality", so that all three priorities can be picked."""
        if self.options.bitrate == LOWER_QUALITY["bitrate"]:
            return None
        return priority(self.options.bitrate, self._video["bitrate"] if self._video else 0)

    @property
    def resolution_note(self) -> str:
        """Why the picture on the tablet is smaller than one side asked for, while it is live."""
        return self._video.get("resolutionNote", "") if self._video else ""

    @property
    def preparing_code(self) -> bool:
        return self._code_wanted

    def start(self) -> None:
        self.active = True
        self.memory.reset()
        self._event = STARTING
        self._start_host()
        self._notify()

    def pause(self) -> None:
        self._cancel("restart")
        self._code_wanted = self.active = False
        self.controller.pause()

    def update(self, **changes) -> None:
        """Saves the settings and, while running, reconnects with them."""
        options = replace(self.options, **changes)
        if self._closed or options == self.options:
            return
        self.options = options
        self._save()
        if self.active:
            self._expect_restart()
            self._after("restart", 350, self._restart)
        self._notify()

    def _save(self) -> None:
        try:
            self.store.save(self.options, self.language)
            self.save_failed = False
        except OSError:
            self.save_failed = True

    def set_language(self, language: str) -> None:
        """Saves the app language. The windows already open keep theirs until Otter restarts."""
        self.language = language
        self._save()
        self._apply_language()
        self._notify()

    def _apply_language(self) -> None:
        if not os.environ.get("OTTER_LANG"):
            i18n.set_language(self.language or i18n.detect_language())

    @property
    def restart_for_language(self) -> bool:
        return i18n.current_language() != self._shown_language

    def lower_quality(self) -> None:
        self.update(**LOWER_QUALITY)

    def prioritize(self, bitrate: int) -> None:
        """Picking a priority also undoes the frame rate of "Lower quality"."""
        lowered = LOWER_QUALITY.items() <= vars(self.options).items()
        self.update(bitrate=bitrate, **({"fps": 0} if lowered else {}))

    def set_transport(self, kind: str) -> None:
        """Wi-Fi as the connection method needs this PC to accept Wi-Fi connections."""
        self._return_to_usb = False
        if kind == "wifi":
            self._ensure_sharing()
        self.update(transport=TransportConfig(kind))

    def set_sharing(self, on: bool) -> None:
        if on:
            self._ensure_sharing()
            return
        self._sharing_requested = self._code_wanted = False
        self.set_transport("usb")
        self.send("sharing", False)

    def create_code(self) -> None:
        """A code is for connecting over Wi-Fi, so it also makes Wi-Fi the connection method."""
        self._code_wanted = True
        return_to_usb = self._return_to_usb or not self.options.transport.is_wifi
        self.set_transport("wifi")
        self._return_to_usb = return_to_usb
        if not self.active:
            self.start()
        self._invite_when_ready()
        self._notify()

    def cancel_code(self) -> None:
        """Goes back to USB when making the code is what left it."""
        self._code_wanted = False
        self.send("cancel")
        if self._return_to_usb:
            self.set_transport("usb")

    def prepare_camera(self, *arguments: str) -> None:
        """Shows Ubuntu's administrator prompt, so only ever call this for a press of a button."""
        if self.preparing_camera:
            return
        self.preparing_camera, self.camera_problem = True, ""
        self._notify()

        def work() -> None:
            problem = run_helper(*arguments)
            GLib.idle_add(self._camera_prepared, problem, "--forget" not in arguments)

        threading.Thread(target=work, name="OtterPrepareCamera", daemon=True).start()

    def _camera_prepared(self, problem: str, reconnect: bool) -> bool:
        self.preparing_camera, self.camera_problem = False, problem
        if not problem and reconnect:
            self.camera_changed()
        elif not self._closed:
            self._notify()
        return GLib.SOURCE_REMOVE

    def camera_changed(self) -> None:
        """The tablet hears about the camera once per connection, right at its start."""
        if self._closed:
            return
        if self.active and not self.camera and inspect().state == Setup.READY:
            self._restart()
        self._notify()

    def decide(self, allow: bool) -> None:
        if allow:
            self._return_to_usb = False
        self.send("approve" if allow else "decline", self.wifi.get("approval"))

    def send(self, action: str, value=None) -> None:
        self.controller.wifi_command(action, value)

    def diagnostics_text(self) -> str:
        return self.controller.diagnostics(self.options)

    def close(self) -> None:
        self._closed = True
        for name in self._timers:
            self._cancel(name)
        self.controller.close(wait=False)

    def _start_host(self) -> None:
        if self.options.transport.is_wifi:
            self._ensure_sharing()
        self._running = self.options.transport.kind
        self.controller.start(self.options)

    def _ensure_sharing(self) -> None:
        # Asking again would close the open code and the connection.
        if not self._sharing_requested:
            self._sharing_requested = True
            self.send("sharing", True)

    def _restart(self) -> None:
        if self.active:
            self._expect_restart()
            self._start_host()

    def _expect_restart(self) -> None:
        # A tablet on the old connection method won't come back on the new one.
        if self.options.transport.kind != self._running:
            self.memory.reset()
        else:
            self.memory.restart()
        self._after("limit", 8000, self._restart_took_too_long)

    def _restart_took_too_long(self) -> None:
        self.memory.restarting = False
        self._notify()

    def _apply(self, event: dict) -> bool:
        if self._closed:
            return GLib.SOURCE_REMOVE
        if event.get("wifi") is not None:
            self.wifi = event["wifi"]
            if self.wifi.get("activePeer"):
                self._return_to_usb = False
            self._invite_when_ready()
        elif event.get("camera") is not None:
            self.camera = event["camera"]
        elif event.get("mic") is not None:
            self.mic = event["mic"]
        else:
            self.active = event.get("active", self.active)
            self.memory.observe(event)
            self._event = event
            if event.get("width"):
                self._video = event
            elif event["state"] != "streaming":
                self._video = None
            if not self.active:
                self._code_wanted = False
        self._notify()
        return GLib.SOURCE_REMOVE

    def _invite_when_ready(self) -> None:
        if self._code_wanted and self.wifi.get("port"):
            self._code_wanted = False
            self.send("invite")

    def _notify(self) -> None:
        for listener in list(self.listeners):
            listener()

    def _after(self, name: str, milliseconds: int, action) -> None:
        self._cancel(name)

        def fire() -> bool:
            self._timers[name] = 0
            action()
            return GLib.SOURCE_REMOVE

        self._timers[name] = GLib.timeout_add(milliseconds, fire)

    def _cancel(self, name: str) -> None:
        if self._timers[name]:
            GLib.source_remove(self._timers[name])
            self._timers[name] = 0
