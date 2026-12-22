"""Ubuntu's virtual camera: tablet H.264 through GStreamer into a v4l2loopback device.

Otter uses a device that is already there. Loading the module needs an administrator, which only
the button in Settings asks for (linux/otter/camera.py).
"""

import os
import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from ..domain.ports import CameraSink, CameraSinkError
from ..i18n import _
from ..protocol.camera import MAX_CAMERA_FPS, MAX_CAMERA_WIDTH, CameraFailure, CameraStart

DEVICE_LABEL = "Otter Camera"
LOOPBACK_DRIVER = "v4l2 loopback"
VIDIOC_QUERYCAP = 0x80685600
CAP_VIDEO_CAPTURE, CAP_VIDEO_OUTPUT, CAP_DEVICE_CAPS = 0x1, 0x2, 0x80000000
ELEMENTS = ("appsrc", "h264parse", "videoconvert", "videoscale", "identity", "v4l2sink")
DECODERS = ("openh264dec", "avdec_h264")


@dataclass(frozen=True)
class VideoDevice:
    path: str
    driver: str
    label: str
    capabilities: int

    @property
    def is_loopback(self) -> bool:
        return self.driver == LOOPBACK_DRIVER

    @property
    def is_free(self) -> bool:
        """With exclusive_caps=1 a loopback device takes output until something writes to it, and
        is only a camera from then on. Without that option nothing says whether it is in use, and
        Chrome doesn't list it, so only a device that is Otter's own counts as free."""
        if not self.is_loopback or not self.capabilities & CAP_VIDEO_OUTPUT:
            return False
        return self.label == DEVICE_LABEL or not self.capabilities & CAP_VIDEO_CAPTURE


def query_device(path: str) -> VideoDevice | None:
    """None when the device is gone or this user may not write to it."""
    import fcntl

    try:
        descriptor = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        reply = bytearray(104)
        fcntl.ioctl(descriptor, VIDIOC_QUERYCAP, reply)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    driver, card, _bus, _version, capabilities, device = struct.unpack_from("<16s32s32sIII", reply)
    return VideoDevice(
        path,
        driver.split(b"\0")[0].decode(errors="replace"),
        card.split(b"\0")[0].decode(errors="replace"),
        device if capabilities & CAP_DEVICE_CAPS else capabilities,
    )


def video_paths() -> list[str]:
    """Loopback devices only, by their name in sysfs, so no real camera is ever opened."""
    paths = []
    for entry in sorted(Path("/sys/devices/virtual/video4linux").glob("video*")):
        paths.append(f"/dev/{entry.name}")
    return paths


def find_device(
    paths: Iterable[str] | None = None,
    query: Callable[[str], VideoDevice | None] = query_device,
) -> VideoDevice | None:
    """Otter's own device, or else one that nothing is using."""
    found = [query(path) for path in (video_paths() if paths is None else paths)]
    free = [device for device in found if device and device.is_free]
    return min(free, key=lambda device: device.label != DEVICE_LABEL, default=None)


def load_gstreamer():
    """The Gst module, or None when it or an element the camera needs is missing."""
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
    except (ImportError, ValueError):
        return None
    return Gst


def find_decoder(Gst) -> str | None:
    for name in DECODERS:
        if Gst.ElementFactory.find(name):
            return name
    # decodebin alone proves nothing: something has to be able to decode H.264.
    decoders = Gst.ElementFactory.list_get_elements(
        Gst.ELEMENT_FACTORY_TYPE_DECODER, Gst.Rank.MARGINAL
    )
    h264 = Gst.Caps.from_string("video/x-h264")
    usable = Gst.ElementFactory.list_filter(decoders, h264, Gst.PadDirection.SINK, False)
    return "decodebin" if usable and Gst.ElementFactory.find("decodebin") else None


def describe_pipeline(start: CameraStart, decoder: str, output: str) -> str:
    """The stream's real size comes from its SPS, so it is checked before anything is decoded. The
    camera keeps the size the tablet announced: apps that have it open can't follow a change."""
    return (
        "appsrc name=camera is-live=true format=time do-timestamp=true block=false max-bytes=0"
        " ! h264parse"
        # 1088: some encoders leave 1080 rounded up to whole macroblocks.
        f" ! video/x-h264,width=(int)[2,{MAX_CAMERA_WIDTH}],height=(int)[2,1088]"
        f" ! {decoder} ! videoconvert ! videoscale add-borders=true"
        f" ! video/x-raw,format=YUY2,width={start.width},height={start.height}"
        ",pixel-aspect-ratio=1/1"
        # v4l2loopback can't lend its buffers to the converter.
        f" ! identity name=picture drop-allocation=true ! {output}"
    )


class V4l2CameraSink(CameraSink):
    # Half a second of video: beyond that the computer isn't keeping up.
    MAX_QUEUED = MAX_CAMERA_FPS // 2

    def __init__(self, Gst, decoder: str, device: VideoDevice, find=find_device, output=None):
        self.Gst = Gst
        self.decoder = decoder
        self.device = device
        self.find = find
        self.output = output or (
            lambda path: (
                f"v4l2sink device={path} sync=false async=false qos=false enable-last-sample=false"
            )
        )
        self.pipeline = None
        self.source = None
        self.delivered = False

    @classmethod
    def available(cls) -> "V4l2CameraSink | None":
        device = find_device()
        Gst = load_gstreamer() if device else None
        if not Gst or not all(map(Gst.ElementFactory.find, ELEMENTS)):
            return None
        decoder = find_decoder(Gst)
        return cls(Gst, decoder, device) if decoder else None

    @property
    def label(self) -> str:
        return self.device.label

    def open(self, start: CameraStart) -> None:
        self.close()
        # Another app may have taken it since the session began.
        device = self.find()
        if not device:
            raise CameraSinkError(CameraFailure.DEVICE, self._device_problem())
        self.device = device
        Gst = self.Gst
        self.pipeline = Gst.parse_launch(
            describe_pipeline(start, self.decoder, self.output(device.path))
        )
        self.source = self.pipeline.get_by_name("camera")
        self.source.set_property(
            "caps",
            Gst.Caps.from_string(
                f"video/x-h264,stream-format=byte-stream,alignment=au,framerate={start.fps}/1"
            ),
        )
        picture = self.pipeline.get_by_name("picture").get_static_pad("src")
        picture.add_probe(Gst.PadProbeType.BUFFER, self._first_picture)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise CameraSinkError(CameraFailure.DEVICE, self._device_problem())

    def write(self, nals: tuple[bytes, ...]) -> bool:
        if self.source.get_property("current-level-buffers") >= self.MAX_QUEUED:
            return False
        data = b"".join(b"\x00\x00\x00\x01" + nal for nal in nals)
        buffer = self.Gst.Buffer.new_wrapped(data)
        return self.source.emit("push-buffer", buffer) == self.Gst.FlowReturn.OK

    def poll(self) -> bool:
        if self.pipeline:
            message = self.pipeline.get_bus().pop_filtered(self.Gst.MessageType.ERROR)
            if message:
                error, _debug = message.parse_error()
                if "resource" in str(error.domain):
                    raise CameraSinkError(CameraFailure.DEVICE, self._device_problem())
                raise CameraSinkError(
                    CameraFailure.DECODER, _("Couldn't read the tablet camera's video.")
                )
        return self.delivered

    def close(self) -> None:
        pipeline, self.pipeline, self.source = self.pipeline, None, None
        self.delivered = False
        if pipeline:
            pipeline.set_state(self.Gst.State.NULL)

    def _first_picture(self, _pad, _info):
        self.delivered = True
        return self.Gst.PadProbeReturn.REMOVE

    @staticmethod
    def _device_problem() -> str:
        return _("Another app is using the virtual camera, or it was removed.")
