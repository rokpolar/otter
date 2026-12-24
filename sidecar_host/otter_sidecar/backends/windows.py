"""Windows display arrangement, FFmpeg capture, and Win32 SendInput pointer injection."""

import ctypes as C
import os
import sys
import threading
import time
from collections.abc import Iterator

from ..domain.errors import SetupRequired
from ..domain.model import Options, Rect, Video, adjacent
from ..i18n import _
from ..process import executable
from ..protocol.packets import Gesture, GestureKind, Touch
from .ffmpeg import FfmpegCapture
from .pointer import PointerBackend, WheelSteps
from .win32 import (
    CDS_TEST,
    DEVICE,
    DEVMODE,
    DISPLAY_ATTACHED,
    DISPLAY_MIRROR,
    DISPLAY_PRIMARY,
    DM_DISPLAY_GEOMETRY,
    EDD_GET_DEVICE_INTERFACE_NAME,
    ENUM_CURRENT_SETTINGS,
    ENUM_REGISTRY_SETTINGS,
    INPUT,
    INPUT_MOUSE,
    MOUSE,
    MOUSE_ABSOLUTE,
    MOUSE_HWHEEL,
    MOUSE_LEFT_DOWN,
    MOUSE_LEFT_UP,
    MOUSE_MOVE,
    MOUSE_RIGHT_DOWN,
    MOUSE_RIGHT_UP,
    MOUSE_VIRTUAL_DESKTOP,
    MOUSE_WHEEL,
    POINT,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_SWAPBUTTON,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    load_user32,
)

VIRTUAL_ADAPTER_KEYWORDS = ("virtual", "indirect", "idd", "spacedesk")
WHEEL_UNITS_PER_STEP = 24


class WindowsBackend(PointerBackend):
    """Windows display backend using Win32 ChangeDisplaySettingsExW, FFmpeg gdigrab, and SendInput."""

    def __init__(self, options: Options, video: Video, stop: threading.Event, emit):
        if os.name != "nt":
            raise SetupRequired(_("Run this on a Windows host."))
        super().__init__(options, video, stop, emit)
        self.user = load_user32()
        # 120 wheel units (one notch, about 3 lines) per 50 px of finger movement.
        self.wheel = WheelSteps(10)
        self.ffmpeg = executable("ffmpeg")
        self.rect: Rect | None = None
        self.original: DEVMODE | None = None
        self.applied: DEVMODE | None = None
        self.target: str | None = None
        self.identity = None
        self.geometry = None
        self._capture: FfmpegCapture | None = None

    def _mode(self, name: str, index: int = ENUM_CURRENT_SETTINGS) -> DEVMODE | None:
        mode = DEVMODE(size=C.sizeof(DEVMODE))
        return mode if self.user.EnumDisplaySettingsW(name, index, C.byref(mode)) else None

    def _displays(self) -> list[tuple[DEVICE, DEVMODE]]:
        displays: list[tuple[DEVICE, DEVMODE]] = []
        index = 0
        while True:
            device = DEVICE(size=C.sizeof(DEVICE))
            if not self.user.EnumDisplayDevicesW(None, index, C.byref(device), 0):
                break
            index += 1
            if device.flags & DISPLAY_MIRROR:  # Exclude mirroring drivers.
                continue
            mode = self._mode(device.name) or self._mode(device.name, ENUM_REGISTRY_SETTINGS)
            if mode and mode.width and mode.height:
                displays.append((device, mode))
        return displays

    secondary_up = 0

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

    def _current_target(self):
        matches = [
            d
            for d, mode in self._displays()
            if d.flags & DISPLAY_ATTACHED and self._identity(d) == self.identity
        ]
        if len(matches) != 1:
            return None, None
        device = matches[0]
        if bool(device.flags & DISPLAY_PRIMARY) != (self.options.mode == "mirror"):
            return None, None
        return device.name, self._mode(device.name)

    @staticmethod
    def _geometry(mode):
        return mode.position.x, mode.position.y, mode.width, mode.height, mode.orientation

    def prepare(self) -> Video:
        displays = self._displays()
        primary = next(((d, m) for d, m in displays if d.flags & DISPLAY_PRIMARY), None)
        if not primary:
            raise SetupRequired(_("Couldn't find the main display to share."))
        primary_device, primary_mode = primary
        primary_rect = Rect(
            primary_mode.position.x,
            primary_mode.position.y,
            primary_mode.width,
            primary_mode.height,
        )
        if self.options.mode == "mirror":
            self.identity = self._identity(primary_device)
            self.geometry = self._geometry(primary_mode)
            self.rect = primary_rect
            self.video = self.video.fit(primary_mode.width, primary_mode.height)
            return self._start_capture()

        device, original = self._select_virtual_display(displays)
        self.identity = self._identity(device)
        chosen = self._find_matching_mode(device.name)
        self.rect = adjacent(primary_rect, chosen.width, chosen.height, self.options.position)
        self._ensure_no_overlap(displays, primary_device.name, device.name)
        self._apply_virtual_display(device.name, original, chosen)
        return self._start_capture()

    def _select_virtual_display(
        self, displays: list[tuple[DEVICE, DEVMODE]]
    ) -> tuple[DEVICE, DEVMODE]:
        # Only use a virtual adapter explicitly identified by its driver. Never
        # repurpose a physical secondary monitor or silently mirror on failure.
        virtual = [
            (d, m)
            for d, m in displays
            if any(word in d.description.lower() for word in VIRTUAL_ADAPTER_KEYWORDS)
        ]
        if self.options.virtual_display:
            virtual = [(d, m) for d, m in virtual if d.name == self.options.virtual_display]
        active = [(d, m) for d, m in virtual if d.flags & DISPLAY_ATTACHED]
        candidates = [(d, m) for d, m in active if not (d.flags & DISPLAY_PRIMARY)]
        if virtual and not candidates and any(d.flags & DISPLAY_PRIMARY for d, m in virtual):
            # Windows does this when the real monitor is off or a KVM switch takes it away.
            raise RuntimeError(
                _(
                    "The virtual monitor is the main display right now. Turn on your monitor, or make another display the main one in Windows display settings."
                )
            )
        if virtual and not active:
            raise SetupRequired(
                _(
                    "In Windows display settings, set the virtual monitor to “Extend these displays”."
                )
            )
        if len(candidates) != 1:
            raise SetupRequired(
                _(
                    "Extend needs a signed virtual display driver and one virtual monitor. See the setup guide, then extend to it in Windows display settings."
                )
            )
        return candidates[0]

    def _find_matching_mode(self, device_name: str) -> DEVMODE:
        index = 0
        chosen: DEVMODE | None = None
        while True:
            candidate = self._mode(device_name, index)
            if candidate is None:
                break
            index += 1
            if (candidate.width, candidate.height) == (self.video.width, self.video.height):
                chosen = candidate
                if candidate.frequency == self.video.fps:
                    break
        if chosen is None:
            raise SetupRequired(
                _(
                    "The virtual display driver doesn't offer the selected resolution. Add the mode to the driver or pick another resolution in Settings."
                )
            )
        return chosen

    def _ensure_no_overlap(
        self, displays: list[tuple[DEVICE, DEVMODE]], primary_name: str, virtual_name: str
    ) -> None:
        assert self.rect is not None
        for other, current in displays:
            if other.name in (primary_name, virtual_name) or not (other.flags & DISPLAY_ATTACHED):
                continue
            other_rect = Rect(current.position.x, current.position.y, current.width, current.height)
            if self.rect.overlaps(other_rect):
                raise SetupRequired(
                    _("Another monitor is in the selected position. Choose another side.")
                )

    def _apply_virtual_display(self, device_name: str, original: DEVMODE, chosen: DEVMODE) -> None:
        assert self.rect is not None
        chosen.position = POINT(self.rect.x, self.rect.y)
        chosen.fields |= DM_DISPLAY_GEOMETRY
        for flags, message in (
            (CDS_TEST, _("Windows doesn't support this virtual display mode.")),
            (0, _("Couldn't apply the virtual display position.")),
        ):
            result = self._change(device_name, chosen, flags)
            if result:
                error = RuntimeError if result == -1 else SetupRequired
                raise error(message)
        self.target, self.original = device_name, original
        self.applied = chosen
        self.target, current = self._current_target()
        if not current or not current.width or not current.height:
            raise RuntimeError(_("Couldn't read the display settings."))
        self.applied = current
        self.geometry = self._geometry(current)
        self.rect = Rect(*self.geometry[:4])

    def _change(self, name, mode, flags):
        if hasattr(C, "set_last_error"):
            C.set_last_error(0)
        result = self.user.ChangeDisplaySettingsExW(name, C.byref(mode), None, flags, None)
        if result:
            error = C.get_last_error() if hasattr(C, "get_last_error") else None
            print(
                f"ChangeDisplaySettingsExW({name}, flags={flags}) returned {result}, "
                f"GetLastError={error}",
                file=sys.stderr,
            )
        return result

    def _start_capture(self) -> Video:
        assert self.rect is not None
        self._capture = FfmpegCapture(
            self.ffmpeg, self.video, self.rect, self.stop, wifi=self.options.transport.is_wifi
        )
        return self.video

    def frames(self) -> Iterator[list[bytes]]:
        assert self._capture is not None
        deadline = time.monotonic() + 1
        for unit in self._capture.frames():
            now = time.monotonic()
            if now >= deadline:
                deadline = now + 1
                name, current = self._current_target()
                if not current or self._geometry(current) != self.geometry:
                    raise RuntimeError(_("The connection closed. Reconnecting."))
            yield unit

    def interrupt(self) -> None:
        if self._capture:
            self._capture.interrupt()

    def _send_pointer(self, position: Touch | None, pressed: bool | None) -> None:
        if position is not None:
            self._release_secondary()
        if pressed:
            self.primary_up = (
                MOUSE_RIGHT_UP if self.user.GetSystemMetrics(SM_SWAPBUTTON) else MOUSE_LEFT_UP
            )
        up = getattr(self, "primary_up", MOUSE_LEFT_UP)
        if position is None:
            self._send_mouse(MOUSE(0, 0, 0, up, 0, 0))
            return
        flags = MOUSE_MOVE
        if pressed is not None:
            down = MOUSE_RIGHT_DOWN if up == MOUSE_RIGHT_UP else MOUSE_LEFT_DOWN
            flags |= down if pressed else up
        self._mouse(position.x, position.y, flags)

    def gesture(self, gesture: Gesture) -> None:
        self._release_secondary()
        assert self.rect is not None
        if gesture.kind == GestureKind.SECONDARY_CLICK:
            swapped = self.user.GetSystemMetrics(SM_SWAPBUTTON)
            down, up = (
                (MOUSE_LEFT_DOWN, MOUSE_LEFT_UP) if swapped else (MOUSE_RIGHT_DOWN, MOUSE_RIGHT_UP)
            )
            self._mouse(gesture.x, gesture.y, MOUSE_MOVE | down, release=up)
            return
        steps_x, steps_y = self.wheel.from_gesture(gesture, self.rect)
        # Finger down shows the content above (wheel forward); finger left shows the right side.
        if steps_y:
            self._mouse(
                gesture.x, gesture.y, MOUSE_MOVE | MOUSE_WHEEL, steps_y * WHEEL_UNITS_PER_STEP
            )
        if steps_x:
            self._mouse(
                gesture.x, gesture.y, MOUSE_MOVE | MOUSE_HWHEEL, -steps_x * WHEEL_UNITS_PER_STEP
            )

    def _mouse(self, nx: int, ny: int, flags: int, data: int = 0, release=0) -> None:
        assert self.rect is not None
        x, y = self.rect.point(nx, ny)
        origin_x = self.user.GetSystemMetrics(SM_XVIRTUALSCREEN)
        origin_y = self.user.GetSystemMetrics(SM_YVIRTUALSCREEN)
        width = self.user.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        height = self.user.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if width < 2 or height < 2:
            raise RuntimeError(_("Couldn't find the main display to share."))
        self._send_mouse(
            MOUSE(
                round((x - origin_x) * 65535 / (width - 1)),
                round((y - origin_y) * 65535 / (height - 1)),
                data & 0xFFFFFFFF,
                flags | MOUSE_ABSOLUTE | MOUSE_VIRTUAL_DESKTOP,
                0,
                0,
            ),
            release,
        )

    def _release_secondary(self):
        if self.secondary_up:
            self._send_mouse(MOUSE(flags=self.secondary_up))
            self.secondary_up = 0

    def cancel_input(self):
        if self.secondary_up:
            self._retry_release(self._release_secondary)
        super().cancel_input()

    def _send_mouse(self, mouse: MOUSE, release=0) -> None:
        events = [INPUT(INPUT_MOUSE, mouse)]
        if release:
            events.append(INPUT(INPUT_MOUSE, MOUSE(flags=release)))
        batch = (INPUT * len(events))(*events)
        sent = self.user.SendInput(len(events), batch, C.sizeof(INPUT))
        if sent == 1 and release:
            self.secondary_up = release
            for delay in (0.01, 0.02):
                time.sleep(delay)
                if self.user.SendInput(1, C.byref(events[1]), C.sizeof(INPUT)):
                    self.secondary_up = 0
                    return
        if sent != len(events):
            raise PermissionError(
                _(
                    "Windows blocked the input. Apps running as administrator and secure screens can't be controlled."
                )
            )

    def close(self) -> None:
        self.interrupt()
        self.cancel_input()
        if self.applied and self.original:
            name, current = self._current_target()
            if (
                current
                and self._geometry(current) == self._geometry(self.applied)
                and current.frequency == self.applied.frequency
            ):
                self._change(name, self.original, 0)
            self.applied = None
