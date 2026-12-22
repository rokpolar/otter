"""Ubuntu's virtual microphone: the tablet's sound through GStreamer into a PipeWire source.

It lives in the user's own session and needs neither an administrator nor a kernel module. The
source exists only while the tablet's microphone is on, and goes away with this process.
"""

import os
import socket

from ..domain.ports import MicSink, MicSinkError
from ..i18n import _
from ..protocol.mic import MicFailure, MicStart
from .gstreamer import load_gstreamer
from .playout import Chunk, Playout

DEVICE_LABEL = "Otter Microphone"
NODE_NAME = "otter-microphone"
ELEMENTS = ("appsrc", "audioconvert", "audioresample", "audiobuffersplit", "pipewiresink")
RATE = 48000
QUANTUM = 480  # 10 ms
OUTPUT = (
    "pipewiresink name=out mode=provide sync=true async=false processing-deadline=0"
    " client-name=Otter"
)
# In this mode every buffer drives PipeWire for one round. The round must take exactly one buffer:
# where apps can make it shorter, PipeWire 1.0 (Ubuntu 24.04) uses up only part of each, runs out
# of buffers within a second and never moves again.
NODE = {
    "media.class": "Audio/Source",
    "node.name": NODE_NAME,
    "node.description": DEVICE_LABEL,
    "media.name": DEVICE_LABEL,
    "node.force-quantum": str(QUANTUM),
    "node.force-rate": str(RATE),
}


def connect_daemon(environ=os.environ) -> socket.socket | None:
    """A connection to this user's PipeWire that says nothing, or None when it isn't running."""
    folder = environ.get("PIPEWIRE_RUNTIME_DIR") or environ.get("XDG_RUNTIME_DIR") or ""
    path = os.path.join(folder, environ.get("PIPEWIRE_REMOTE") or "pipewire-0")
    if not os.path.isabs(path) or not hasattr(socket, "AF_UNIX"):
        return None
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(1)
        connection.connect(path)
        connection.setblocking(False)
    except OSError:
        connection.close()
        return None
    return connection


def daemon_ended(connection: socket.socket) -> bool:
    try:
        return not connection.recv(4096)
    except BlockingIOError:
        return False
    except OSError:
        return True


def has_plugins(Gst) -> bool:
    """Every element is there, and PipeWire's can be a source for other apps."""
    if not all(map(Gst.ElementFactory.find, ELEMENTS)):
        return False
    element = Gst.ElementFactory.find("pipewiresink").create(None)
    if not element or not element.find_property("mode"):
        return False
    Gst.util_set_object_arg(element, "mode", "provide")
    return element.get_property("mode").value_nick == "provide"


def describe_pipeline(start: MicStart, output: str) -> str:
    return (
        "appsrc name=mic is-live=true format=time block=false max-bytes=0"
        " ! audioconvert ! audioresample"
        f" ! audio/x-raw,format=S16LE,layout=interleaved,rate={RATE},channels={start.channels}"
        f" ! audiobuffersplit output-buffer-size={QUANTUM * start.channels * 2}"
        f" strict-buffer-size=true ! {output}"
    )


class PipeWireMicSink(MicSink):
    label = DEVICE_LABEL
    # Half a second of packets: PipeWire no longer takes them.
    MAX_QUEUED = 25

    def __init__(self, Gst, output: str = OUTPUT, connect=connect_daemon):
        self.Gst = Gst
        self.output = output
        self.connect = connect
        self.daemon: socket.socket | None = None
        self.pipeline = None
        self.source = None
        self.playout: Playout | None = None
        self.delivered = False

    @classmethod
    def available(cls) -> "PipeWireMicSink | None":
        daemon = connect_daemon()
        if not daemon:
            return None
        daemon.close()
        Gst = load_gstreamer()
        return cls(Gst) if Gst and has_plugins(Gst) else None

    def open(self, start: MicStart) -> None:
        self.close()
        # Kept open: the element doesn't notice when PipeWire goes away.
        self.daemon = self.connect()
        if not self.daemon:
            raise MicSinkError(MicFailure.DEVICE, self._stopped())
        Gst = self.Gst
        self.playout = Playout(start.sample_rate, start.channels)
        self.pipeline = Gst.parse_launch(describe_pipeline(start, self.output))
        self.source = self.pipeline.get_by_name("mic")
        self.source.set_property(
            "caps",
            Gst.Caps.from_string(
                "audio/x-raw,format=S16LE,layout=interleaved"
                f",rate={start.sample_rate},channels={start.channels}"
            ),
        )
        out = self.pipeline.get_by_name("out")
        if out.find_property("stream-properties"):
            properties = Gst.Structure.new_empty("properties")
            for name, value in NODE.items():
                properties.set_value(name, value)
            out.set_property("stream-properties", properties)
        out.get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, self._first_sound)
        # Not a clock that itself waits for the sound to move on.
        self.pipeline.use_clock(Gst.SystemClock.obtain())
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise MicSinkError(MicFailure.DEVICE, self._stopped())

    def write(self, pcm: bytes, gap: bool) -> None:
        self._play(self.playout.add(pcm, gap, self._now()))

    def poll(self) -> bool:
        if daemon_ended(self.daemon) or self.pipeline.get_bus().pop_filtered(
            self.Gst.MessageType.ERROR
        ):
            raise MicSinkError(MicFailure.DEVICE, self._stopped())
        self._play(self.playout.idle(self._now()))
        return self.delivered

    def close(self) -> None:
        pipeline, self.pipeline, self.source = self.pipeline, None, None
        daemon, self.daemon = self.daemon, None
        self.delivered = False
        if pipeline:
            pipeline.set_state(self.Gst.State.NULL)
        if daemon:
            daemon.close()

    def _now(self) -> float:
        elapsed = self.pipeline.get_clock().get_time() - self.pipeline.get_base_time()
        return elapsed / self.Gst.SECOND

    def _play(self, chunks: list[Chunk]) -> None:
        if chunks and self.source.get_property("current-level-buffers") >= self.MAX_QUEUED:
            raise MicSinkError(MicFailure.DEVICE, self._stopped())
        for chunk in chunks:
            buffer = self.Gst.Buffer.new_wrapped(chunk.data)
            buffer.pts = round(chunk.at * self.Gst.SECOND)
            if chunk.restart:
                buffer.set_flags(self.Gst.BufferFlags.DISCONT)
            if self.source.emit("push-buffer", buffer) != self.Gst.FlowReturn.OK:
                raise MicSinkError(MicFailure.DEVICE, self._stopped())

    def _first_sound(self, _pad, _info):
        self.delivered = True
        return self.Gst.PadProbeReturn.REMOVE

    @staticmethod
    def _stopped() -> str:
        return _("The virtual microphone stopped because PipeWire isn't responding.")
