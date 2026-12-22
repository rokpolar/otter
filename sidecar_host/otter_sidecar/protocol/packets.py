"""Wire-compatible packet codec and value objects (matches Swift & Android Protocol v1)."""

import struct
import time
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from socket import timeout

from ..i18n import _

MAX_PACKET = 4 * 1024 * 1024
PROTOCOL_VERSION = 1


class PacketType(IntEnum):
    HELLO = 0x01
    CONFIG = 0x02
    FRAME = 0x03
    TOUCH = 0x04
    CAPS = 0x10
    GESTURE = 0x11
    # Tablet camera (camera.py)
    CAMERA_START = 0x20
    CAMERA_FRAME = 0x21
    CAMERA_STOP = 0x22
    CAMERA_CONTROL = 0x23
    # Tablet microphone (mic.py)
    MIC_START = 0x24
    MIC_DATA = 0x25
    MIC_STOP = 0x26
    MIC_CONTROL = 0x27


class CapsFlag(IntFlag):
    NONE = 0
    EXTENDED = 1 << 0
    INPUT = 1 << 1
    PRESSURE = 1 << 2
    TILT = 1 << 3
    GESTURES = 1 << 4
    WIFI_PAIRING = 1 << 5  # USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md)
    CAMERA = 1 << 6  # This session has a virtual camera for the tablet's camera
    MIC = 1 << 7  # This session has a virtual microphone for the tablet's microphone


class HostOs(IntEnum):
    MACOS = 1
    WINDOWS = 2
    LINUX = 3


class TouchAction(IntEnum):
    DOWN = 0
    MOVE = 1
    UP = 2
    HOVER = 3


class TouchTool(IntEnum):
    FINGER = 0
    STYLUS = 1
    ERASER = 2


class GestureKind(IntEnum):
    SCROLL = 0
    SECONDARY_CLICK = 1


class GesturePhase(IntEnum):
    BEGAN = 0
    CHANGED = 1
    ENDED = 2
    MOMENTUM = 3
    MOMENTUM_END = 4


# Module-level constants kept for concise matching and vector tests.
HELLO, CONFIG, FRAME, TOUCH, CAPS, GESTURE = (
    PacketType.HELLO,
    PacketType.CONFIG,
    PacketType.FRAME,
    PacketType.TOUCH,
    PacketType.CAPS,
    PacketType.GESTURE,
)
CAPS_EXTENDED = CapsFlag.EXTENDED
CAPS_INPUT = CapsFlag.INPUT
CAPS_PRESSURE = CapsFlag.PRESSURE
CAPS_TILT = CapsFlag.TILT
CAPS_GESTURES = CapsFlag.GESTURES
CAPS_WIFI_PAIRING = CapsFlag.WIFI_PAIRING
CAPS_CAMERA = CapsFlag.CAMERA
CAPS_MIC = CapsFlag.MIC
SCROLL, SECONDARY_CLICK = GestureKind.SCROLL, GestureKind.SECONDARY_CLICK
BEGAN, CHANGED, ENDED, MOMENTUM, MOMENTUM_END = (
    GesturePhase.BEGAN,
    GesturePhase.CHANGED,
    GesturePhase.ENDED,
    GesturePhase.MOMENTUM,
    GesturePhase.MOMENTUM_END,
)
HOST_MACOS, HOST_WINDOWS, HOST_LINUX = HostOs.MACOS, HostOs.WINDOWS, HostOs.LINUX


def read_exact(sock, length: int, stop, deadline: float | None = None) -> bytes:
    result = bytearray()
    while len(result) < length:
        if stop.is_set():
            raise InterruptedError()
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError(_("The tablet took too long to respond."))
        try:
            part = sock.recv(length - len(result))
        except timeout:
            continue
        if not part:
            raise ConnectionError(_("The tablet connection closed."))
        result.extend(part)
    return bytes(result)


def read_packet(sock, stop, deadline: float | None = None) -> tuple[int, bytes]:
    (length,) = struct.unpack("<I", read_exact(sock, 4, stop, deadline))
    if not 1 <= length <= MAX_PACKET:
        raise ValueError(_("Invalid video packet size."))
    payload = read_exact(sock, length, stop, deadline)
    return payload[0], payload[1:]


def packet(kind: int, body: bytes) -> bytes:
    if len(body) + 1 > MAX_PACKET:
        raise ValueError(_("The video packet is too large."))
    return struct.pack("<IB", len(body) + 1, int(kind)) + body


@dataclass(frozen=True)
class Hello:
    width: int
    height: int
    fps: int
    bitrate: int

    @classmethod
    def parse(cls, body: bytes) -> "Hello":
        if len(body) < 14:
            raise ValueError(_("The tablet's settings message is incomplete."))
        version, width, height, _density = struct.unpack_from("<HIII", body)
        if version != PROTOCOL_VERSION:
            raise ValueError(_("This tablet app's protocol version isn't supported."))
        if not 1 <= width <= 8192 or not 1 <= height <= 8192:
            raise ValueError(_("The tablet resolution is out of range."))
        fps, bitrate = struct.unpack_from("<HH", body, 14) if len(body) >= 18 else (60, 18)
        return cls(
            width,
            height,
            fps if 15 <= fps <= 120 else 60,
            bitrate if 2 <= bitrate <= 100 else 18,
        )


@dataclass(frozen=True)
class ConfigPacket:
    sps: bytes
    pps: bytes
    width: int
    height: int
    fps: int

    def to_wire(self) -> bytes:
        if not self.sps or not self.pps or max(len(self.sps), len(self.pps)) > 65535:
            raise ValueError(_("Couldn't read the H.264 setup data."))
        body = (
            struct.pack("<H", len(self.sps))
            + self.sps
            + struct.pack("<H", len(self.pps))
            + self.pps
            + struct.pack("<IIH", self.width, self.height, self.fps)
        )
        return packet(PacketType.CONFIG, body)


@dataclass(frozen=True)
class CapsPacket:
    """What this session supports, sent to the tablet right before the first CONFIG."""

    host_os: int
    flags: int

    def to_wire(self) -> bytes:
        return packet(
            PacketType.CAPS,
            struct.pack("<HBI", PROTOCOL_VERSION, int(self.host_os), int(self.flags)),
        )


NAL_TYPE_NON_IDR = 1
NAL_TYPE_IDR = 5
NAL_TYPE_SPS = 7
NAL_TYPE_PPS = 8


class FramePacket:
    def __init__(self, nals: list[bytes], pts_micros: int):
        if not 1 <= len(nals) <= 65535:
            raise ValueError(_("Couldn't read the H.264 frame."))
        self.nals = tuple(nals)
        self.pts_micros = pts_micros
        self.sps: bytes | None = None
        self.pps: bytes | None = None
        self.has_picture = False
        self.is_keyframe = False
        for nal in self.nals:
            if not nal:
                raise ValueError(_("Couldn't read the H.264 frame."))
            kind = nal[0] & 31
            if kind == NAL_TYPE_SPS:
                self.sps = nal
            elif kind == NAL_TYPE_PPS:
                self.pps = nal
            elif kind in (NAL_TYPE_NON_IDR, NAL_TYPE_IDR):
                self.has_picture = True
                if kind == NAL_TYPE_IDR:
                    self.is_keyframe = True

    def to_wire(self) -> bytes:
        header = struct.pack("<QBH", self.pts_micros, self.is_keyframe, len(self.nals))
        payload = b"".join(struct.pack("<I", len(nal)) + nal for nal in self.nals)
        return packet(PacketType.FRAME, header + payload)


def config(sps: bytes, pps: bytes, video) -> bytes:
    return ConfigPacket(sps, pps, video.width, video.height, video.fps).to_wire()


def caps(host_os: int, flags: int) -> bytes:
    return CapsPacket(host_os, flags).to_wire()


def frame(nals: list[bytes], pts: int) -> bytes:
    return FramePacket(nals, pts).to_wire()


@dataclass(frozen=True)
class Gesture:
    """A scroll step or a secondary click. x, y and dx, dy are in 1/65535 of the video size."""

    kind: int
    phase: int
    x: int
    y: int
    dx: int
    dy: int

    @classmethod
    def parse(cls, body: bytes) -> "Gesture":
        if len(body) < 10:
            raise ValueError(_("The input packet is incomplete."))
        fields = struct.unpack_from("<BBHHhh", body)
        if fields[0] > GestureKind.SECONDARY_CLICK or fields[1] > GesturePhase.MOMENTUM_END:
            raise ValueError(_("Unsupported input."))
        return cls(*fields)


@dataclass(frozen=True)
class Touch:
    action: int
    tool: int
    x: int
    y: int
    pressure: int
    tilt_x: int = 0
    tilt_y: int = 0

    @classmethod
    def parse(cls, body: bytes) -> "Touch":
        if len(body) < 8:
            raise ValueError(_("The input packet is incomplete."))
        fields = struct.unpack_from("<BBHHH", body)
        if fields[0] > TouchAction.HOVER or fields[1] > TouchTool.ERASER:
            raise ValueError(_("Unsupported input."))
        tilt = struct.unpack_from("bb", body, 8) if len(body) >= 10 else (0, 0)
        return cls(*fields, *tilt)
