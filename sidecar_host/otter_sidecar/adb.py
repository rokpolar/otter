import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from .i18n import _


class SetupRequired(RuntimeError):
    """Do not repeatedly retry a missing dependency or denied permission."""


def executable(name):
    override = os.environ.get("OTTER_" + name.upper())
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path.resolve())
        raise SetupRequired(_("Check the path to the {name} executable.").format(name=name))
    path = shutil.which(name)
    if path:
        return path
    if name == "adb":
        for root in (
            os.environ.get("ANDROID_HOME"),
            os.environ.get("ANDROID_SDK_ROOT"),
            str(Path.home() / "AppData/Local/Android/Sdk"),
        ):
            if root:
                path = Path(root) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
                if path.is_file():
                    return str(path)
    raise SetupRequired(_("{name} is required. See the setup guide.").format(name=name))


def run(args, timeout=8):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def is_usb(row):
    """True for an `adb devices -l` row attached over USB.

    adb names the USB port (`usb:1-2`) on macOS and Linux, so it is required there. Windows adb
    leaves it out, so there the serial decides: wireless debugging shows `ip:port` or an mDNS
    name such as `adb-XYZ._adb-tls-connect._tcp`.
    """
    serial = row[0]
    if ":" in serial or "._" in serial or serial.startswith("emulator-"):
        return False
    return sys.platform == "win32" or any(field.startswith("usb:") for field in row[2:])


class AdbConnection:
    def __init__(self, serial=""):
        self.adb = executable("adb")
        self.serial = serial
        self.port = None
        self.sock = None

    def connect(self, stop, emit):
        while not stop.is_set():
            result = run([self.adb, "devices", "-l"])
            rows = [
                line.split()
                for line in result.stdout.splitlines()[1:]
                if len(line.split()) >= 2 and not line.startswith("*")
            ]
            # Only a tablet on the USB cable shares the screen: never wireless debugging,
            # a network adb target or an emulator.
            rows = [row for row in rows if is_usb(row)]
            if self.serial:
                rows = [row for row in rows if row[0] == self.serial]
            devices = [row[0] for row in rows if row[1] == "device"]
            if len(devices) > 1:
                raise SetupRequired(
                    _(
                        "More than one Android device is connected. Connect only the tablet you want to use."
                    )
                )
            if not devices:
                detail = (
                    _("Unlock the tablet and allow USB debugging.")
                    if any(r[1] == "unauthorized" for r in rows)
                    else _("Connect the USB cable and open Otter's sidecar screen on Android.")
                )
                emit("waiting", detail)
                stop.wait(1)
                continue
            self.serial = devices[0]
            port = run(
                [self.adb, "-s", self.serial, "forward", "tcp:0", "tcp:27183"]
            ).stdout.strip()
            if not port.isdigit() or not 1 <= int(port) <= 65535:
                raise RuntimeError(_("Couldn't read the port ADB assigned."))
            self.port = int(port)
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock.settimeout(0.5)
                return self.sock
            except OSError:
                self.close()
                emit("waiting", _("Open Otter's sidecar screen on the tablet."))
                stop.wait(1)
        raise InterruptedError()

    def interrupt(self):
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.interrupt()
        if self.sock:
            self.sock.close()
            self.sock = None
        if self.port:
            try:
                run(
                    [self.adb, "-s", self.serial, "forward", "--remove", f"tcp:{self.port}"],
                    timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            self.port = None
