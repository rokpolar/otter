"""GNOME Wayland screen-sharing session, virtual monitor arrangement, and pointer input."""

import logging
import math
import threading
import time
from collections.abc import Iterator

from ..domain.errors import SetupRequired
from ..domain.model import Options, Rect, Video, adjacent
from ..i18n import _
from ..protocol.packets import Gesture, GestureKind, GesturePhase, Touch
from .dbus import SessionBus
from .gstreamer import GStreamerCapture
from .pointer import PointerBackend

BTN_LEFT = 272
BTN_RIGHT = 273
AXIS_FINISH = 1
AXIS_SOURCE_FINGER = 4
AXIS_SOURCE_CONTINUOUS = 8
LOG = logging.getLogger(__name__)


def oriented(width: int, height: int, transform: int) -> tuple[int, int]:
    """A mode's size as the monitor shows it: transforms 1, 3, 5 and 7 turn it 90 or 270 degrees."""
    return (height, width) if transform % 2 else (width, height)


class GnomeBackend(PointerBackend):
    """GNOME Mutter D-Bus virtual/mirror screen-cast + PipeWire capture + RemoteDesktop pointer."""

    SCREEN = "org.gnome.Mutter.ScreenCast"
    REMOTE = "org.gnome.Mutter.RemoteDesktop"
    DISPLAY = "org.gnome.Mutter.DisplayConfig"
    SCREEN_PATH = "/org/gnome/Mutter/ScreenCast"
    REMOTE_PATH = "/org/gnome/Mutter/RemoteDesktop"
    DISPLAY_PATH = "/org/gnome/Mutter/DisplayConfig"

    def __init__(self, options: Options, video: Video, stop: threading.Event, emit):
        super().__init__(options, video, stop, emit)
        self.closed = threading.Event()
        self.gst = GStreamerCapture(stop, self.closed)
        self.gst.require_element("pipewiresrc", _("gstreamer1.0-pipewire is required."))
        self.bus: SessionBus | None = None
        self.screen_session: str | None = None
        self.remote_session: str | None = None
        self.cursor_session: str | None = None
        self.cursor_pipeline = None
        self.stream: str | None = None
        self.connector: str | None = None
        self.restore = None
        self.applied = None
        self.initial_state = None
        self.initial_connectors: set[str] = set()
        self.stream_size = (self.video.width, self.video.height)
        self.scroll_size = self.stream_size
        self.node: int | None = None

    def _call(self, service: str, path: str, interface: str, method: str, signature=None, args=()):
        assert self.bus is not None
        return self.bus.call(service, path, interface, method, signature, args)

    def prepare(self) -> Video:
        self.bus = SessionBus()
        try:
            self.initial_state = self._state()
            self.initial_connectors = {m[0][0] for m in self.initial_state[1]}
            primary_connector = self._prepare_primary_display()
            session_props = self._open_remote_desktop_if_enabled()
            self._open_screencast_stream(primary_connector, session_props)
            return self.video
        except (InterruptedError, TimeoutError, SetupRequired):
            raise
        except Exception as error:
            raise SetupRequired(
                _(
                    "Couldn't start GNOME Wayland screen sharing. "
                    "Check for GNOME 42 or later and PipeWire. {detail}"
                ).format(detail=error)
            ) from error

    def _prepare_primary_display(self) -> str:
        assert self.initial_state is not None
        if not self.initial_state[2]:
            raise RuntimeError("No active display.")
        if self.options.mode == "extend":
            self._require_single_monitor(self.initial_state[2])
        primary = next((m for m in self.initial_state[2] if m[4]), self.initial_state[2][0])
        connector = primary[5][0][0]
        monitor = next(m for m in self.initial_state[1] if m[0][0] == connector)
        current_mode = next(m for m in monitor[1] if m[6].get("is-current"))
        if self.options.mode == "mirror":
            self.video = self.video.fit(*oriented(current_mode[1], current_mode[2], primary[3]))
        return connector

    @staticmethod
    def _require_single_monitor(logical_monitors) -> None:
        """Complex multi-monitor topologies are left for system settings."""
        if len(logical_monitors) != 1 or len(logical_monitors[0][5]) != 1:
            raise SetupRequired(
                _(
                    "Arrange multiple monitors in the system display settings, then share with Mirror."
                )
            )

    def _open_remote_desktop_if_enabled(self) -> dict:
        assert self.bus is not None
        props = {}
        if self.options.input_enabled:
            self.remote_session = self._call(
                self.REMOTE, self.REMOTE_PATH, self.REMOTE, "CreateSession"
            )[0]
            assert self.remote_session is not None
            session_id = self.bus.property(
                self.REMOTE, self.remote_session, self.REMOTE + ".Session", "SessionId"
            )
            props["remote-desktop-session-id"] = self.bus.GLib.Variant("s", session_id)
            self.bus.subscribe(
                self.REMOTE,
                self.remote_session,
                self.REMOTE + ".Session",
                "Closed",
                lambda _signal: self.closed.set(),
            )
        return props

    def _open_screencast_stream(self, primary_connector: str, session_props: dict) -> None:
        assert self.bus is not None
        variant = self.bus.GLib.Variant
        self.screen_session = self._call(
            self.SCREEN, self.SCREEN_PATH, self.SCREEN, "CreateSession", "(a{sv})", (session_props,)
        )[0]
        assert self.screen_session is not None
        iface = self.SCREEN + ".Session"
        stream_props = {"cursor-mode": variant("u", 1)}
        if self.options.mode == "extend":
            # Keep the system's sharing indicator; no is-platform exemption.
            self.stream = self._call(
                self.SCREEN, self.screen_session, iface, "RecordVirtual", "(a{sv})", (stream_props,)
            )[0]
        else:
            self.stream = self._call(
                self.SCREEN,
                self.screen_session,
                iface,
                "RecordMonitor",
                "(sa{sv})",
                (primary_connector, stream_props),
            )[0]
        assert self.stream is not None

        ready = threading.Event()

        def on_stream_added(values):
            self.node = values[0]
            ready.set()

        self.bus.subscribe(
            self.SCREEN,
            self.stream,
            self.SCREEN + ".Stream",
            "PipeWireStreamAdded",
            on_stream_added,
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
                    _("The system ended screen sharing. Choose Try again to share again.")
                )
            if time.monotonic() > deadline:
                raise TimeoutError(_("GNOME couldn't prepare the shared stream."))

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

    def _apply(self, state, layout) -> None:
        assert self.bus is not None
        variant = self.bus.GLib.Variant
        properties = {}
        if state[3].get("supports-changing-layout-mode", False) and "layout-mode" in state[3]:
            properties["layout-mode"] = variant("u", state[3]["layout-mode"])
        self._call(
            self.DISPLAY,
            self.DISPLAY_PATH,
            self.DISPLAY,
            "ApplyMonitorsConfig",
            "(uua(iiduba(ssa{sv}))a{sv})",
            (state[0], 1, layout, properties),
        )  # Temporary; never write monitors.xml.

    def _on_first_sample(self, size: tuple[int, int]) -> None:
        assert self.bus is not None and self.stream is not None
        if self.options.mode == "extend":
            self._arrange_virtual_monitor()
            self._start_cursor_refresh(size)
        params = self.bus.property(self.SCREEN, self.stream, self.SCREEN + ".Stream", "Parameters")
        self.scroll_size = params.get("size", (self.video.width, self.video.height))
        self.stream_size = size

    def _start_cursor_refresh(self, size: tuple[int, int]) -> None:
        assert self.bus is not None and self.applied is not None
        shell = "org.gnome.Shell"
        try:
            version = self.bus.property(shell, "/org/gnome/Shell", shell, "ShellVersion")
        except self.bus.GLib.Error:
            return
        if version != "50.1" or self.stop.is_set():
            return

        # Mutter 50.1 can stop repainting the virtual display on cursor motion.
        # An embedded RecordArea stream inhibits hardware cursors inside that area.
        iface = self.SCREEN + ".Session"
        virtual = next(row for row in self.applied if row[5][0][0] == self.connector)
        x, y = virtual[:2]
        ready = threading.Event()
        nodes = []

        def on_stream_added(values):
            nodes.append(values[0])
            ready.set()

        try:
            self.cursor_session = self._call(
                self.SCREEN, self.SCREEN_PATH, self.SCREEN, "CreateSession", "(a{sv})", ({},)
            )[0]
            props = {"cursor-mode": self.bus.GLib.Variant("u", 1)}
            stream = self._call(
                self.SCREEN,
                self.cursor_session,
                iface,
                "RecordArea",
                "(iiiia{sv})",
                (x, y, *size, props),
            )[0]
            self.bus.subscribe(
                self.SCREEN, stream, self.SCREEN + ".Stream", "PipeWireStreamAdded", on_stream_added
            )
            self._call(self.SCREEN, self.cursor_session, iface, "Start")
            deadline = time.monotonic() + 5
            while not ready.wait(0.1):
                if self.stop.is_set() or self.closed.is_set():
                    self._stop_cursor_refresh()
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError("GNOME did not provide a cursor refresh stream")

            gst = self.gst.Gst
            self.cursor_pipeline = gst.parse_launch(
                f"pipewiresrc path={nodes[0]} ! video/x-raw,max-framerate=1/1"
                " ! fakesink sync=false enable-last-sample=false"
            )
            self.cursor_pipeline.set_state(gst.State.PLAYING)
            if self.cursor_pipeline.get_state(gst.SECOND)[0] == gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Could not consume the GNOME cursor refresh stream")
        except (self.bus.GLib.Error, TimeoutError, RuntimeError) as error:
            LOG.warning("Could not start GNOME cursor refresh: %s", error)
            self._stop_cursor_refresh()

    def _stop_cursor_refresh(self) -> None:
        if self.cursor_pipeline is not None:
            self.cursor_pipeline.set_state(self.gst.Gst.State.NULL)
            self.cursor_pipeline = None
        if self.cursor_session is not None:
            assert self.bus is not None
            try:
                self._call(self.SCREEN, self.cursor_session, self.SCREEN + ".Session", "Stop")
            except self.bus.GLib.Error:
                pass
            self.cursor_session = None

    def _original_primary(self, state, current):
        """The monitor's row from before the virtual one appeared, which can make Mutter reset it.
        `current` when its mode or scale is no longer on offer."""
        for row in self._layout(self.initial_state):
            connector, mode_id = row[5][0][:2]
            if connector != current[5][0][0]:
                continue
            monitor = next(m for m in state[1] if m[0][0] == connector)
            mode = next((m for m in monitor[1] if m[0] == mode_id), None)
            if mode and any(math.isclose(row[2], scale, abs_tol=1e-3) for scale in mode[5]):
                return row
        return current

    def _arrange_virtual_monitor(self) -> None:
        state = self._state()
        new_connectors = {m[0][0] for m in state[1]} - self.initial_connectors
        if len(new_connectors) != 1:
            raise RuntimeError(_("Couldn't identify the virtual monitor that was created."))
        self.connector = next(iter(new_connectors))
        layout = self._layout(state)
        target = next(
            index
            for index, row in enumerate(layout)
            if any(spec[0] == self.connector for spec in row[5])
        )
        others = [row for index, row in enumerate(layout) if index != target]
        self._require_single_monitor(others)
        primary = self._original_primary(state, others[0])
        layout[1 - target] = primary
        monitor = next(m for m in state[1] if m[0][0] == primary[5][0][0])
        mode = next(m for m in monitor[1] if m[0] == primary[5][0][1])
        width, height = oriented(mode[1], mode[2], primary[3])
        if state[3].get("layout-mode", 1) == 1:
            width, height = round(width / primary[2]), round(height / primary[2])
        screen = Rect(primary[0], primary[1], width, height)
        placement = adjacent(screen, self.video.width, self.video.height, self.options.position)
        row = layout[target]
        # Mutter puts a new monitor on the right, and refuses a layout with a gap or an overlap.
        original = list(layout)
        original[target] = (screen.x + screen.width, screen.y, *row[2:])
        layout[target] = (placement.x, placement.y, 1.0, 0, False, row[5])
        min_x, min_y = min(r[0] for r in layout), min(r[1] for r in layout)
        normalized = [(x - min_x, y - min_y, s, t, p, specs) for x, y, s, t, p, specs in layout]
        self._apply(state, normalized)
        self.restore = original
        self.applied = normalized

    def frames(self) -> Iterator[list[bytes]]:
        v = self.video
        source = f"pipewiresrc name=capture_source path={self.node} do-timestamp=true"
        if self.options.mode == "extend":
            source += f" ! video/x-raw,width={v.width},height={v.height},max-framerate={v.fps}/1"
        yield from self.gst.stream(source, self.video, on_first_sample=self._on_first_sample)

    def _notify(self, method: str, signature: str, args: tuple) -> None:
        assert self.remote_session is not None
        self._call(
            self.REMOTE, self.remote_session, self.REMOTE + ".Session", method, signature, args
        )

    def _move(self, position: Touch | Gesture) -> None:
        if self.closed.is_set():
            raise ConnectionError(_("GNOME ended screen sharing."))
        assert self.stream is not None
        width, height = self.stream_size
        self._notify(
            "NotifyPointerMotionAbsolute",
            "(sdd)",
            (self.stream, (width - 1) * position.x / 65535, (height - 1) * position.y / 65535),
        )

    def _send_pointer(self, position: Touch | None, pressed: bool | None) -> None:
        if position is not None:
            self._move(position)
        if pressed is not None:
            self._notify("NotifyPointerButton", "(ib)", (BTN_LEFT, pressed))

    def gesture(self, gesture: Gesture) -> None:
        self._move(gesture)
        if gesture.kind == GestureKind.SECONDARY_CLICK:
            for pressed in (True, False):
                self._notify("NotifyPointerButton", "(ib)", (BTN_RIGHT, pressed))
            return
        # Positive axis values scroll down, so the content follows the finger with the sign flipped.
        flags = (
            AXIS_SOURCE_CONTINUOUS
            if gesture.phase in (GesturePhase.MOMENTUM, GesturePhase.MOMENTUM_END)
            else AXIS_SOURCE_FINGER
        )
        if gesture.phase in (GesturePhase.ENDED, GesturePhase.MOMENTUM_END):
            flags |= AXIS_FINISH
        width, height = self.scroll_size
        self._notify(
            "NotifyPointerAxis",
            "(ddu)",
            (-gesture.dx * width / 65535, -gesture.dy * height / 65535, flags),
        )

    def interrupt(self) -> None:
        self.gst.interrupt()

    def close(self) -> None:
        self.interrupt()
        self.cancel_input()
        if not self.bus:
            return
        self._stop_cursor_refresh()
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
