"""Wire-compatible with apple/.../Protocol.swift and Android Protocol.kt."""

import struct
import time
from dataclasses import dataclass
from socket import timeout

from .i18n import _

HELLO, CONFIG, FRAME, TOUCH, CAPS, GESTURE = 1, 2, 3, 4, 0x10, 0x11
CAPS_EXTENDED, CAPS_INPUT, CAPS_PRESSURE, CAPS_TILT, CAPS_GESTURES = 1, 2, 4, 8, 16
# GESTURE kinds and scroll phases (docs/PROTOCOL.md)
SCROLL, SECONDARY_CLICK = 0, 1
BEGAN, CHANGED, ENDED, MOMENTUM, MOMENTUM_END = 0, 1, 2, 3, 4
HOST_MACOS, HOST_WINDOWS, HOST_LINUX = 1, 2, 3
MAX_PACKET = 4 * 1024 * 1024


def read_exact(sock, length, stop, deadline=None):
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


def read_packet(sock, stop, deadline=None):
    (length,) = struct.unpack("<I", read_exact(sock, 4, stop, deadline))
    if not 1 <= length <= MAX_PACKET:
        raise ValueError(_("Invalid video packet size."))
    payload = read_exact(sock, length, stop, deadline)
    return payload[0], payload[1:]


def packet(kind, body):
    if len(body) + 1 > MAX_PACKET:
        raise ValueError(_("The video packet is too large."))
    return struct.pack("<IB", len(body) + 1, kind) + body


@dataclass(frozen=True)
class Hello:
    width: int
    height: int
    fps: int
    bitrate: int

    @classmethod
    def parse(cls, body):
        if len(body) < 14:
            raise ValueError(_("The tablet's settings message is incomplete."))
        version, width, height, _density = struct.unpack_from("<HIII", body)
        if version != 1:
            raise ValueError(_("This tablet app's protocol version isn't supported."))
        if not 1 <= width <= 8192 or not 1 <= height <= 8192:
            raise ValueError(_("The tablet resolution is out of range."))
        fps, bitrate = struct.unpack_from("<HH", body, 14) if len(body) >= 18 else (60, 18)
        return cls(
            width, height, fps if 15 <= fps <= 120 else 60, bitrate if 2 <= bitrate <= 100 else 18
        )


def config(sps, pps, video):
    if not sps or not pps or max(len(sps), len(pps)) > 65535:
        raise ValueError(_("Couldn't read the H.264 setup data."))
    return packet(
        CONFIG,
        struct.pack("<H", len(sps))
        + sps
        + struct.pack("<H", len(pps))
        + pps
        + struct.pack("<IIH", video.width, video.height, video.fps),
    )


def caps(host_os, flags):
    """What this session supports, sent to the tablet right before the first CONFIG."""
    return packet(CAPS, struct.pack("<HBI", 1, host_os, flags))


def frame(nals, pts):
    if not nals or len(nals) > 65535:
        raise ValueError(_("Couldn't read the H.264 frame."))
    key = any(nal[0] & 31 == 5 for nal in nals)
    body = struct.pack("<QBH", pts, key, len(nals))
    return packet(FRAME, body + b"".join(struct.pack("<I", len(nal)) + nal for nal in nals))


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
    def parse(cls, body):
        if len(body) < 10:
            raise ValueError(_("The input packet is incomplete."))
        fields = struct.unpack_from("<BBHHhh", body)
        if fields[0] > SECONDARY_CLICK or fields[1] > MOMENTUM_END:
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
    def parse(cls, body):
        if len(body) < 8:
            raise ValueError(_("The input packet is incomplete."))
        fields = struct.unpack_from("<BBHHH", body)
        if fields[0] > 3 or fields[1] > 2:
            raise ValueError(_("Unsupported input."))
        tilt = struct.unpack_from("bb", body, 8) if len(body) >= 10 else (0, 0)
        return cls(*fields, *tilt)
