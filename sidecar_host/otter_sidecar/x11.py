import ctypes as C
import ctypes.util
import os
import re

from .adb import SetupRequired, executable, run
from .capture import Capture
from .i18n import _
from .model import Rect
from .protocol import SECONDARY_CLICK
from .scroll import WheelSteps

GEOMETRY = re.compile(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)")


def outputs(text):
    result = []
    for line in text.splitlines():
        if not line or line[0].isspace():
            continue
        words = line.split()
        if len(words) < 2 or words[1] not in ("connected", "disconnected"):
            continue
        match = GEOMETRY.search(line)
        rect = Rect(int(match[3]), int(match[4]), int(match[1]), int(match[2])) if match else None
        result.append((words[0], "primary" in words, rect))
    return result


class X11(Capture):
    def __init__(self, *args):
        super().__init__(*args)
        # One wheel click per 40 px of finger movement.
        self.wheel = WheelSteps(40)
        if not os.environ.get("DISPLAY") or not self.Gst.ElementFactory.find("ximagesrc"):
            raise SetupRequired(
                _("An X11 display and GStreamer ximagesrc are required. On Wayland, use GNOME.")
            )
        self.xrandr = executable("xrandr")
        self.target = self.original = self.applied = None
        self.layout_before = self.layout_applied = None
        self.display = None
        self.xlib = self.xtst = None

    def prepare(self):
        screens = outputs(run([self.xrandr, "--query"]).stdout)
        self.layout_before = screens
        primary = next(
            (row for row in screens if row[1] and row[2]),
            next((row for row in screens if row[2]), None),
        )
        if not primary:
            raise SetupRequired(_("Couldn't find an X11 display to share."))
        self.rect = primary[2]
        if self.options.mode == "extend":
            targets = [
                row
                for row in screens
                if row[0].upper().startswith(("VIRTUAL", "DUMMY")) and row[0] != primary[0]
            ]
            if self.options.virtual_display:
                targets = [row for row in targets if row[0] == self.options.virtual_display]
            if len(targets) != 1:
                raise SetupRequired(
                    _(
                        "Extend on X11 needs one preconfigured VIRTUAL/DUMMY output. See the Ubuntu setup guide. GNOME Wayland creates the virtual monitor itself."
                    )
                )
            self.target, _mode, self.original = targets[0]
            relation = {
                "left": "--left-of",
                "right": "--right-of",
                "above": "--above",
                "below": "--below",
            }[self.options.position]
            run(
                [
                    self.xrandr,
                    "--output",
                    self.target,
                    "--mode",
                    f"{self.video.width}x{self.video.height}",
                    relation,
                    primary[0],
                ]
            )
            self.layout_applied = outputs(run([self.xrandr, "--query"]).stdout)
            self.rect = next(
                (r for name, _mode, r in self.layout_applied if name == self.target), None
            )
            if not self.rect:
                raise RuntimeError(_("The X11 virtual output isn't active."))
            self.applied = self.rect
            if (self.rect.width, self.rect.height) != (self.video.width, self.video.height):
                raise SetupRequired(
                    _(
                        "Check the virtual output's rotation and mode in the system display settings."
                    )
                )
        else:
            self.video = self.video.fit(self.rect.width, self.rect.height)
        if self.options.input_enabled:
            xlib, xtst = C.util.find_library("X11"), C.util.find_library("Xtst")
            if not xlib or not xtst:
                raise SetupRequired(
                    _(
                        "Touch input needs libX11 and libXtst. You can turn input off and share video only."
                    )
                )
            self.xlib, self.xtst = C.CDLL(xlib), C.CDLL(xtst)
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
        return self.video

    def frames(self):
        r = self.rect
        source = f"ximagesrc use-damage=false show-pointer=true startx={r.x} starty={r.y} endx={r.x + r.width - 1} endy={r.y + r.height - 1}"
        yield from self._capture(source)

    def touch(self, touch):
        x, y = self.rect.point(touch.x, touch.y)
        self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
        if touch.action == 0 and not self.down:
            self.xtst.XTestFakeButtonEvent(self.display, 1, 1, 0)
            self.down = True
        elif touch.action == 2 and self.down:
            self.xtst.XTestFakeButtonEvent(self.display, 1, 0, 0)
            self.down = False
        self.xlib.XFlush(self.display)

    def gesture(self, gesture):
        x, y = self.rect.point(gesture.x, gesture.y)
        self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
        if gesture.kind == SECONDARY_CLICK:
            self._click(3)
        else:
            steps_x, steps_y = self.wheel.add(
                gesture.phase,
                gesture.dx * self.rect.width / 65535,
                gesture.dy * self.rect.height / 65535,
            )
            # Buttons 4/5 scroll up/down, 6/7 left/right; the content follows the finger.
            for _step in range(abs(steps_y)):
                self._click(4 if steps_y > 0 else 5)
            for _step in range(abs(steps_x)):
                self._click(6 if steps_x > 0 else 7)
        self.xlib.XFlush(self.display)

    def _click(self, button):
        self.xtst.XTestFakeButtonEvent(self.display, button, 1, 0)
        self.xtst.XTestFakeButtonEvent(self.display, button, 0, 0)

    def cancel_input(self):
        if self.down and self.display:
            self.xtst.XTestFakeButtonEvent(self.display, 1, 0, 0)
            self.xlib.XFlush(self.display)
            self.down = False

    def close(self):
        super().close()
        if self.display:
            self.xlib.XCloseDisplay(self.display)
            self.display = None
        if self.target:
            try:
                current = outputs(run([self.xrandr, "--query"]).stdout)
                if self.applied and current == self.layout_applied:
                    args = [self.xrandr]
                    for name, primary, rect in self.layout_before:
                        if rect:
                            args += [
                                "--output",
                                name,
                                "--mode",
                                f"{rect.width}x{rect.height}",
                                "--pos",
                                f"{rect.x}x{rect.y}",
                            ]
                            if primary:
                                args += ["--primary"]
                        elif name == self.target:
                            args += ["--output", name, "--off"]
                    run(args)
            except Exception:
                pass
