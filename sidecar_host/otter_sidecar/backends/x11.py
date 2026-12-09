"""X11 RandR virtual output arrangement, ximagesrc capture, and XTest pointer injection."""

import ctypes as C
import ctypes.util
import os
import re
import sys
import threading
from collections.abc import Iterator
from subprocess import CalledProcessError
from typing import NamedTuple

from ..domain.errors import SetupRequired
from ..domain.model import Options, Rect, Video
from ..domain.ports import DisplayBackend
from ..i18n import _
from ..process import executable, run_command
from ..protocol.packets import Gesture, GestureKind, Touch, TouchAction
from .gstreamer import GStreamerCapture
from .scroll import WheelSteps

GEOMETRY = re.compile(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)")
REFLECTIONS = {"X axis": "x", "Y axis": "y", "X and Y axis": "xy"}
POSITION_FLAGS = {
    "left": "--left-of",
    "right": "--right-of",
    "above": "--above",
    "below": "--below",
}

X11_BUTTON_LEFT = 1
X11_BUTTON_RIGHT = 3
X11_SCROLL_UP = 4
X11_SCROLL_DOWN = 5
X11_SCROLL_LEFT = 6
X11_SCROLL_RIGHT = 7


class XrandrOutput(NamedTuple):
    """One `xrandr --query` output. `rect` is the rotated area on the screen; `mode` is the
    unrotated mode name xrandr needs to restore it."""

    name: str
    primary: bool
    rect: Rect | None
    mode: str | None = None
    rate: str | None = None
    rotation: str = "normal"
    reflect: str = "normal"

    def restore_args(self) -> list[str]:
        if not self.rect:
            return ["--output", self.name, "--off"]
        mode = self.mode
        if not mode:
            swap = self.rotation in ("left", "right")
            w, h = (
                (self.rect.height, self.rect.width) if swap else (self.rect.width, self.rect.height)
            )
            mode = f"{w}x{h}"
        args = ["--output", self.name, "--mode", mode]
        if self.rate:
            args += ["--rate", self.rate]
        args += ["--rotate", self.rotation, "--reflect", self.reflect]
        args += ["--pos", f"{self.rect.x}x{self.rect.y}"]
        return args + (["--primary"] if self.primary else [])


def parse_xrandr_outputs(text: str) -> list[XrandrOutput]:
    result: list[XrandrOutput] = []
    for line in text.splitlines():
        if not line:
            continue
        if line[0].isspace():
            # A mode line; `*` marks the output's current mode and rate.
            words = line.split()
            current = next((w for w in words[1:] if "*" in w), None)
            if result and current and result[-1].mode is None:
                result[-1] = result[-1]._replace(mode=words[0], rate=current.strip("*+"))
            continue
        words = line.split()
        if len(words) < 2 or words[1] not in ("connected", "disconnected"):
            continue
        match = GEOMETRY.search(line)
        rect = rotation = reflect = None
        if match:
            rect = Rect(int(match[3]), int(match[4]), int(match[1]), int(match[2]))
            after = line[match.end() :].split("(")[0].split()
            if after and after[0] in ("normal", "left", "right", "inverted"):
                rotation = after.pop(0)
            reflect = REFLECTIONS.get(" ".join(after))
        result.append(
            XrandrOutput(
                words[0],
                "primary" in words,
                rect,
                rotation=rotation or "normal",
                reflect=reflect or "normal",
            )
        )
    return result


# Alias kept for concise test imports.
outputs = parse_xrandr_outputs


class X11Backend(DisplayBackend):
    """X11 screen sharing via xrandr + GStreamer ximagesrc + XTest pointer injection."""

    def __init__(self, options: Options, video: Video, stop: threading.Event, emit):
        self.options = options
        self.video = video
        self.stop = stop
        self.emit = emit
        self.gst = GStreamerCapture(stop)
        # One wheel click per 40 px of finger movement.
        self.wheel = WheelSteps(40)
        if not os.environ.get("DISPLAY") or not self.gst.Gst.ElementFactory.find("ximagesrc"):
            raise SetupRequired(
                _("An X11 display and GStreamer ximagesrc are required. On Wayland, use GNOME.")
            )
        self.xrandr = executable("xrandr")
        self.rect: Rect | None = None
        self.target: str | None = None
        self.original: Rect | None = None
        self.applied: Rect | None = None
        self.layout_before: list[XrandrOutput] | None = None
        self.layout_applied: list[XrandrOutput] | None = None
        self.display = None
        self.xlib = None
        self.xtst = None
        self.down = False

    def prepare(self) -> Video:
        screens = parse_xrandr_outputs(run_command([self.xrandr, "--query"]).stdout)
        self.layout_before = screens
        primary = next(
            (row for row in screens if row.primary and row.rect),
            next((row for row in screens if row.rect), None),
        )
        if not primary or not primary.rect:
            raise SetupRequired(_("Couldn't find an X11 display to share."))
        self.rect = primary.rect
        if self.options.mode == "extend":
            self._configure_extended_output(screens, primary)
        else:
            self.video = self.video.fit(self.rect.width, self.rect.height)
        if self.options.input_enabled:
            self._open_xtest_input()
        return self.video

    def _configure_extended_output(
        self, screens: list[XrandrOutput], primary: XrandrOutput
    ) -> None:
        targets = [
            row
            for row in screens
            if row.name.upper().startswith(("VIRTUAL", "DUMMY")) and row.name != primary.name
        ]
        if self.options.virtual_display:
            targets = [row for row in targets if row.name == self.options.virtual_display]
        if len(targets) != 1:
            raise SetupRequired(
                _(
                    "Extend on X11 needs one preconfigured VIRTUAL/DUMMY output. See the Ubuntu setup guide. GNOME Wayland creates the virtual monitor itself."
                )
            )
        self.target, self.original = targets[0].name, targets[0].rect
        relation = POSITION_FLAGS[self.options.position]
        mode = f"{self.video.width}x{self.video.height}"
        try:
            run_command(
                [self.xrandr, "--output", self.target, "--mode", mode, relation, primary.name]
            )
        except CalledProcessError as error:
            raise SetupRequired(
                _(
                    "The X11 output {output} has no {mode} mode. Add the mode as described in the Ubuntu setup guide, or choose another resolution."
                ).format(output=self.target, mode=mode)
            ) from error
        self.layout_applied = parse_xrandr_outputs(run_command([self.xrandr, "--query"]).stdout)
        self.rect = next((row.rect for row in self.layout_applied if row.name == self.target), None)
        if not self.rect:
            raise RuntimeError(_("The X11 virtual output isn't active."))
        self.applied = self.rect
        if (self.rect.width, self.rect.height) != (self.video.width, self.video.height):
            raise SetupRequired(
                _("Check the virtual output's rotation and mode in the system display settings.")
            )

    def _open_xtest_input(self) -> None:
        xlib_name, xtst_name = C.util.find_library("X11"), C.util.find_library("Xtst")
        if not xlib_name or not xtst_name:
            raise SetupRequired(
                _(
                    "Touch input needs libX11 and libXtst. You can turn input off and share video only."
                )
            )
        self.xlib, self.xtst = C.CDLL(xlib_name), C.CDLL(xtst_name)
        self.xlib.XInitThreads()
        self.xlib.XOpenDisplay.argtypes, self.xlib.XOpenDisplay.restype = (
            [C.c_char_p],
            C.c_void_p,
        )
        self.xlib.XFlush.argtypes = [C.c_void_p]
        self.xlib.XCloseDisplay.argtypes = [C.c_void_p]
        self.xtst.XTestFakeMotionEvent.argtypes = [
            C.c_void_p,
            C.c_int,
            C.c_int,
            C.c_int,
            C.c_ulong,
        ]
        self.xtst.XTestFakeButtonEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
        self.display = self.xlib.XOpenDisplay(None)
        if not self.display:
            raise SetupRequired(_("Couldn't open an X11 input session."))

    def frames(self) -> Iterator[list[bytes]]:
        assert self.rect is not None
        r = self.rect
        source = (
            f"ximagesrc use-damage=false show-pointer=true "
            f"startx={r.x} starty={r.y} endx={r.x + r.width - 1} endy={r.y + r.height - 1}"
        )
        yield from self.gst.stream(source, self.video)

    def touch(self, touch: Touch) -> None:
        assert self.rect is not None
        x, y = self.rect.point(touch.x, touch.y)
        self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
        if touch.action == TouchAction.DOWN and not self.down:
            self.xtst.XTestFakeButtonEvent(self.display, X11_BUTTON_LEFT, 1, 0)
            self.down = True
        elif touch.action == TouchAction.UP and self.down:
            self.xtst.XTestFakeButtonEvent(self.display, X11_BUTTON_LEFT, 0, 0)
            self.down = False
        self.xlib.XFlush(self.display)

    def gesture(self, gesture: Gesture) -> None:
        assert self.rect is not None
        x, y = self.rect.point(gesture.x, gesture.y)
        self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
        if gesture.kind == GestureKind.SECONDARY_CLICK:
            self._click(X11_BUTTON_RIGHT)
        else:
            steps_x, steps_y = self.wheel.add(
                gesture.phase,
                gesture.dx * self.rect.width / 65535,
                gesture.dy * self.rect.height / 65535,
            )
            for _step in range(abs(steps_y)):
                self._click(X11_SCROLL_UP if steps_y > 0 else X11_SCROLL_DOWN)
            for _step in range(abs(steps_x)):
                self._click(X11_SCROLL_LEFT if steps_x > 0 else X11_SCROLL_RIGHT)
        self.xlib.XFlush(self.display)

    def _click(self, button: int) -> None:
        self.xtst.XTestFakeButtonEvent(self.display, button, 1, 0)
        self.xtst.XTestFakeButtonEvent(self.display, button, 0, 0)

    def cancel_input(self) -> None:
        if self.down and self.display:
            self.xtst.XTestFakeButtonEvent(self.display, X11_BUTTON_LEFT, 0, 0)
            self.xlib.XFlush(self.display)
            self.down = False

    def interrupt(self) -> None:
        self.gst.interrupt()

    def close(self) -> None:
        self.interrupt()
        self.cancel_input()
        if self.display:
            self.xlib.XCloseDisplay(self.display)
            self.display = None
        if self.target and self.layout_before is not None:
            try:
                current = parse_xrandr_outputs(run_command([self.xrandr, "--query"]).stdout)
                # Only undo the layout Otter applied; a user change since then wins.
                if self.applied and current == self.layout_applied:
                    args = [self.xrandr]
                    for row in self.layout_before:
                        if row.rect or row.name == self.target:
                            args += row.restore_args()
                    run_command(args)
            except Exception as error:
                print(f"otter: could not restore the X11 layout: {error}", file=sys.stderr)
