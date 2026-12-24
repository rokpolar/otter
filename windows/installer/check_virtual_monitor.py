"""Checks a fresh driver installation: the monitor is off, an Extend session turns it on and
captures it, and it goes off again. Run with the installed Python (windows.yml); no tablet needed.
"""

import sys
import threading
import time
from pathlib import Path

from otter_sidecar.backends import virtual_monitor, windows
from otter_sidecar.backends.win32 import DISPLAY_ATTACHED, load_user32
from otter_sidecar.domain.model import Options, Video


def main() -> None:
    displays = virtual_monitor.DisplayList()
    displays.user = load_user32()

    def is_on() -> bool:
        found = [d for d in displays._devices() if d.description == virtual_monitor.BUNDLED_DRIVER]
        for device in displays._devices():
            print(f"  {device.name} {device.description} flags={device.flags:#x}")
        if len(found) != 1:
            raise SystemExit(f"Expected one virtual monitor, found {len(found)}")
        return bool(found[0].flags & DISPLAY_ATTACHED)

    if is_on():
        raise SystemExit("Setup left the virtual monitor on")

    windows.executable = lambda name: str(Path(sys.executable).parents[1] / name / f"{name}.exe")
    stop = threading.Event()
    backend = windows.WindowsBackend(
        Options(mode="extend"), Video(1920, 1200, 30, 8), stop, lambda *_args, **_values: None
    )
    try:
        backend.prepare()
        if not is_on():
            raise SystemExit("The virtual monitor did not turn on")
        started = time.monotonic()
        frames = backend.frames()
        for _count in range(10):
            if not next(frames):
                raise SystemExit("Empty frame")
        print(f"10 frames in {time.monotonic() - started:.1f} s from {backend.rect}")
    finally:
        stop.set()
        backend.close()
        virtual_monitor.VIRTUAL_MONITOR.turn_off()
    time.sleep(1)
    if is_on():
        raise SystemExit("The virtual monitor stayed on")
    print("Virtual monitor OK")


if __name__ == "__main__":
    main()
