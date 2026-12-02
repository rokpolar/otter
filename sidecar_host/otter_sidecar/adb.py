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


def run(args, timeout=8, check=True):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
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


PACKAGE = "com.rokpolar.otter"
TABLET_PORT = 27183
# One shell call: Otter's Linux uids, then every TCP socket with the uid that owns it.
RECEIVER_QUERY = f"pm list packages -U {PACKAGE}; cat /proc/net/tcp /proc/net/tcp6"


LISTEN, ESTABLISHED = "0A", "01"


def receiver(listing, state=LISTEN):
    """Who owns the tablet's Otter port sockets in `state`, from the output of RECEIVER_QUERY.

    With LISTEN: who will accept the next connection. With ESTABLISHED: who accepted the
    connections already open, so the live session is checked, not just an earlier moment.
    The kernel records each socket's owner, so no app can claim another app's uid.

    Returns "otter" when every such socket belongs to the installed Otter app, "other" when any
    belongs to another app, and None when there is none. ADB approval vouches for the tablet;
    this vouches for the app that receives the screen and sends input.
    """
    otter = set()
    listeners = set()
    for line in listing.splitlines():
        fields = line.split()
        if fields and fields[0] == f"package:{PACKAGE}":
            for field in fields[1:]:
                if field.startswith("uid:"):
                    otter.update(field[4:].split(","))
        # sl local_address rem_address st ... uid
        elif len(fields) > 7 and ":" in fields[1] and fields[3] == state:
            if int(fields[1].rsplit(":", 1)[1], 16) == TABLET_PORT:
                listeners.add(fields[7])
    if not listeners:
        return None
    return "otter" if listeners <= otter else "other"


def stale_forwards(listing, serial):
    """Computer ports still forwarded to this tablet's Otter port, from `adb forward --list`.
    A host that was killed or crashed never removed its forward, and only one session can use
    the tablet, so these are left over and are removed before a new one is made."""
    ports = []
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0] == serial and fields[2] == "tcp:27183":
            local = fields[1].removeprefix("tcp:")
            if fields[1].startswith("tcp:") and local.isdigit():
                ports.append(int(local))
    return ports


class AdbConnection:
    def __init__(self, serial=""):
        self.adb = executable("adb")
        # What the user chose (empty: any one USB tablet) versus the device this attempt uses.
        # Keeping them apart lets automatic selection move on when the tablet is swapped.
        self.requested = serial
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
            if self.requested:
                rows = [row for row in rows if row[0] == self.requested]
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
                    else _(
                        "Connect the USB cable, turn on USB debugging on the tablet, then open Otter's sidecar screen."
                    )
                )
                emit("waiting", detail)
                stop.wait(1)
                continue
            self.serial = devices[0]
            owner = receiver(
                run([self.adb, "-s", self.serial, "shell", RECEIVER_QUERY], check=False).stdout
            )
            if owner != "otter":
                emit(
                    "waiting",
                    _("Open Otter's sidecar screen on the tablet.")
                    if owner is None
                    else _(
                        "Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen."
                    ),
                )
                stop.wait(1)
                continue
            listing = run([self.adb, "-s", self.serial, "forward", "--list"], check=False).stdout
            for stale in stale_forwards(listing, self.serial):
                run(
                    [self.adb, "-s", self.serial, "forward", "--remove", f"tcp:{stale}"],
                    check=False,
                )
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

    def verify(self):
        """Checks that the app holding this session's socket is Otter, after HELLO and before
        any screen or input. Between the listener check and the connection, Otter can close
        and another app can take the port."""
        owner = receiver(
            run([self.adb, "-s", self.serial, "shell", RECEIVER_QUERY], check=False).stdout,
            ESTABLISHED,
        )
        if owner != "otter":
            raise RuntimeError(
                _(
                    "Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen."
                )
            )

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
