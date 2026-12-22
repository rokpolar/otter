#!/usr/bin/env python3
"""M0: does a virtual microphone from Otter show up and sound right in meeting apps on this PC?

Needs no tablet and no administrator, and installs nothing. It prints what matters about PipeWire,
then plays a gentle test tone through the code the host uses for the tablet's microphone:
PCM -> jitter buffer -> PipeWire source. The tone rises and falls once a second and pauses briefly,
so a stall, a click or a wrong speed is easy to hear. While it runs, open each app and look for the
microphone. The output is Markdown, for docs/SIDECAR-TEST.md.

On Ubuntu 24.04 and 26.04, with headphones on:

  1. python3 scripts/bench/check_ubuntu_mic.py --report
  2. python3 scripts/bench/check_ubuntu_mic.py --seconds 300
     and in the meantime pick "Otter Microphone" in Chrome, Firefox (snap), Zoom, Discord and OBS,
     with their default settings. Browsers: any page that records a microphone test.
     Many apps remove steady tones as noise: turn noise suppression off if the tone fades out.
  3. Once with --seconds 1800, recording in one app: no gaps, no growing delay.
  4. After it ends, "Otter Microphone" has to be gone from every app's list.

Needs python3-gi and the GStreamer packages from linux/otter/packages.py.
Exit codes: 0 the tone was played and the microphone is gone again, 1 not, 2 (--report) not usable.
"""

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import time
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sidecar_host"))

from otter_sidecar.backends import pipewire  # noqa: E402
from otter_sidecar.backends.gstreamer import load_gstreamer  # noqa: E402
from otter_sidecar.domain.ports import MicSinkError  # noqa: E402
from otter_sidecar.protocol.mic import MicStart  # noqa: E402

RATE, SAMPLES = 48000, 960  # What the tablet sends: 20 ms, mono.
PITCH = 440
LOUDEST = 0.1  # -20 dB below full scale.
APPS = ("Chrome", "Firefox (snap)", "Zoom", "Discord", "OBS (Audio Input Capture)")


def ask(*command):
    """First line of a command's output, or "" when it isn't there or fails."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = result.stdout.strip().splitlines()
    return lines[0].strip() if result.returncode == 0 and lines else ""


def os_name(path="/etc/os-release"):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return platform.platform()
    fields = dict(line.split("=", 1) for line in lines if "=" in line)
    return fields.get("PRETTY_NAME", "").strip('"') or platform.platform()


def package(name):
    return ask("dpkg-query", "-W", "-f", "${Version}", name) or "missing"


def environment(Gst):
    daemon = pipewire.connect_daemon()
    if daemon:
        daemon.close()
    missing = [name for name in pipewire.ELEMENTS if not Gst or not Gst.ElementFactory.find(name)]
    return [
        ("System", os_name()),
        ("Kernel", platform.release()),
        ("Session", os.environ.get("XDG_SESSION_TYPE", "?")),
        ("PipeWire", package("pipewire")),
        ("WirePlumber", package("wireplumber")),
        ("PulseAudio apps", package("pipewire-pulse")),
        ("PipeWire running", "yes" if daemon else "no: the microphone can't be made"),
        ("GStreamer", Gst.version_string() if Gst else "missing"),
        ("GStreamer elements", f"missing: {', '.join(missing)}" if missing else "all there"),
    ]


def is_listed():
    """Whether apps can see the microphone, or None when there is no pw-dump to ask."""
    try:
        dump = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=10)
        nodes = [(item.get("info") or {}).get("props") or {} for item in json.loads(dump.stdout)]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return any(node.get("node.name") == pipewire.NODE_NAME for node in nodes)


def tone(first):
    """20 ms of the test tone, starting at that sample."""
    samples = array("h")
    for number in range(first, first + SAMPLES):
        swell = max(0.0, math.sin(2 * math.pi * number / RATE))
        value = LOUDEST * swell * math.sin(2 * math.pi * PITCH * number / RATE)
        samples.append(round(32767 * value))
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


def play(sink, seconds):
    """Plays the tone for that long. Returns (packets, first sound after, listed while it ran)."""
    second = [tone(first) for first in range(0, RATE, SAMPLES)]  # It repeats exactly.
    sink.open(MicStart(1, 1, RATE, SAMPLES))
    began = time.monotonic()
    packets, first, listed = 0, None, None
    try:
        while (now := time.monotonic() - began) < seconds:
            if now >= packets * SAMPLES / RATE:
                sink.write(second[packets % len(second)], False)
                packets += 1
            if sink.poll() and first is None:
                first = time.monotonic() - began
                print(f"\nThe tone is on. Look for “{sink.label}” in: {', '.join(APPS)}")
                sys.stdout.flush()
            if first is not None and listed is None and now > first + 0.5:
                listed = is_listed()
            time.sleep(0.004)
    except KeyboardInterrupt:
        pass
    return packets, first, listed


def answer(value):
    return "not checked" if value is None else "yes" if value else "no"


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", action="store_true", help="only describe this PC")
    parser.add_argument("--seconds", type=float, default=300, help="how long to play the tone")
    parser.add_argument(
        "--dry-run", action="store_true", help="play into nothing (checks this script)"
    )
    options = parser.parse_args()

    Gst = load_gstreamer()
    print("| Check | Result |\n| --- | --- |")
    for name, value in environment(Gst):
        print(f"| {name} | {value} |")

    sink = pipewire.PipeWireMicSink.available()
    if options.report:
        return 0 if sink else 2
    if options.dry_run and Gst:
        import socket

        ends = socket.socketpair()
        ends[0].setblocking(False)
        sink = pipewire.PipeWireMicSink(Gst, "fakesink name=out sync=true", lambda: ends[0])
    if not sink:
        print("\nPipeWire can't make a virtual microphone here. See the table above.")
        return 1

    try:
        packets, first, listed = play(sink, options.seconds)
    except MicSinkError as error:
        print(f"\nFailed: {error} ({error.failure.name})")
        return 1
    finally:
        began = time.monotonic()
        sink.close()
        closing = time.monotonic() - began
    time.sleep(0.2)
    left = None if options.dry_run else is_listed()
    print("\n| Result | |\n| --- | --- |")
    print(f"| First sound | {f'{first:.2f} s' if first is not None else 'never'} |")
    print(f"| Packets played | {packets} |")
    print(f"| Listed while it ran | {answer(None if options.dry_run else listed)} |")
    print(f"| Closed in | {closing * 1000:.0f} ms |")
    print(f"| Still listed afterwards | {answer(left)} |")
    print("\n| App | Listed | Tone heard, no clicks | Gone afterwards | Notes |")
    print("| --- | --- | --- | --- | --- |")
    for app in APPS:
        print(f"| {app} | | | | |")
    return 0 if first is not None and not left else 1


if __name__ == "__main__":
    sys.exit(main())
