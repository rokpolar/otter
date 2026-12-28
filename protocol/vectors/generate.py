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
                wifi_pairing=False, camera=False, mic=False):
    return {
        "os": os_id,
        "extended": extended,
        "input": input,
        "pressure": pressure,
        "tilt": tilt,
        "gestures": gestures,
        "wifiPairing": wifi_pairing,
        "camera": camera,
        "mic": mic,
    }


def gesture(kind, phase, x, y, dx, dy, tail=b""):
    return struct.pack("<BBHHhh", kind, phase, x, y, dx, dy) + tail


def gesture_fields(kind, phase, x, y, dx, dy):
    return {"kind": kind, "phase": phase, "x": x, "y": y, "dx": dx, "dy": dy}


CAMERA_SPS, CAMERA_PPS = bytes.fromhex("6742c01f"), bytes.fromhex("68ce3c80")


def camera_start(stream=1, codec=0, facing=0, fps=30, width=1280, height=720, version=1,
                 sps=CAMERA_SPS, pps=CAMERA_PPS, tail=b""):
    head = struct.pack("<HBBBBHH", version, stream, codec, facing, fps, width, height)
    return head + struct.pack("<H", len(sps)) + sps + struct.pack("<H", len(pps)) + pps + tail


def camera_start_fields(stream=1, facing=0, fps=30, width=1280, height=720):
    return {"streamId": stream, "facing": facing, "fps": fps, "width": width, "height": height,
            "sps": CAMERA_SPS.hex(), "pps": CAMERA_PPS.hex()}


def camera_frame(nals, stream=1, flags=1, pts=123456, count=None, tail=b""):
    body = struct.pack("<BBQH", stream, flags, pts, len(nals) if count is None else count)
    return body + b"".join(struct.pack("<I", len(n)) + n for n in nals) + tail


def case(name, body, expect, canonical=False):
    result = {"name": name, "body": body.hex(), "expect": expect}
    return result | ({"canonical": True} if canonical else {})


P_SLICE = bytes.fromhex("419a")


def mic_start(stream=1, codec=0, channels=1, rate=48000, samples=960, version=1, tail=b""):
    return struct.pack("<HBBBIH", version, stream, codec, channels, rate, samples) + tail


def mic_start_fields(stream=1, channels=1, rate=48000, samples=960):
    return {"streamId": stream, "channels": channels, "sampleRate": rate, "frameSamples": samples}


# 5 ms at 8 kHz, the shortest packet a stream can have.
PCM = struct.pack("<40h", *(700 * (n % 8) - 2400 for n in range(40)))


def mic_data(payload=PCM, stream=1, flags=0, pts=123456):
    return struct.pack("<BBQ", stream, flags, pts) + payload


def mic_data_fields(payload=PCM, stream=1, discontinuity=False, pts=123456):
    return {"streamId": stream, "discontinuity": discontinuity, "pts": pts, "payload": payload.hex()}


def mic_data_case(name, body, expect, payload_bytes=len(PCM), canonical=False):
    """A receiver knows from START how much sound each packet has: frameSamples * channels * 2."""
    return case(name, body, expect, canonical) | {"payloadBytes": payload_bytes}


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
        {
            "name": "length 0xFFFFFFFF is rejected, not read as -1",
            "stream": struct.pack("<I", 0xFFFF_FFFF).hex(),
            "expect": [],
            "end": "reject",
        },
        {
            "name": "length with only the top bit set is rejected",
            "stream": struct.pack("<IB", 0x8000_0000, 4).hex(),
            "expect": [],
            "end": "reject",
        },
        {
            "name": "a good packet is delivered before a hostile length",
            "stream": (packet(4, b"\x09") + struct.pack("<I", MAX_PACKET + 1)).hex(),
            "expect": [{"type": 4, "bodyLength": 1}],
            "end": "reject",
        },
        {"name": "stream ends inside the length", "stream": "050000", "expect": [], "end": "eof"},
        {"name": "stream ends before the type", "stream": "05000000", "expect": [], "end": "eof"},
    ],
    # Parsed by the hosts. "canonical" bodies are what the tablet serializes.
    "hello": [
        hello_case("empty hello is rejected", b"", None),
        hello_case("width with the top bit set is rejected", hello(width=0x8000_0001), None),
        hello_case("largest u32 dimensions are rejected", hello(width=0xFFFF_FFFF, height=0xFFFF_FFFF), None),
        hello_case("lowest fps and bitrate accepted", hello(fps=15, bitrate=2), hello_fields(fps=15, bitrate=2)),
        hello_case("highest fps and bitrate accepted", hello(fps=120, bitrate=100),
                   hello_fields(fps=120, bitrate=100)),
        hello_case("fps and bitrate just past the range use the defaults", hello(fps=14, bitrate=101),
                   hello_fields(fps=60, bitrate=18)),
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
        {"name": "empty body is rejected", "body": "", "expect": None},
        {
            "name": "sps length of 65535 past the body is rejected",
            "body": (b"\xff\xff" + SPS + PPS).hex(),
            "expect": None,
        },
        {"name": "pps length past the body is rejected", "body": config()[:-1].hex(), "expect": None},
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
        {"name": "NAL count of 65535 is rejected", "body": frame([IDR], count=0xFFFF).hex(), "expect": None},
        {
            "name": "NAL length 0xFFFFFFFF is rejected",
            "body": (frame([], count=1) + b"\xff" * 4 + IDR).hex(),
            "expect": None,
        },
        {
            "name": "NAL length with only the top bit set is rejected",
            "body": (frame([], count=1) + struct.pack("<I", 0x8000_0000) + IDR).hex(),
            "expect": None,
        },
        {"name": "empty body is rejected", "body": "", "expect": None},
    ],
    # Parsed by the tablet. "canonical" bodies are what the hosts serialize.
    # os: 1 macOS, 2 Windows, 3 Linux. flags: 1 extended, 2 input, 4 pressure, 8 tilt, 16 gestures,
    # 32 USB-assisted Wi-Fi pairing (docs/WIFI-PROTOCOL.md), 64 tablet camera, 128 tablet microphone.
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
            "expect": caps_fields(0, extended=True, wifi_pairing=True, camera=True, mic=True),
        },
        {
            "name": "Linux that takes the tablet camera",
            "body": caps(3, 0b1010011).hex(),
            "expect": caps_fields(3, extended=True, input=True, gestures=True, camera=True),
            "canonical": True,
        },
        {
            "name": "the microphone bit is separate from the camera bit",
            "body": caps(3, 0b10000000).hex(),
            "expect": caps_fields(3, mic=True),
            "canonical": True,
        },
        {
            "name": "bits above the microphone bit are ignored",
            "body": caps(2, 0xFFFF_FF00).hex(),
            "expect": caps_fields(2),
        },
        {"name": "6 bytes is rejected", "body": caps(1, 1)[:6].hex(), "expect": None},
        {"name": "empty caps is rejected", "body": "", "expect": None},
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
        {
            "name": "largest movement in both directions",
            "body": gesture(0, 1, 0, 65535, -32768, 32767).hex(),
            "expect": gesture_fields(0, 1, 0, 65535, -32768, 32767),
            "canonical": True,
        },
        {"name": "empty gesture is rejected", "body": "", "expect": None},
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
        {"name": "9-byte touch without the second tilt has zero tilt", "body": TOUCH_BODY[:9].hex(),
         "expect": TOUCH | {"tiltX": 0, "tiltY": 0}},
        {"name": "empty touch is rejected", "body": "", "expect": None},
        {"name": "action 255 is rejected", "body": (b"\xff" + TOUCH_BODY[1:]).hex(), "expect": None},
        {"name": "7 bytes is rejected", "body": TOUCH_BODY[:7].hex(), "expect": None},
        {"name": "action 4 is rejected", "body": (b"\x04" + TOUCH_BODY[1:]).hex(), "expect": None},
        {"name": "tool 3 is rejected", "body": (TOUCH_BODY[:1] + b"\x03" + TOUCH_BODY[2:]).hex(), "expect": None},
    ],
    # 0x20-0x22 are parsed by a host that set the camera bit; "canonical" bodies are what the tablet
    # serializes. A rejected body ends only the camera stream, never the display session.
    # facing: 0 front, 1 back, 2 external. codec: 0 H.264.
    "cameraStart": [
        case("front camera, 720p at 30 fps", camera_start(), camera_start_fields(), canonical=True),
        case("back camera at the largest size", camera_start(255, facing=1, width=1920, height=1080),
             camera_start_fields(255, facing=1, width=1920, height=1080), canonical=True),
        case("external camera at 15 fps", camera_start(2, facing=2, fps=15, width=640, height=480),
             camera_start_fields(2, facing=2, fps=15, width=640, height=480), canonical=True),
        case("unknown trailing bytes are ignored", camera_start(tail=b"\xff"), camera_start_fields()),
        case("version 2 is rejected", camera_start(version=2), None),
        case("unknown codec is rejected", camera_start(codec=1), None),
        case("unknown facing is rejected", camera_start(facing=3), None),
        case("0 fps is rejected", camera_start(fps=0), None),
        case("31 fps is rejected", camera_start(fps=31), None),
        case("width above 1920 is rejected", camera_start(width=1922), None),
        case("height above 1080 is rejected", camera_start(height=1082), None),
        case("zero width is rejected", camera_start(width=0), None),
        case("odd height is rejected", camera_start(height=719), None),
        case("empty sps is rejected", camera_start(sps=b""), None),
        case("a NAL that is not an sps is rejected", camera_start(sps=CAMERA_PPS), None),
        case("pps length past the body is rejected", camera_start()[:-1], None),
        case("sps length of 65535 is rejected", camera_start()[:10] + b"\xff\xff" + CAMERA_SPS, None),
        case("body shorter than the header is rejected", camera_start()[:9], None),
    ],
    # flags: 1 IDR, which must match the NALs. Other flag bits are reserved and ignored.
    "cameraFrame": [
        case("IDR frame", camera_frame([IDR]),
             {"streamId": 1, "idr": True, "pts": 123456, "nals": [IDR.hex()]}, canonical=True),
        case("dependent frame with two NALs", camera_frame([P_SLICE, SEI], 255, 0, 2**40),
             {"streamId": 255, "idr": False, "pts": 2**40, "nals": [P_SLICE.hex(), SEI.hex()]},
             canonical=True),
        case("reserved flag bits are ignored", camera_frame([IDR], flags=0xFF),
             {"streamId": 1, "idr": True, "pts": 123456, "nals": [IDR.hex()]}),
        case("body shorter than the header is rejected", camera_frame([])[:11], None),
        case("zero NAL count is rejected", camera_frame([]), None),
        case("empty NAL is rejected", camera_frame([b""]), None),
        case("NAL longer than the body is rejected", camera_frame([IDR])[:-1], None),
        case("NAL count above the body is rejected", camera_frame([IDR], count=2), None),
        case("trailing bytes are rejected", camera_frame([IDR], tail=b"\x00"), None),
        case("NAL count of 65535 is rejected", camera_frame([IDR], count=0xFFFF), None),
        case("NAL length 0xFFFFFFFF is rejected", camera_frame([], count=1) + b"\xff" * 4 + IDR, None),
        case("IDR flag without an IDR NAL is rejected", camera_frame([P_SLICE]), None),
        case("IDR NAL without the flag is rejected", camera_frame([IDR], flags=0), None),
    ],
    # reason: 0 user, 1 permission, 2 another app took the camera, 3 heat, 4 error.
    "cameraStop": [
        case("stopped by the user", struct.pack("<BB", 1, 0), {"streamId": 1, "reason": 0}, canonical=True),
        case("stopped by heat", struct.pack("<BB", 255, 3), {"streamId": 255, "reason": 3}, canonical=True),
        case("an unknown reason still stops, as an error", struct.pack("<BB", 1, 9),
             {"streamId": 1, "reason": 4}),
        case("unknown trailing bytes are ignored", struct.pack("<BB", 1, 2) + b"\xff",
             {"streamId": 1, "reason": 2}),
        case("1 byte is rejected", b"\x01", None),
    ],
    # Parsed by the tablet; "canonical" bodies are what the hosts serialize.
    # kind: 0 ready, 1 failed, 2 request IDR, 3 bitrate cap in kbps.
    "cameraControl": [
        case("ready", struct.pack("<BBI", 1, 0, 0), {"streamId": 1, "kind": 0, "value": 0}, canonical=True),
        case("failed", struct.pack("<BBI", 1, 1, 2), {"streamId": 1, "kind": 1, "value": 2}, canonical=True),
        case("IDR request", struct.pack("<BBI", 255, 2, 0), {"streamId": 255, "kind": 2, "value": 0},
             canonical=True),
        case("bitrate cap", struct.pack("<BBI", 1, 3, 1500), {"streamId": 1, "kind": 3, "value": 1500},
             canonical=True),
        case("unknown trailing bytes are ignored", struct.pack("<BBI", 1, 0, 0) + b"\xff",
             {"streamId": 1, "kind": 0, "value": 0}),
        case("unknown kind is ignored", struct.pack("<BBI", 1, 4, 0), None),
        case("5 bytes is rejected", struct.pack("<BBI", 1, 0, 0)[:5], None),
    ],
    # 0x24-0x26 are parsed by a host that set the microphone bit; "canonical" bodies are what the
    # tablet serializes. A rejected body ends only the microphone stream.
    # codec: 0 PCM S16LE, 1 Opus (reserved, so rejected).
    "micStart": [
        case("48 kHz mono in 20 ms packets", mic_start(), mic_start_fields(), canonical=True),
        case("stereo in the longest packets", mic_start(255, channels=2, samples=2880),
             mic_start_fields(255, channels=2, samples=2880), canonical=True),
        case("8 kHz in the shortest packets", mic_start(2, rate=8000, samples=40),
             mic_start_fields(2, rate=8000, samples=40), canonical=True),
        case("unknown trailing bytes are ignored", mic_start(tail=b"\xff"), mic_start_fields()),
        case("version 2 is rejected", mic_start(version=2), None),
        case("Opus is rejected", mic_start(codec=1), None),
        case("no channels is rejected", mic_start(channels=0), None),
        case("3 channels is rejected", mic_start(channels=3), None),
        case("a sample rate above 48 kHz is rejected", mic_start(rate=48001), None),
        case("a sample rate below 8 kHz is rejected", mic_start(rate=7999), None),
        case("packets under 5 ms are rejected", mic_start(samples=239), None),
        case("packets over 60 ms are rejected", mic_start(samples=2881), None),
        case("10 bytes is rejected", mic_start()[:10], None),
    ],
    # flags: 1 sound is missing before this packet. Other flag bits are reserved and ignored.
    "micData": [
        mic_data_case("sound", mic_data(), mic_data_fields(), canonical=True),
        mic_data_case("sound after a gap", mic_data(stream=255, flags=1, pts=2**40),
                      mic_data_fields(stream=255, discontinuity=True, pts=2**40), canonical=True),
        mic_data_case("reserved flag bits are ignored", mic_data(flags=0xFE), mic_data_fields()),
        mic_data_case("a payload that is too short is rejected", mic_data()[:-1], None),
        mic_data_case("a payload that is too long is rejected", mic_data() + b"\x00", None),
        mic_data_case("no payload is rejected", mic_data(b""), None),
        mic_data_case("body shorter than the header is rejected", mic_data()[:9], None),
    ],
    # reason: as in cameraStop.
    "micStop": [
        case("stopped by the user", struct.pack("<BB", 1, 0), {"streamId": 1, "reason": 0}, canonical=True),
        case("another app took the microphone", struct.pack("<BB", 255, 2),
             {"streamId": 255, "reason": 2}, canonical=True),
        case("an unknown reason still stops, as an error", struct.pack("<BB", 1, 9),
             {"streamId": 1, "reason": 4}),
        case("unknown trailing bytes are ignored", struct.pack("<BB", 1, 1) + b"\xff",
             {"streamId": 1, "reason": 1}),
        case("1 byte is rejected", b"\x01", None),
    ],
    # Parsed by the tablet; "canonical" bodies are what the hosts serialize. kind: 0 ready, 1 failed.
    "micControl": [
        case("ready", struct.pack("<BBI", 1, 0, 0), {"streamId": 1, "kind": 0, "value": 0}, canonical=True),
        case("failed", struct.pack("<BBI", 255, 1, 2), {"streamId": 255, "kind": 1, "value": 2},
             canonical=True),
        case("unknown trailing bytes are ignored", struct.pack("<BBI", 1, 0, 0) + b"\xff",
             {"streamId": 1, "kind": 0, "value": 0}),
        case("unknown kind is ignored", struct.pack("<BBI", 1, 2, 0), None),
        case("5 bytes is rejected", struct.pack("<BBI", 1, 0, 0)[:5], None),
    ],
}

out = Path(__file__).with_name("v1.json")
out.write_text(json.dumps(vectors, indent=2) + "\n")
print(f"wrote {out}")
