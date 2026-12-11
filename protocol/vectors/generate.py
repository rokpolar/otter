"""Writes v1.json, the shared protocol v1 test vectors (docs/PROTOCOL.md).

Packs bytes with struct directly, independent of every implementation under test.
Run: python3 protocol/vectors/generate.py
"""

import json
import struct
from pathlib import Path

MAX_PACKET = 4 * 1024 * 1024


def packet(kind, body=b""):
    return struct.pack("<IB", len(body) + 1, kind) + body


def hello(width=1920, height=1200, density=320, fps=30, bitrate=18, version=1, short=False):
    body = struct.pack("<HIII", version, width, height, density)
    return body if short else body + struct.pack("<HH", fps, bitrate)


def hello_case(name, body, expect, canonical=False):
    case = {"name": name, "body": body.hex(), "expect": expect}
    return case | ({"canonical": True} if canonical else {})


def hello_fields(width=1920, height=1200, density=320, fps=30, bitrate=18):
    return {"width": width, "height": height, "density": density, "fps": fps, "bitrate": bitrate}


SPS, PPS = bytes.fromhex("67640028"), bytes.fromhex("68ee")


def config(sps=SPS, pps=PPS, tail=b""):
    return struct.pack("<H", len(sps)) + sps + struct.pack("<H", len(pps)) + pps + tail


def frame(nals, pts=123456, key=1, count=None, tail=b""):
    body = struct.pack("<QBH", pts, key, len(nals) if count is None else count)
    return body + b"".join(struct.pack("<I", len(n)) + n for n in nals) + tail


IDR, SEI = bytes.fromhex("658884"), bytes.fromhex("0601")
TOUCH_BODY = struct.pack("<BBHHHbb", 1, 1, 65535, 32768, 32768, -64, 127)
TOUCH = {"action": 1, "tool": 1, "x": 65535, "y": 32768, "pressure": 32768, "tiltX": -64, "tiltY": 127}

def caps(os_id, flags, version=1, tail=b""):
    return struct.pack("<HBI", version, os_id, flags) + tail


def caps_fields(os_id, extended=False, input=False, pressure=False, tilt=False, gestures=False,
                wifi_pairing=False):
    return {
        "os": os_id,
        "extended": extended,
        "input": input,
        "pressure": pressure,
        "tilt": tilt,
        "gestures": gestures,
        "wifiPairing": wifi_pairing,
    }


def gesture(kind, phase, x, y, dx, dy, tail=b""):
    return struct.pack("<BBHHhh", kind, phase, x, y, dx, dy) + tail


def gesture_fields(kind, phase, x, y, dx, dy):
    return {"kind": kind, "phase": phase, "x": x, "y": y, "dx": dx, "dy": dy}


vectors = {
    "version": 1,
    # Each reader consumes "stream" (+ "padZeros" zero bytes) and must yield "expect" in
    # order, then fail on the next read: "eof" (stream ended or truncated) or "reject"
    # (invalid length). Readers that skip unknown types internally drop those entries.
    "packets": [
        {
            "name": "unknown type is returned and stream stays aligned",
            "stream": (packet(0x7F, b"\x01\x02") + packet(4, b"\x09")).hex(),
            "expect": [{"type": 0x7F, "bodyLength": 2}, {"type": 4, "bodyLength": 1}],
            "end": "eof",
        },
        {
            "name": "zero length is rejected",
            "stream": struct.pack("<I", 0).hex(),
            "expect": [],
            "end": "reject",
        },
        {
            "name": "length above 4 MiB is rejected before reading the body",
            "stream": struct.pack("<I", MAX_PACKET + 1).hex(),
            "expect": [],
            "end": "reject",
        },
        {
            "name": "length of exactly 4 MiB is accepted",
            "stream": struct.pack("<IB", MAX_PACKET, 0x7F).hex(),
            "padZeros": MAX_PACKET - 1,
            "expect": [{"type": 0x7F, "bodyLength": MAX_PACKET - 1}],
            "end": "eof",
        },
        {
            "name": "type-only packet has an empty body",
            "stream": packet(0x7F).hex(),
            "expect": [{"type": 0x7F, "bodyLength": 0}],
            "end": "eof",
        },
        {
            "name": "truncated body ends the stream",
            "stream": (struct.pack("<IB", 5, 4) + b"\x00\x00").hex(),
            "expect": [],
            "end": "eof",
        },
    ],
    # Parsed by the hosts. "canonical" bodies are what the tablet serializes.
    "hello": [
        hello_case("full 18-byte hello", hello(), hello_fields(), canonical=True),
        hello_case("14-byte hello uses default fps and bitrate", hello(short=True),
                   hello_fields(fps=60, bitrate=18)),
        hello_case("unknown trailing bytes are ignored", hello() + b"\xff\xff", hello_fields()),
        hello_case("13 bytes is rejected", hello(short=True)[:13], None),
        hello_case("version 2 is rejected", hello(version=2), None),
        hello_case("smallest dimensions accepted", hello(width=1, height=1),
                   hello_fields(width=1, height=1)),
        hello_case("largest dimensions accepted", hello(width=8192, height=8192),
                   hello_fields(width=8192, height=8192)),
        hello_case("zero width is rejected", hello(width=0), None),
        hello_case("height above 8192 is rejected", hello(height=8193), None),
        hello_case("fps outside 15-120 falls back to 60", hello(fps=200), hello_fields(fps=60)),
        hello_case("bitrate outside 2-100 falls back to 18", hello(bitrate=1), hello_fields(bitrate=18)),
    ],
    # Parsed by the tablet. "canonical" bodies are what the hosts serialize.
    "config": [
        {
            "name": "config with size and fps",
            "body": config(tail=struct.pack("<IIH", 1920, 1200, 30)).hex(),
            "expect": {"sps": SPS.hex(), "pps": PPS.hex(), "width": 1920, "height": 1200, "fps": 30},
            "canonical": True,
        },
        {
            "name": "config without the optional block",
            "body": config().hex(),
            "expect": {"sps": SPS.hex(), "pps": PPS.hex(), "width": None, "height": None, "fps": None},
        },
        {
            "name": "partial optional block is ignored",
            "body": config(tail=struct.pack("<I", 1920)).hex(),
            "expect": {"sps": SPS.hex(), "pps": PPS.hex(), "width": None, "height": None, "fps": None},
        },
        {
            "name": "unknown bytes after the optional block are ignored",
            "body": config(tail=struct.pack("<IIH", 1920, 1200, 30) + b"\xff").hex(),
            "expect": {"sps": SPS.hex(), "pps": PPS.hex(), "width": 1920, "height": 1200, "fps": 30},
        },
        {
            "name": "sps length past the body is rejected",
            "body": (struct.pack("<H", 9) + SPS).hex(),
            "expect": None,
        },
        {
            "name": "body shorter than two lengths is rejected",
            "body": "040067",
            "expect": None,
        },
    ],
    # Parsed by the tablet. "canonical" bodies are what the hosts serialize.
    "frame": [
        {
            "name": "keyframe with two NALs",
            "body": frame([IDR, SEI]).hex(),
            "expect": {"pts": 123456, "keyframe": True, "nals": [IDR.hex(), SEI.hex()]},
            "canonical": True,
        },
        {
            "name": "non-key frame",
            "body": frame([bytes.fromhex("419a")], key=0).hex(),
            "expect": {"pts": 123456, "keyframe": False, "nals": ["419a"]},
            "canonical": True,
        },
        {"name": "body shorter than the header is rejected", "body": frame([])[:10].hex(), "expect": None},
        {"name": "zero NAL count is rejected", "body": frame([]).hex(), "expect": None},
        {"name": "empty NAL is rejected", "body": frame([b""]).hex(), "expect": None},
        {"name": "NAL longer than the body is rejected", "body": frame([IDR])[:-1].hex(), "expect": None},
        {"name": "trailing bytes are rejected", "body": frame([IDR], tail=b"\x00").hex(), "expect": None},
        {"name": "NAL count above the body is rejected", "body": frame([IDR], count=2).hex(), "expect": None},
    ],
    # Parsed by the tablet. "canonical" bodies are what the hosts serialize.
    # os: 1 macOS, 2 Windows, 3 Linux. flags: 1 extended, 2 input, 4 pressure, 8 tilt, 16 gestures,
    # 32 USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md).
    "caps": [
        {
            "name": "macOS extended display with pressure, tilt and gestures",
            "body": caps(1, 0b11111).hex(),
            "expect": caps_fields(1, True, True, True, True, True),
            "canonical": True,
        },
        {
            "name": "Windows mirror with pointer input and gestures",
            "body": caps(2, 0b10010).hex(),
            "expect": caps_fields(2, input=True, gestures=True),
            "canonical": True,
        },
        {
            "name": "Linux display only",
            "body": caps(3, 0).hex(),
            "expect": caps_fields(3),
            "canonical": True,
        },
        {
            "name": "macOS with USB-assisted Wi-Fi pairing",
            "body": caps(1, 0b111111).hex(),
            "expect": caps_fields(1, True, True, True, True, True, wifi_pairing=True),
            "canonical": True,
        },
        {
            "name": "unknown flag bits, unknown os and trailing bytes are ignored",
            "body": caps(9, 0xFFFF_FFE1, tail=b"\xff").hex(),
            "expect": caps_fields(0, extended=True, wifi_pairing=True),
        },
        {
            "name": "bits above the Wi-Fi pairing bit are ignored",
            "body": caps(2, 0xFFFF_FFC0).hex(),
            "expect": caps_fields(2),
        },
        {"name": "6 bytes is rejected", "body": caps(1, 1)[:6].hex(), "expect": None},
        {"name": "version 2 is rejected", "body": caps(1, 1, version=2).hex(), "expect": None},
    ],
    # Parsed by the hosts; the tablet sends GESTURE only to hosts whose CAPS has the gestures bit.
    # kind: 0 scroll, 1 secondary click. phase: 0 began, 1 changed, 2 ended, 3 momentum, 4 momentum end.
    # dx/dy: finger movement in 1/65535 of the video size, positive = right/down.
    "gesture": [
        {
            "name": "scroll began",
            "body": gesture(0, 0, 32768, 16384, 0, 0).hex(),
            "expect": gesture_fields(0, 0, 32768, 16384, 0, 0),
            "canonical": True,
        },
        {
            "name": "scroll changed upward and left",
            "body": gesture(0, 1, 32768, 16384, -120, -655).hex(),
            "expect": gesture_fields(0, 1, 32768, 16384, -120, -655),
            "canonical": True,
        },
        {
            "name": "momentum",
            "body": gesture(0, 3, 100, 200, 0, 300).hex(),
            "expect": gesture_fields(0, 3, 100, 200, 0, 300),
            "canonical": True,
        },
        {
            "name": "secondary click",
            "body": gesture(1, 0, 65535, 0, 0, 0).hex(),
            "expect": gesture_fields(1, 0, 65535, 0, 0, 0),
            "canonical": True,
        },
        {
            "name": "unknown trailing bytes are ignored",
            "body": gesture(0, 2, 1, 2, 3, 4, tail=b"\xff").hex(),
            "expect": gesture_fields(0, 2, 1, 2, 3, 4),
        },
        {"name": "9 bytes is rejected", "body": gesture(0, 1, 1, 2, 3, 4)[:9].hex(), "expect": None},
        {"name": "unknown kind is rejected", "body": gesture(7, 0, 1, 2, 3, 4).hex(), "expect": None},
        {"name": "unknown phase is rejected", "body": gesture(0, 9, 1, 2, 3, 4).hex(), "expect": None},
    ],
    # Parsed by the hosts. Tilt is the raw signed byte (-127..127).
    "touch": [
        {"name": "pen move with tilt", "body": TOUCH_BODY.hex(), "expect": TOUCH},
        {
            "name": "8-byte touch has zero tilt",
            "body": TOUCH_BODY[:8].hex(),
            "expect": TOUCH | {"tiltX": 0, "tiltY": 0},
        },
        {"name": "unknown trailing bytes are ignored", "body": (TOUCH_BODY + b"\xff").hex(), "expect": TOUCH},
        {"name": "7 bytes is rejected", "body": TOUCH_BODY[:7].hex(), "expect": None},
        {"name": "action 4 is rejected", "body": (b"\x04" + TOUCH_BODY[1:]).hex(), "expect": None},
        {"name": "tool 3 is rejected", "body": (TOUCH_BODY[:1] + b"\x03" + TOUCH_BODY[2:]).hex(), "expect": None},
    ],
}

out = Path(__file__).with_name("v1.json")
out.write_text(json.dumps(vectors, indent=2) + "\n")
print(f"wrote {out}")
