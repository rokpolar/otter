"""Reusable GStreamer H.264 capture/encode component composed by GNOME and X11 backends."""

import threading
import time
from collections.abc import Callable, Iterator

from ..domain.errors import SetupRequired
from ..domain.model import Video
from ..i18n import _
from ..protocol.h264 import AnnexB

REQUIRED_PLUGINS = ("videoconvert", "videoscale", "videorate", "x264enc", "h264parse", "appsink")


def load_gstreamer():
    """The Gst module, or None when it is missing."""
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
    except (ImportError, ValueError):
        return None
    return Gst


class GStreamerCapture:
    """Runs a GStreamer source -> x264enc -> appsink pipeline and yields Annex-B access units."""

    def __init__(self, stop: threading.Event, session_closed: threading.Event | None = None):
        self.stop = stop
        self.session_closed = session_closed
        self.pipeline = None
        self.Gst = Gst = load_gstreamer()
        if not Gst:
            raise SetupRequired(
                _("GStreamer and Python GObject are required. See the Ubuntu setup guide.")
            )
        missing = [name for name in REQUIRED_PLUGINS if not Gst.ElementFactory.find(name)]
        if missing:
            raise SetupRequired(
                _("GStreamer plugins are required: {plugins}").format(plugins=", ".join(missing))
            )

    def require_element(self, element_name: str, missing_message: str) -> None:
        if not self.Gst.ElementFactory.find(element_name):
            raise SetupRequired(missing_message)

    def stream(
        self,
        source: str,
        video: Video,
        on_first_sample: Callable[[tuple[int, int]], None] | None = None,
    ) -> Iterator[list[bytes]]:
        """Report the negotiated size of the named capture source before resizing the video."""
        Gst = self.Gst
        pipeline_desc = (
            source + " ! queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream"
            " ! videoconvert ! videoscale ! videorate drop-only=true"
            f" ! video/x-raw,format=I420,width={video.width},height={video.height},framerate={video.fps}/1"
            f" ! x264enc tune=zerolatency speed-preset=ultrafast bitrate={video.bitrate * 1000}"
            f" key-int-max={video.fps * 4} bframes=0 byte-stream=true aud=true"
            " ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au"
            " ! appsink name=video sync=true max-buffers=1 drop=false"
        )
        self.pipeline = Gst.parse_launch(pipeline_desc)
        capture_source = self.pipeline.get_by_name("capture_source")
        if capture_source and capture_source.find_property("keepalive-time"):
            if not capture_source.get_factory().check_version(1, 6, 12):
                # Keep PipeWire buffer recycling on the source thread. Older
                # plugins can deadlock when the downstream queue releases a
                # shared buffer (PipeWire #5507).
                if capture_source.find_property("use-bufferpool"):
                    capture_source.set_property("use-bufferpool", False)
                elif capture_source.find_property("always-copy"):
                    capture_source.set_property("always-copy", True)
            # Keep idle input ticking faster than the output cadence, so
            # videorate can select frames without duplicating a delayed batch.
            capture_source.set_property("keepalive-time", max(1, 500 // video.fps))
            if capture_source.find_property("provide-clock"):
                # Keep output pacing independent of an idle PipeWire stream.
                capture_source.set_property("provide-clock", False)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError(_("Couldn't start screen capture."))

        sink = self.pipeline.get_by_name("video")
        bus = self.pipeline.get_bus()
        deadline = time.monotonic() + 15
        first = True
        while not self.stop.is_set():
            if self.session_closed and self.session_closed.is_set():
                raise SetupRequired(
                    _("The system ended screen sharing. Choose Try again to share again.")
                )
            message = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
            if message:
                if message.type == Gst.MessageType.ERROR:
                    error, _debug = message.parse_error()
                    raise RuntimeError(
                        _("Screen capture stopped. {detail}").format(detail=error.message)
                    )
                raise SetupRequired(
                    _("The system ended screen sharing. Choose Try again to share again.")
                )
            sample = sink.emit("try-pull-sample", 100 * Gst.MSECOND)
            if sample is None:
                if first and time.monotonic() > deadline:
                    raise TimeoutError(
                        _("No first frame arrived. Check the screen-sharing settings and PipeWire.")
                    )
                continue
            if self.stop.is_set():
                break
            if first:
                first = False
                if on_first_sample:
                    caps = capture_source.get_static_pad("src").get_current_caps()
                    size = caps.get_structure(0)
                    on_first_sample((size.get_value("width"), size.get_value("height")))
            buffer = sample.get_buffer()
            # alignment=au: every sample contains exactly one complete access unit.
            data = buffer.extract_dup(0, buffer.get_size())
            for unit in AnnexB().feed(data, final=True):
                yield unit

    def force_keyframe(self):
        if not self.pipeline:
            return
        import gi

        gi.require_version("GstVideo", "1.0")
        from gi.repository import GstVideo

        event = GstVideo.video_event_new_upstream_force_key_unit(self.Gst.CLOCK_TIME_NONE, True, 0)
        self.pipeline.get_by_name("video").get_static_pad("sink").push_event(event)

    def interrupt(self) -> None:
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)
