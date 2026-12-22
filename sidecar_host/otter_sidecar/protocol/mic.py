"""Tablet microphone packets, 0x24-0x27 (docs/PROTOCOL.md). A rejected body ends only the
microphone."""

import struct
from dataclasses import dataclass
from enum import IntEnum

from .packets import PROTOCOL_VERSION, PacketType, packet

MAX_MIC_PAYLOAD = 16 * 1024
MIC_DATA_HEADER = 10
MIN_MIC_RATE, MAX_MIC_RATE, MAX_MIC_CHANNELS = 8000, 48000, 2
MIN_MIC_FRAME_MS, MAX_MIC_FRAME_MS = 5, 60
MIC_PACKETS = (PacketType.MIC_START, PacketType.MIC_DATA, PacketType.MIC_STOP)


class MicCodec(IntEnum):
    PCM_S16LE = 0
    OPUS = 1  # Set aside. No tablet sends it and no host takes it.


class MicStopReason(IntEnum):
    USER = 0
    PERMISSION = 1
    PREEMPTED = 2
    THERMAL = 3
    ERROR = 4


class MicControlKind(IntEnum):
    READY = 0
    FAILED = 1


class MicFailure(IntEnum):
    """The value of a FAILED control. For diagnostics; the tablet handles all of them alike."""

    UNKNOWN = 0
    INVALID = 1
    DEVICE = 2


@dataclass(frozen=True)
class MicStart:
    stream_id: int
    channels: int
    sample_rate: int
    frame_samples: int

    @property
    def payload_bytes(self) -> int:
        """Every MIC_DATA of this stream carries exactly this much sound."""
        return self.frame_samples * self.channels * 2

    @classmethod
    def parse(cls, body: bytes) -> "MicStart":
        if len(body) < 11:
            raise ValueError("Microphone setup is truncated")
        version, stream_id, codec, channels, rate, samples = struct.unpack_from("<HBBBIH", body)
        if version != PROTOCOL_VERSION or codec != MicCodec.PCM_S16LE:
            raise ValueError("Microphone format is not supported")
        if not 1 <= channels <= MAX_MIC_CHANNELS or not MIN_MIC_RATE <= rate <= MAX_MIC_RATE:
            raise ValueError("Microphone channels or sample rate are out of range")
        if not rate * MIN_MIC_FRAME_MS <= samples * 1000 <= rate * MAX_MIC_FRAME_MS:
            raise ValueError("Microphone packets are too short or too long")
        return cls(stream_id, channels, rate, samples)


@dataclass(frozen=True)
class MicData:
    stream_id: int
    discontinuity: bool
    pts_micros: int
    payload: bytes

    @classmethod
    def parse(cls, body: bytes, payload_bytes: int) -> "MicData":
        """`payload_bytes` comes from the START of the stream."""
        if len(body) != MIC_DATA_HEADER + payload_bytes or payload_bytes > MAX_MIC_PAYLOAD:
            raise ValueError("Microphone packet has the wrong size")
        stream_id, flags, pts = struct.unpack_from("<BBQ", body)
        return cls(stream_id, bool(flags & 1), pts, body[MIC_DATA_HEADER:])


@dataclass(frozen=True)
class MicStop:
    stream_id: int
    reason: int

    @classmethod
    def parse(cls, body: bytes) -> "MicStop":
        if len(body) < 2:
            raise ValueError("Microphone stop is truncated")
        # A stop always stops, whatever a newer tablet gives as the reason.
        return cls(body[0], min(body[1], MicStopReason.ERROR))


def mic_control(stream_id: int, kind: int, value: int = 0) -> bytes:
    return packet(PacketType.MIC_CONTROL, struct.pack("<BBI", stream_id, int(kind), int(value)))
