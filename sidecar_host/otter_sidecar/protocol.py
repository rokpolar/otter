"""Wire-compatible with apple/.../Protocol.swift and Android Protocol.kt."""

import struct
import time
from dataclasses import dataclass
from socket import timeout

HELLO, CONFIG, FRAME, TOUCH = 1, 2, 3, 4
MAX_PACKET = 4 * 1024 * 1024


def read_exact(sock, length, stop, deadline=None):
    result = bytearray()
    while len(result) < length:
        if stop.is_set():
            raise InterruptedError()
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("태블릿 응답 시간이 초과됐어요.")
        try:
            part = sock.recv(length - len(result))
        except timeout:
            continue
        if not part:
            raise ConnectionError("태블릿 연결이 종료됐어요.")
        result.extend(part)
    return bytes(result)


def read_packet(sock, stop, deadline=None):
    (length,) = struct.unpack("<I", read_exact(sock, 4, stop, deadline))
    if not 1 <= length <= MAX_PACKET:
        raise ValueError("올바르지 않은 영상 패킷 크기입니다.")
    payload = read_exact(sock, length, stop, deadline)
    return payload[0], payload[1:]


def packet(kind, body):
    if len(body) + 1 > MAX_PACKET:
        raise ValueError("영상 패킷이 너무 큽니다.")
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
            raise ValueError("태블릿 설정 메시지가 불완전합니다.")
        version, width, height, _density = struct.unpack_from("<HIII", body)
        if version != 1:
            raise ValueError("태블릿 앱의 프로토콜 버전을 지원하지 않아요.")
        if not 640 <= width <= 3840 or not 640 <= height <= 2400:
            raise ValueError("태블릿 해상도가 지원 범위를 벗어났어요.")
        fps, bitrate = struct.unpack_from("<HH", body, 14) if len(body) >= 18 else (60, 18)
        return cls(
            width, height, fps if 15 <= fps <= 120 else 60, bitrate if 2 <= bitrate <= 100 else 18
        )


def config(sps, pps, video):
    if not sps or not pps or max(len(sps), len(pps)) > 65535:
        raise ValueError("H.264 초기화 정보를 읽을 수 없어요.")
    return packet(
        CONFIG,
        struct.pack("<H", len(sps))
        + sps
        + struct.pack("<H", len(pps))
        + pps
        + struct.pack("<IIH", video.width, video.height, video.fps),
    )


def frame(nals, pts):
    if not nals or len(nals) > 65535:
        raise ValueError("H.264 프레임을 읽을 수 없어요.")
    key = any(nal[0] & 31 == 5 for nal in nals)
    body = struct.pack("<QBH", pts, key, len(nals))
    return packet(FRAME, body + b"".join(struct.pack("<I", len(nal)) + nal for nal in nals))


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
            raise ValueError("입력 패킷이 불완전합니다.")
        fields = struct.unpack_from("<BBHHH", body)
        if fields[0] > 3 or fields[1] > 2:
            raise ValueError("지원하지 않는 입력입니다.")
        tilt = struct.unpack_from("bb", body, 8) if len(body) >= 10 else (0, 0)
        return cls(*fields, *tilt)
