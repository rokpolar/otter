#!/usr/bin/env python3
"""C0: does a virtual camera from Otter show up in meeting apps on this Ubuntu PC?

Needs no tablet and installs nothing. It prints what matters about the kernel, Secure Boot and the
v4l2loopback module, then sends a moving 720p test picture through the code the host uses for the
tablet: H.264 -> decoder -> YUY2 -> v4l2loopback. While it runs, open each app and look for the
picture. The output is Markdown, for docs/SIDECAR-TEST.md.

On a PC with Secure Boot on (Ubuntu 24.04 and 26.04, stock kernel, no DKMS build):

  1. python3 scripts/bench/check_ubuntu_camera.py --report
  2. If it finds no usable device, load the module. This asks for an administrator password:
       pkexec "$PWD/linux/scripts/prepare-camera.sh"
  3. python3 scripts/bench/check_ubuntu_camera.py --seconds 300
     and in the meantime pick "Otter Camera" in Chrome, Firefox (snap), Zoom, Discord and OBS,
     with their default settings. Browsers: any page that shows a webcam test.
  4. Repeat 3 after starting and stopping OBS's own virtual camera.

Needs python3-gi and the GStreamer packages from linux/otter/packages.py.
Exit codes: 0 the picture was sent, 1 it could not be, 2 (--report) no usable device yet.
"""

import argparse
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sidecar_host"))

from otter_sidecar.backends import v4l2  # noqa: E402
from otter_sidecar.domain.model import Video  # noqa: E402
from otter_sidecar.domain.ports import CameraSinkError  # noqa: E402
from otter_sidecar.protocol.camera import CameraStart  # noqa: E402

WIDTH, HEIGHT, FPS = 1280, 720, 30
APPS = ("Chrome", "Firefox (snap)", "Zoom", "Discord", "OBS (V4L2 input)")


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


def environment(Gst, decoder):
    module = ask("modinfo", "-F", "filename", "v4l2loopback")
    signer = ask("modinfo", "-F", "signer", "v4l2loopback")
    # Ubuntu ships its own signed build under ubuntu/dkms/.
    local = "/updates/" in module or ("/dkms/" in module and "/ubuntu/dkms/" not in module)
    if local and "Canonical" not in signer:
        origin = "built on this PC (DKMS): remove it, C0 is about Ubuntu's own module"
    else:
        origin = signer or "no signature found"
    options = Path("/sys/module/v4l2loopback/parameters/exclusive_caps")
    try:
        exclusive = options.read_text().strip()
    except OSError:
        exclusive = "module not loaded"
    return [
        ("System", os_name()),
        ("Kernel", platform.release()),
        ("Session", os.environ.get("XDG_SESSION_TYPE", "?")),
        ("Secure Boot", ask("mokutil", "--sb-state") or "unknown (mokutil missing)"),
        (
            "v4l2loopback",
            module or "not in this kernel: install linux-modules-v4l2loopback-generic*",
        ),
        ("Module version", ask("modinfo", "-F", "version", "v4l2loopback") or "?"),
        ("Module signer", origin if module else "?"),
        ("exclusive_caps", exclusive),
        ("GStreamer", Gst.version_string() if Gst else "missing"),
        ("H.264 decoder", decoder or "missing"),
    ]


def report_devices():
    devices = [device for device in map(v4l2.query_device, v4l2.video_paths()) if device]
    print("\n| Loopback device | Name | Usable now |\n| --- | --- | --- |")
    for device in devices:
        print(f"| {device.path} | {device.label} | {'yes' if device.is_free else 'no'} |")
    if not devices:
        print("| none that this user may write to | | |")
    return devices


def test_picture(stop):
    """H.264 access units of a moving picture with a running clock, paced like a camera."""
    from otter_sidecar.backends.gstreamer import GStreamerCapture

    capture = GStreamerCapture(stop)
    clock = "timeoverlay halignment=center valignment=center font-desc=Sans,48"
    if not capture.Gst.ElementFactory.find("timeoverlay"):
        clock = "identity"
    source = (
        "videotestsrc is-live=true pattern=smpte horizontal-speed=4"
        f" ! video/x-raw,width={WIDTH},height={HEIGHT},framerate={FPS}/1 ! {clock}"
    )
    try:
        yield from capture.stream(source, Video(WIDTH, HEIGHT, FPS, 3))
    finally:
        capture.interrupt()


def feed(sink, seconds):
    """Sends the picture for that long and returns (frames taken, frames refused, first picture)."""
    stop = threading.Event()
    began = time.monotonic()
    taken = refused = 0
    first = None
    try:
        for nals in test_picture(stop):
            kinds = {nal[0] & 31: nal for nal in nals}
            if not sink.pipeline:
                if not {5, 7, 8} <= kinds.keys():
                    continue
                sink.open(CameraStart(1, 0, FPS, WIDTH, HEIGHT, kinds[7], kinds[8]))
            if sink.write(tuple(nal for nal in nals if nal[0] & 31 in (1, 5, 7, 8))):
                taken += 1
            else:
                refused += 1
            if sink.poll() and first is None:
                first = time.monotonic() - began
                print(f"\nThe picture is on. Look for “{sink.label}” in: {', '.join(APPS)}")
            if time.monotonic() - began >= seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    return taken, refused, first


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", action="store_true", help="only describe this PC")
    parser.add_argument("--seconds", type=float, default=300, help="how long to show the picture")
    parser.add_argument(
        "--dry-run", action="store_true", help="decode but write to no device (checks this script)"
    )
    options = parser.parse_args()

    Gst = v4l2.load_gstreamer()
    decoder = v4l2.find_decoder(Gst) if Gst else None
    print("| Check | Result |\n| --- | --- |")
    for name, value in environment(Gst, decoder):
        print(f"| {name} | {value} |")
    report_devices()

    if options.dry_run:
        nowhere = v4l2.VideoDevice("none", v4l2.LOOPBACK_DRIVER, "dry run", v4l2.CAP_VIDEO_OUTPUT)
        sink = v4l2.V4l2CameraSink(
            Gst, decoder, nowhere, lambda: nowhere, lambda _path: "fakesink sync=false"
        )
    else:
        sink = v4l2.V4l2CameraSink.available()
    if options.report:
        return 0 if sink else 2
    if not sink:
        print("\nNo virtual camera to write to. See step 2 at the top of this script.")
        return 1

    try:
        taken, refused, first = feed(sink, options.seconds)
    except CameraSinkError as error:
        print(f"\nFailed: {error} ({error.failure.name})")
        return 1
    finally:
        began = time.monotonic()
        sink.close()
        closing = time.monotonic() - began
    device = None if options.dry_run else v4l2.query_device(sink.device.path)
    freed = "not checked" if options.dry_run else "yes" if device and device.is_free else "no"
    print("\n| Result | |\n| --- | --- |")
    print(f"| First picture | {f'{first:.2f} s' if first is not None else 'never'} |")
    print(f"| Frames sent / refused | {taken} / {refused} |")
    print(f"| Let go of the device in | {closing * 1000:.0f} ms |")
    print(f"| Free again afterwards | {freed} |")
    print("\n| App | Listed | Picture shown | Notes |\n| --- | --- | --- | --- |")
    for app in APPS:
        print(f"| {app} | | | |")
    return 0 if first is not None else 1


if __name__ == "__main__":
    sys.exit(main())
