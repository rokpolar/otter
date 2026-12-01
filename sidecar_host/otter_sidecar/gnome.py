"""GNOME screen-sharing session, virtual monitor arrangement and pointer input."""

import threading
import time

from .adb import SetupRequired
from .capture import Capture
from .dbus import Bus
from .i18n import _
from .model import Rect, adjacent
from .protocol import ENDED, MOMENTUM, MOMENTUM_END, SECONDARY_CLICK


def oriented(width, height, transform):
    """A mode's size as the monitor shows it: transforms 1, 3, 5 and 7 turn it 90 or 270 degrees."""
    return (height, width) if transform % 2 else (width, height)


class Gnome(Capture):
    SCREEN = "org.gnome.Mutter.ScreenCast"
    REMOTE = "org.gnome.Mutter.RemoteDesktop"
    DISPLAY = "org.gnome.Mutter.DisplayConfig"
    SCREEN_PATH = "/org/gnome/Mutter/ScreenCast"
    REMOTE_PATH = "/org/gnome/Mutter/RemoteDesktop"
    DISPLAY_PATH = "/org/gnome/Mutter/DisplayConfig"

    def __init__(self, *args):
        super().__init__(*args)
        if not self.Gst.ElementFactory.find("pipewiresrc"):
            raise SetupRequired(_("gstreamer1.0-pipewire is required."))
        self.bus = None
        self.screen_session = self.remote_session = self.stream = None
        self.restore = self.applied = None
        self.stream_size = (self.video.width, self.video.height)
        self.closed = threading.Event()
        self.node = None

    def _call(self, service, path, interface, method, signature=None, args=()):
        return self.bus.call(service, path, interface, method, signature, args)

    def prepare(self):
        self.bus = Bus()
        V = self.bus.GLib.Variant
        try:
            self.initial_state = self._state()
            self.initial_connectors = {m[0][0] for m in self.initial_state[1]}
            primary = next((m for m in self.initial_state[2] if m[4]), self.initial_state[2][0])
            connector = primary[5][0][0]
            monitor = next(m for m in self.initial_state[1] if m[0][0] == connector)
            current_mode = next(m for m in monitor[1] if m[6].get("is-current"))
            if self.options.mode == "mirror":
                self.video = self.video.fit(*oriented(current_mode[1], current_mode[2], primary[3]))
            props = {}
            if self.options.input_enabled:
                self.remote_session = self._call(
                    self.REMOTE, self.REMOTE_PATH, self.REMOTE, "CreateSession"
                )[0]
                session_id = self.bus.property(
                    self.REMOTE, self.remote_session, self.REMOTE + ".Session", "SessionId"
                )
                props["remote-desktop-session-id"] = V("s", session_id)
                self.bus.subscribe(
                    self.REMOTE,
                    self.remote_session,
                    self.REMOTE + ".Session",
                    "Closed",
                    lambda _signal: self.closed.set(),
                )
            self.screen_session = self._call(
                self.SCREEN, self.SCREEN_PATH, self.SCREEN, "CreateSession", "(a{sv})", (props,)
            )[0]
            iface = self.SCREEN + ".Session"
            props = {"cursor-mode": V("u", 1)}
            if self.options.mode == "extend":
                # Keep the system's sharing indicator; no is-platform exemption.
                self.stream = self._call(
                    self.SCREEN, self.screen_session, iface, "RecordVirtual", "(a{sv})", (props,)
                )[0]
            else:
                self.stream = self._call(
                    self.SCREEN,
                    self.screen_session,
                    iface,
                    "RecordMonitor",
                    "(sa{sv})",
                    (connector, props),
                )[0]
            ready = threading.Event()

            def added(values):
                self.node = values[0]
                ready.set()

            self.bus.subscribe(
                self.SCREEN, self.stream, self.SCREEN + ".Stream", "PipeWireStreamAdded", added
            )
            self.bus.subscribe(
                self.SCREEN, self.screen_session, iface, "Closed", lambda _signal: self.closed.set()
            )
            if self.remote_session:
                self._call(self.REMOTE, self.remote_session, self.REMOTE + ".Session", "Start")
            else:
                self._call(self.SCREEN, self.screen_session, iface, "Start")
            deadline = time.monotonic() + 8
            while not ready.wait(0.1):
                if self.stop.is_set():
                    raise InterruptedError()
                if self.closed.is_set():
                    raise SetupRequired(
                        _("The system ended screen sharing. Press Resume to ask again.")
                    )
                if time.monotonic() > deadline:
                    raise TimeoutError(_("GNOME couldn't prepare the shared stream."))
            return self.video
        except (InterruptedError, TimeoutError):
            raise
        except Exception as error:
            raise SetupRequired(
                _(
                    "Couldn't start GNOME Wayland screen sharing. "
                    "Check for GNOME 42 or later and PipeWire. {detail}"
                ).format(detail=error)
            ) from error

    def _state(self):
        return self._call(self.DISPLAY, self.DISPLAY_PATH, self.DISPLAY, "GetCurrentState")

    def _layout(self, state):
        modes = {
            monitor[0][0]: next((m[0] for m in monitor[1] if m[6].get("is-current")), None)
            for monitor in state[1]
        }
        return [
            (x, y, scale, transform, primary, [(spec[0], modes[spec[0]], {}) for spec in specs])
            for x, y, scale, transform, primary, specs, _props in state[2]
        ]

    def _apply(self, state, layout):
        V = self.bus.GLib.Variant
        properties = {}
        if state[3].get("supports-changing-layout-mode", False) and "layout-mode" in state[3]:
            properties["layout-mode"] = V("u", state[3]["layout-mode"])
        self._call(
            self.DISPLAY,
            self.DISPLAY_PATH,
            self.DISPLAY,
            "ApplyMonitorsConfig",
            "(uua(iiduba(ssa{sv}))a{sv})",
            (state[0], 1, layout, properties),
        )  # Temporary; never write monitors.xml.

    def _on_first_sample(self):
        if self.options.mode == "extend":
            state = self._state()
            new = {m[0][0] for m in state[1]} - self.initial_connectors
            if len(new) != 1:
                raise RuntimeError(_("Couldn't identify the virtual monitor that was created."))
            self.connector = next(iter(new))
            layout = self._layout(state)
            target = next(
                i
                for i, row in enumerate(layout)
                if any(spec[0] == self.connector for spec in row[5])
            )
            original = list(layout)
            others = [row for i, row in enumerate(layout) if i != target]
            # Complex multi-monitor topologies are left for system settings.
            if len(others) != 1 or len(others[0][5]) != 1:
                raise SetupRequired(
                    _(
                        "Arrange multiple monitors in the system display settings, then share with Mirror."
                    )
                )
            primary = others[0]
            monitor = next(m for m in state[1] if m[0][0] == primary[5][0][0])
            mode = next(m for m in monitor[1] if m[0] == primary[5][0][1])
            width, height = oriented(mode[1], mode[2], primary[3])
            if state[3].get("layout-mode", 1) == 1:
                width, height = round(width / primary[2]), round(height / primary[2])
            placement = adjacent(
                Rect(primary[0], primary[1], width, height),
                self.video.width,
                self.video.height,
                self.options.position,
            )
            row = layout[target]
            layout[target] = (placement.x, placement.y, 1.0, 0, False, row[5])
            min_x, min_y = min(r[0] for r in layout), min(r[1] for r in layout)
            layout = [(x - min_x, y - min_y, s, t, p, specs) for x, y, s, t, p, specs in layout]
            self._apply(state, layout)
            self.restore, self.applied = original, layout
        params = self.bus.property(self.SCREEN, self.stream, self.SCREEN + ".Stream", "Parameters")
        self.stream_size = params.get("size", (self.video.width, self.video.height))

    def frames(self):
        v = self.video
        source = f"pipewiresrc name=capture_source path={self.node} do-timestamp=true"
        if self.options.mode == "extend":
            source += f" ! video/x-raw,width={v.width},height={v.height},max-framerate={v.fps}/1"
        yield from self._capture(source)

    def touch(self, touch):
        if self.closed.is_set():
            raise ConnectionError(_("GNOME ended screen sharing."))
        width, height = self.stream_size
        self._call(
            self.REMOTE,
            self.remote_session,
            self.REMOTE + ".Session",
            "NotifyPointerMotionAbsolute",
            "(sdd)",
            (self.stream, (width - 1) * touch.x / 65535, (height - 1) * touch.y / 65535),
        )
        if touch.action == 0 and not self.down:
            self._button(True)
        elif touch.action == 2 and self.down:
            self._button(False)

    def gesture(self, gesture):
        if self.closed.is_set():
            raise ConnectionError(_("GNOME ended screen sharing."))
        width, height = self.stream_size
        session = (self.REMOTE, self.remote_session, self.REMOTE + ".Session")
        self._call(
            *session,
            "NotifyPointerMotionAbsolute",
            "(sdd)",
            (self.stream, (width - 1) * gesture.x / 65535, (height - 1) * gesture.y / 65535),
        )
        if gesture.kind == SECONDARY_CLICK:
            for pressed in (True, False):
                self._call(*session, "NotifyPointerButton", "(ib)", (273, pressed))
            return
        # Axis flags: 1 finish, 4 finger source, 8 continuous source (momentum).
        # Positive axis values scroll down, so the content follows the finger with the sign flipped.
        flags = 8 if gesture.phase in (MOMENTUM, MOMENTUM_END) else 4
        if gesture.phase in (ENDED, MOMENTUM_END):
            flags |= 1
        self._call(
            *session,
            "NotifyPointerAxis",
            "(ddu)",
            (-gesture.dx * width / 65535, -gesture.dy * height / 65535, flags),
        )

    def _button(self, pressed):
        self._call(
            self.REMOTE,
            self.remote_session,
            self.REMOTE + ".Session",
            "NotifyPointerButton",
            "(ib)",
            (272, pressed),
        )
        self.down = pressed

    def cancel_input(self):
        if self.down:
            try:
                self._button(False)
            except Exception:
                self.down = False

    def close(self):
        super().close()
        if not self.bus:
            return
        # Restore a temporary arrangement only while it is still ours.
        if self.applied:
            try:
                state = self._state()
                if self._layout(state) == self.applied:
                    self._apply(state, self.restore)
            except Exception:
                pass
        try:
            service, path = (
                (self.REMOTE, self.remote_session)
                if self.remote_session
                else (self.SCREEN, self.screen_session)
            )
            if path:
                self._call(service, path, service + ".Session", "Stop")
        except Exception:
            pass
        self.bus.close()
        self.bus = None
