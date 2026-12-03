"""ADB USB device discovery, receiver UID verification, and dynamic TCP forwarding."""

import socket
import subprocess
import sys

from ..domain.errors import SetupRequired
from ..domain.ports import TransportConnection
from ..i18n import _
from ..process import executable, run_command

PACKAGE = "com.rokpolar.otter"
TABLET_PORT = 27183
# One shell call: Otter's Linux uids, then every TCP socket with the uid that owns it.
RECEIVER_QUERY = f"pm list packages -U {PACKAGE}; cat /proc/net/tcp /proc/net/tcp6"
LISTEN, ESTABLISHED = "0A", "01"


class AdbDeviceSelector:
    """Filters `adb devices -l` rows down to physical USB-attached Android devices."""

    @staticmethod
    def is_usb_row(row: list[str]) -> bool:
        """True for an `adb devices -l` row attached over USB.

        adb names the USB port (`usb:1-2`) on macOS and Linux, so it is required there. Windows
        adb leaves it out, so there the serial decides: wireless debugging shows `ip:port` or an
        mDNS name such as `adb-XYZ._adb-tls-connect._tcp`.
        """
        serial = row[0]
        if ":" in serial or "._" in serial or serial.startswith("emulator-"):
            return False
        return sys.platform == "win32" or any(field.startswith("usb:") for field in row[2:])

    @classmethod
    def parse_usb_rows(cls, devices_output: str, requested_serial: str = "") -> list[list[str]]:
        rows = [
            line.split()
            for line in devices_output.splitlines()[1:]
            if len(line.split()) >= 2 and not line.startswith("*")
        ]
        usb_rows = [row for row in rows if cls.is_usb_row(row)]
        if requested_serial:
            usb_rows = [row for row in usb_rows if row[0] == requested_serial]
        return usb_rows


class ReceiverVerifier:
    """Verifies that sockets on the Otter tablet port belong exclusively to the Otter app UID."""

    @staticmethod
    def owner(listing: str, state: str = LISTEN) -> str | None:
        """Who owns the tablet's Otter port sockets in `state`, from RECEIVER_QUERY output.

        Returns "otter" when every such socket belongs to the installed Otter app, "other" when
        any belongs to another app, and None when there is none.
        """
        otter_uids: set[str] = set()
        socket_uids: set[str] = set()
        for line in listing.splitlines():
            fields = line.split()
            if fields and fields[0] == f"package:{PACKAGE}":
                for field in fields[1:]:
                    if field.startswith("uid:"):
                        otter_uids.update(field[4:].split(","))
            elif len(fields) > 7 and ":" in fields[1] and fields[3] == state:
                if int(fields[1].rsplit(":", 1)[1], 16) == TABLET_PORT:
                    socket_uids.add(fields[7])
        if not socket_uids:
            return None
        return "otter" if socket_uids <= otter_uids else "other"

    @staticmethod
    def stale_forwards(listing: str, serial: str) -> list[int]:
        """Computer ports still forwarded to this tablet's Otter port (`adb forward --list`)."""
        ports: list[int] = []
        target = f"tcp:{TABLET_PORT}"
        for line in listing.splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[0] == serial and fields[2] == target:
                local = fields[1].removeprefix("tcp:")
                if fields[1].startswith("tcp:") and local.isdigit():
                    ports.append(int(local))
        return ports


def is_usb(row: list[str]) -> bool:
    return AdbDeviceSelector.is_usb_row(row)


def receiver(listing: str, state: str = LISTEN) -> str | None:
    return ReceiverVerifier.owner(listing, state)


def stale_forwards(listing: str, serial: str) -> list[int]:
    return ReceiverVerifier.stale_forwards(listing, serial)


class AdbConnection(TransportConnection):
    """Establishes and owns a verified ADB loopback port forward to one USB tablet."""

    def __init__(self, serial: str = ""):
        self.adb = executable("adb")
        # What the user chose (empty: any one USB tablet) versus the device this attempt uses.
        # Keeping them apart lets automatic selection move on when the tablet is swapped.
        self.requested = serial
        self.serial = serial
        self.port: int | None = None
        self.sock: socket.socket | None = None

    def connect(self, stop, emit) -> socket.socket:
        while not stop.is_set():
            rows = AdbDeviceSelector.parse_usb_rows(
                run_command([self.adb, "devices", "-l"]).stdout,
                self.requested,
            )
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
                    if any(row[1] == "unauthorized" for row in rows)
                    else _(
                        "Connect the USB cable, turn on USB debugging on the tablet, then open Otter's sidecar screen."
                    )
                )
                emit("waiting", detail)
                stop.wait(1)
                continue

            self.serial = devices[0]
            owner = self._query_receiver_owner(LISTEN)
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

            self._setup_dynamic_forward()
            try:
                assert self.port is not None
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock.settimeout(0.5)
                return self.sock
            except OSError:
                self.close()
                emit("waiting", _("Open Otter's sidecar screen on the tablet."))
                stop.wait(1)
        raise InterruptedError()

    def _query_receiver_owner(self, state: str) -> str | None:
        listing = run_command(
            [self.adb, "-s", self.serial, "shell", RECEIVER_QUERY],
            check=False,
        ).stdout
        return ReceiverVerifier.owner(listing, state)

    def _setup_dynamic_forward(self) -> None:
        listing = run_command(
            [self.adb, "-s", self.serial, "forward", "--list"],
            check=False,
        ).stdout
        for stale in ReceiverVerifier.stale_forwards(listing, self.serial):
            run_command(
                [self.adb, "-s", self.serial, "forward", "--remove", f"tcp:{stale}"],
                check=False,
            )
        port_text = run_command(
            [self.adb, "-s", self.serial, "forward", "tcp:0", f"tcp:{TABLET_PORT}"]
        ).stdout.strip()
        if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            raise RuntimeError(_("Couldn't read the port ADB assigned."))
        self.port = int(port_text)

    def verify(self) -> None:
        if self._query_receiver_owner(ESTABLISHED) != "otter":
            raise RuntimeError(
                _(
                    "Another app on the tablet is using Otter's connection. Close it, then open Otter's sidecar screen."
                )
            )

    def interrupt(self) -> None:
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self) -> None:
        self.interrupt()
        if self.sock:
            self.sock.close()
            self.sock = None
        if self.port:
            try:
                run_command(
                    [self.adb, "-s", self.serial, "forward", "--remove", f"tcp:{self.port}"],
                    timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            self.port = None
