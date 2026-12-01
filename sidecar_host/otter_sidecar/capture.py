"""GStreamer encoding shared by GNOME PipeWire and X11 capture sources."""

import time

from .adb import SetupRequired
from .h264 import AnnexB
from .i18n import _


class Capture:
    def __init__(self, options, video, stop, emit):
        self.options, self.video, self.stop, self.emit = options, video, stop, emit
        self.pipeline = None
        self.down = False
        try:
            import gi

            gi.require_version("Gst", "1.0")
            from gi.repository import Gst

            self.Gst = Gst
            Gst.init(None)
        except (ImportError, ValueError) as error:
            raise SetupRequired(
                _("GStreamer and Python GObject are required. See the Ubuntu setup guide.")
            ) from error
        required = ("videoconvert", "videoscale", "videorate", "x264enc", "h264parse", "appsink")
        missing = [name for name in required if not Gst.ElementFactory.find(name)]
        if missing:
            raise SetupRequired(
                _("GStreamer plugins are required: {plugins}").format(plugins=", ".join(missing))
            )

    def _capture(self, source):
        Gst, v = self.Gst, self.video
        pipeline = (
            source + " ! queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream"
            " ! videoconvert ! videoscale ! videorate"
            f" ! video/x-raw,format=I420,width={v.width},height={v.height},framerate={v.fps}/1"
            f" ! x264enc tune=zerolatency speed-preset=ultrafast bitrate={v.bitrate * 1000}"
            f" key-int-max={v.fps * 4} bframes=0 byte-stream=true aud=true"
            " ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au"
            " ! appsink name=video sync=false max-buffers=2 drop=false"
        )
        self.pipeline = Gst.parse_launch(pipeline)
        capture_source = self.pipeline.get_by_name("capture_source")
        if capture_source and capture_source.find_property("keepalive-time"):
            capture_source.set_property("keepalive-time", 1000)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError(_("Couldn't start screen capture."))
        sink, bus = self.pipeline.get_by_name("video"), self.pipeline.get_bus()
        deadline, first = time.monotonic() + 15, True
        while not self.stop.is_set():
            if getattr(self, "closed", None) and self.closed.is_set():
                raise SetupRequired(
                    _("The system ended screen sharing. Press Resume to share again.")
                )
            message = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
            if message:
                if message.type == Gst.MessageType.ERROR:
                    error, _debug = message.parse_error()
                    raise RuntimeError(
                        _("Screen capture stopped. {detail}").format(detail=error.message)
                    )
                raise SetupRequired(
                    _("The system ended screen sharing. Press Resume to share again.")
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
                self._on_first_sample()
            buffer = sample.get_buffer()
            # alignment=au: every sample contains exactly one complete access unit.
            data = buffer.extract_dup(0, buffer.get_size())
            for unit in AnnexB().feed(data, final=True):
                yield unit

    def _on_first_sample(self):
        pass

    def interrupt(self):
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)

    def close(self):
        self.interrupt()
        self.cancel_input()
