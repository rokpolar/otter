"""Turns the Windows virtual monitor on for a session and off again afterwards."""

import ctypes as C
import json
import os
import sys
import threading
import time
from pathlib import Path

from ..domain.errors import SetupRequired
from ..i18n import _
from .win32 import (
    CDS_NORESET,
    CDS_UPDATEREGISTRY,
    DEVICE,
    DEVMODE,
    DISPLAY_ATTACHED,
    DISPLAY_MIRROR,
    DISPLAY_PRIMARY,
    DM_DISPLAY_GEOMETRY,
    EDD_GET_DEVICE_INTERFACE_NAME,
    ENUM_CURRENT_SETTINGS,
    load_user32,
)

BUNDLED_DRIVER = "Virtual Display Driver"


class DisplayList:
    """Win32 display enumeration and mode changes."""

    user = None

    def _mode(self, name: str, index: int = ENUM_CURRENT_SETTINGS) -> DEVMODE | None:
        mode = DEVMODE(size=C.sizeof(DEVMODE))
        return mode if self.user.EnumDisplaySettingsW(name, index, C.byref(mode)) else None

    def _devices(self) -> list[DEVICE]:
        devices: list[DEVICE] = []
        while True:
            device = DEVICE(size=C.sizeof(DEVICE))
            if not self.user.EnumDisplayDevicesW(None, len(devices), C.byref(device), 0):
                return [d for d in devices if not d.flags & DISPLAY_MIRROR]
            devices.append(device)

    def _identity(self, device):
        monitor = DEVICE(size=C.sizeof(DEVICE))
        if (
            self.user.EnumDisplayDevicesW(
                device.name, 0, C.byref(monitor), EDD_GET_DEVICE_INTERFACE_NAME
            )
            and monitor.id
        ):
            return ("interface", monitor.id.casefold())
        return ("adapter", device.name, device.id, device.key, device.description)

    def _change(self, name, mode, flags):
        if hasattr(C, "set_last_error"):
            C.set_last_error(0)
        result = self.user.ChangeDisplaySettingsExW(
            name, C.byref(mode) if mode else None, None, flags, None
        )
        if result:
            error = C.get_last_error() if hasattr(C, "get_last_error") else None
            print(
                f"ChangeDisplaySettingsExW({name}, flags={flags}) returned {result}, "
                f"GetLastError={error}",
                file=sys.stderr,
            )
        return result


class VirtualMonitor(DisplayList):
    """Owns the monitor only while Otter is the one that turned it on. One the user keeps on is
    never turned off."""

    # Turning it off moves its windows to the main monitor, so a short disconnect must not.
    KEEP_ON = 15.0

    def __init__(self):
        self.lock = threading.RLock()
        self.timer: threading.Timer | None = None
        self.identity: tuple | None = None

    @staticmethod
    def _note() -> Path:
        """Exists while the monitor is on because of Otter, so a killed host is cleaned up after."""
        folder = os.environ.get("OTTER_CONFIG_DIR") or Path(os.environ["LOCALAPPDATA"]) / "Otter"
        return Path(folder) / "virtual-monitor.json"

    def hold(self) -> None:
        """Keep it on for a new session."""
        with self.lock:
            self._stop_timer()

    def release(self) -> None:
        with self.lock:
            self._stop_timer()
            if self.identity is not None:
                self.timer = threading.Timer(self.KEEP_ON, self._expire)
                self.timer.daemon = True
                self.timer.start()

    def turn_on(self, user, name: str, identity: tuple, mode: DEVMODE) -> None:
        with self.lock:
            self.user = user
            note = self._note()
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(json.dumps(identity), encoding="utf-8")
            self.identity = identity
            # Windows refuses to attach a monitor in one step. Resetting only this one afterwards
            # leaves the other monitors alone.
            result = self._change(name, mode, CDS_UPDATEREGISTRY | CDS_NORESET)
            result = result or self._change(name, None, 0)
            if result:
                self._detach(name)
                self.turn_off()
                error = RuntimeError if result == -1 else SetupRequired
                raise error(_("Couldn't apply the virtual display position."))

    def turn_off(self) -> None:
        with self.lock:
            self._stop_timer()
            if self.identity is None:
                return
            for device in self._devices():
                if device.flags & DISPLAY_ATTACHED and self._identity(device) == self.identity:
                    # The main monitor can't be turned off. The note makes the next start try again.
                    if device.flags & DISPLAY_PRIMARY or self._detach(device.name):
                        return
            self.identity = None
            self._note().unlink(missing_ok=True)

    def recover(self) -> None:
        """Turn off a monitor left on by a host that was killed."""
        try:
            identity = tuple(json.loads(self._note().read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return
        with self.lock:
            self.user = load_user32()
            self.identity = identity
            self.turn_off()

    def turn_off_new(self, timeout: float = 10) -> bool:
        """For setup: Windows turns a newly installed monitor on by itself, a moment later."""
        self.user = load_user32()
        deadline = time.monotonic() + timeout
        while True:
            for device in self._devices():
                if (
                    device.description == BUNDLED_DRIVER
                    and device.flags & DISPLAY_ATTACHED
                    and not device.flags & DISPLAY_PRIMARY
                ):
                    return not self._detach(device.name)
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.25)

    def _detach(self, name: str) -> int:
        off = DEVMODE(size=C.sizeof(DEVMODE), fields=DM_DISPLAY_GEOMETRY)
        return self._change(name, off, CDS_UPDATEREGISTRY)

    def _expire(self) -> None:
        with self.lock:
            # A session may have taken it back while this thread waited for the lock.
            if self.timer is threading.current_thread():
                self.turn_off()

    def _stop_timer(self) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None


VIRTUAL_MONITOR = VirtualMonitor()
