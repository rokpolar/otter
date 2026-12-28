"""Pen pressure and tilt through the Windows synthetic pointer API (Windows 10 1809+)."""

import ctypes as C
import time

from ..i18n import _
from ..protocol.packets import Touch, TouchAction, TouchTool
from .win32 import (
    ERROR_ACCESS_DENIED,
    ERROR_NOT_READY,
    PEN_FLAG_ERASER,
    PEN_FLAG_INVERTED,
    PEN_FLAG_NONE,
    PEN_MASK_NONE,
    PEN_MASK_PRESSURE,
    PEN_MASK_TILT_X,
    PEN_MASK_TILT_Y,
    POINT,
    POINTER_FEEDBACK_DEFAULT,
    POINTER_FLAG_CANCELED,
    POINTER_FLAG_DOWN,
    POINTER_FLAG_FIRSTBUTTON,
    POINTER_FLAG_INCONTACT,
    POINTER_FLAG_INRANGE,
    POINTER_FLAG_UP,
    POINTER_FLAG_UPDATE,
    POINTER_TYPE_INFO,
    PT_PEN,
)

CONTACT = POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT | POINTER_FLAG_FIRSTBUTTON
TILT = PEN_MASK_TILT_X | PEN_MASK_TILT_Y
NOT_READY_RETRIES = 3


def scale_pressure(raw: int) -> int:
    return round(min(max(raw, 0), 65535) * 1024 / 65535)


def scale_tilt(raw: int) -> int:
    return round(min(max(raw, -127), 127) * 90 / 127)


def _last_error() -> int:
    return C.get_last_error()


class WindowsPen:
    """One synthetic pen. State changes only after Windows accepts the matching event."""

    def __init__(self, user, handle, get_last_error=_last_error):
        self.user = user
        self.handle = handle
        self.get_last_error = get_last_error
        self.in_contact = False
        self.in_range = False
        # Windows refused to release the pen, or the device was lost while replacing it.
        self.needs_reset = False
        self.last_x = 0
        self.last_y = 0
        self.last_pen_flags = PEN_FLAG_NONE

    @classmethod
    def create(cls, user) -> "WindowsPen | None":
        """Return None where Windows can't provide a pen, so the caller can use the mouse."""
        handle = cls._create_device(user)
        return cls(user, handle) if handle else None

    @staticmethod
    def _create_device(user):
        create = getattr(user, "CreateSyntheticPointerDevice", None)
        if create is None:
            return None
        try:
            return create(PT_PEN, 1, POINTER_FEEDBACK_DEFAULT) or None
        except Exception:
            return None

    def inject(self, touch: Touch, x: int, y: int) -> None:
        pen_flags = (
            PEN_FLAG_INVERTED | PEN_FLAG_ERASER if touch.tool == TouchTool.ERASER else PEN_FLAG_NONE
        )
        if self.needs_reset:
            self._reset()
        if touch.action == TouchAction.UP:
            if self.in_contact:
                self._lift(touch)
            return
        if touch.action == TouchAction.HOVER and self.in_contact:
            self._lift(touch)

        contact = self.in_contact or touch.action == TouchAction.DOWN
        # A new stroke or another tool must never continue the previous stroke.
        if self.in_contact and pen_flags != self.last_pen_flags:
            try:
                self._lift(touch)
            except OSError:
                self._recreate()
        elif self.in_contact and touch.action == TouchAction.DOWN:
            self._reset()
        if not contact:
            flags = POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE
        elif self.in_contact:
            flags = POINTER_FLAG_UPDATE | CONTACT
        else:
            flags = POINTER_FLAG_DOWN | CONTACT
        self._send(flags, x, y, pen_flags, touch, contact)
        self.in_contact = contact
        self.in_range = True
        self.last_x, self.last_y, self.last_pen_flags = x, y, pen_flags

    def cancel(self) -> None:
        if self.in_contact:
            self._lift(None, POINTER_FLAG_CANCELED)
        if self.in_range:
            self.needs_reset = True
            self._send(POINTER_FLAG_UPDATE, self.last_x, self.last_y, self.last_pen_flags)
            self.in_range = self.needs_reset = False

    def _reset(self) -> None:
        if self.handle is not None:
            try:
                self.cancel()
                return
            except OSError:
                pass
        self._recreate()

    def _recreate(self) -> None:
        """Replace the device, which also removes a pen that could not be released."""
        self.needs_reset = True  # Until there is a new device, every event tries again.
        self._destroy()
        self.handle = self._create_device(self.user)
        if self.handle is None:
            raise OSError(
                f"CreateSyntheticPointerDevice failed, GetLastError={self.get_last_error()}"
            )
        self.needs_reset = False

    def _destroy(self) -> None:
        handle, self.handle = self.handle, None
        self.in_contact = self.in_range = False
        if handle is not None:
            self.user.DestroySyntheticPointerDevice(handle)

    def close(self) -> None:
        try:
            self.cancel()
        finally:
            self.needs_reset = False  # A late event must not create a new device.
            self._destroy()

    def _lift(self, touch: Touch | None, extra: int = 0) -> None:
        self.needs_reset = True
        # Windows can reject an UP that is not where the previous event was.
        self._send(
            POINTER_FLAG_UP | POINTER_FLAG_INRANGE | extra,
            self.last_x,
            self.last_y,
            self.last_pen_flags,
            touch,
        )
        self.in_contact = self.needs_reset = False

    def _send(
        self,
        flags: int,
        x: int,
        y: int,
        pen_flags: int,
        touch: Touch | None = None,
        contact: bool = False,
    ) -> None:
        info = POINTER_TYPE_INFO(type=PT_PEN)
        pen = info.penInfo
        pen.pointerInfo.pointerType = PT_PEN
        pen.pointerInfo.pointerFlags = flags
        pen.pointerInfo.ptPixelLocation = POINT(x, y)
        pen.penFlags = pen_flags
        pen.penMask = PEN_MASK_NONE
        if touch is not None:
            pen.penMask = TILT
            pen.tiltX = scale_tilt(touch.tilt_x)
            pen.tiltY = scale_tilt(touch.tilt_y)
            if contact:
                pen.penMask |= PEN_MASK_PRESSURE
                pen.pressure = scale_pressure(touch.pressure)

        for attempt in range(NOT_READY_RETRIES + 1):
            if self.user.InjectSyntheticPointerInput(self.handle, C.byref(info), 1):
                return
            error = self.get_last_error()
            # Two events within 0.1 ms: Windows asks for the same event again.
            if error != ERROR_NOT_READY or attempt == NOT_READY_RETRIES:
                break
            time.sleep(0.001)
        # Like SendInput, a blocked injection may leave no error code.
        if error in (0, ERROR_ACCESS_DENIED):
            raise PermissionError(
                _(
                    "Windows blocked the input. Apps running as administrator and secure screens can't be controlled."
                )
            )
        # An OSError skips this event; any other exception makes the session stop touch input.
        raise OSError(f"InjectSyntheticPointerInput failed, GetLastError={error}")
