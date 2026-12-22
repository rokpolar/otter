"""Tablet camera packets, 0x20-0x23 (docs/PROTOCOL.md). A rejected body ends only the camera."""

import struct
from dataclasses import dataclass
from enum import IntEnum

from .packets import NAL_TYPE_IDR, NAL_TYPE_PPS, NAL_TYPE_SPS, PROTOCOL_VERSION, PacketType, packet

MAX_CAMERA_PACKET = 512 * 1024  # The length field: the type byte and the body.
MAX_CAMERA_WIDTH, MAX_CAMERA_HEIGHT, MAX_CAMERA_FPS = 1920, 1080, 30
CAMERA_PACKETS = (PacketType.CAMERA_START, PacketType.CAMERA_FRAME, PacketType.CAMERA_STOP)


class CameraFacing(IntEnum):
    FRONT = 0
    BACK = 1
    EXTERNAL = 2


class CameraStopReason(IntEnum):
    USER = 0
    PERMISSION = 1
    PREEMPTED = 2
    THERMAL = 3
    ERROR = 4


class CameraControlKind(IntEnum):
    READY = 0
    FAILED = 1
    REQUEST_IDR = 2
    BITRATE_CAP = 3


class CameraFailure(IntEnum):
    """The value of a FAILED control. For diagnostics; the tablet handles all of them alike."""

    UNKNOWN = 0
    INVALID = 1
    DEVICE = 2
    DECODER = 3


def _parameter_set(body: bytes, offset: int, kind: int) -> tuple[bytes, int]:
    if len(body) < offset + 2:
        raise ValueError("Camera setup is truncated")
    (length,) = struct.unpack_from("<H", body, offset)
    nal = body[offset + 2 : offset + 2 + length]
    if not nal or len(nal) != length or nal[0] & 31 != kind:
        raise ValueError("Camera parameter sets are invalid")
    return nal, offset + 2 + length


@dataclass(frozen=True)
class CameraStart:
    stream_id: int
    facing: int
    fps: int
    width: int
    height: int
    sps: bytes
    pps: bytes

    @classmethod
    def parse(cls, body: bytes) -> "CameraStart":
        if len(body) < 10:
            raise ValueError("Camera setup is truncated")
        version, stream_id, codec, facing, fps, width, height = struct.unpack_from("<HBBBBHH", body)
        if version != PROTOCOL_VERSION or codec != 0 or facing > CameraFacing.EXTERNAL:
            raise ValueError("Camera format is not supported")
        if not 1 <= fps <= MAX_CAMERA_FPS:
            raise ValueError("Camera frame rate is out of range")
        if not 2 <= width <= MAX_CAMERA_WIDTH or not 2 <= height <= MAX_CAMERA_HEIGHT:
            raise ValueError("Camera size is out of range")
        if width % 2 or height % 2:
            raise ValueError("Camera size is odd")
        sps, offset = _parameter_set(body, 10, NAL_TYPE_SPS)
        pps, _end = _parameter_set(body, offset, NAL_TYPE_PPS)
        return cls(stream_id, facing, fps, width, height, sps, pps)


@dataclass(frozen=True)
class CameraFrame:
    stream_id: int
    idr: bool
    pts_micros: int
    nals: tuple[bytes, ...]

    @classmethod
    def parse(cls, body: bytes) -> "CameraFrame":
        if len(body) < 12:
            raise ValueError("Camera frame is truncated")
        stream_id, flags, pts, count = struct.unpack_from("<BBQH", body)
        nals, offset = [], 12
        for _index in range(count):
            if len(body) < offset + 5:
                raise ValueError("Camera frame is truncated")
            (length,) = struct.unpack_from("<I", body, offset)
            offset += 4
            if not 1 <= length <= len(body) - offset:
                raise ValueError("Camera frame is damaged")
            nals.append(body[offset : offset + length])
            offset += length
        if not nals or offset != len(body):
            raise ValueError("Camera frame is damaged")
        idr = bool(flags & 1)
        if idr != any(nal[0] & 31 == NAL_TYPE_IDR for nal in nals):
            raise ValueError("Camera frame type does not match its flag")
        return cls(stream_id, idr, pts, tuple(nals))


@dataclass(frozen=True)
class CameraStop:
    stream_id: int
    reason: int

    @classmethod
    def parse(cls, body: bytes) -> "CameraStop":
        if len(body) < 2:
            raise ValueError("Camera stop is truncated")
        # A stop always stops, whatever a newer tablet gives as the reason.
        return cls(body[0], min(body[1], CameraStopReason.ERROR))


def camera_control(stream_id: int, kind: int, value: int = 0) -> bytes:
    return packet(PacketType.CAMERA_CONTROL, struct.pack("<BBI", stream_id, int(kind), int(value)))
