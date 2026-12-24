"""ADB USB device discovery, receiver UID verification, and dynamic TCP forwarding."""

import select
import socket
import subprocess
import sys
import time

from ..domain.ports import TransportConnection
from ..i18n import _
from ..process import executable, run_command

PACKAGE = "com.rokpolar.otter"
TABLET_PORT = 27183
# One shell call: Otter's Linux uids, then every TCP socket with the uid that owns it.
RECEIVER_QUERY = f"pm list packages -U {PACKAGE} && cat /proc/net/tcp /proc/net/tcp6"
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
    def query_status(result, state):
        """Only a successful package query and readable TCP table can indicate absence."""
        if getattr(result, "returncode", 0):
            return "failed"
        header = installed = False
        for line in result.stdout.splitlines():
            row = line.split()
            if not row:
                continue
            if row[0].startswith("package:"):
                if row[0] == f"package:{PACKAGE}":
                    installed = True
                    if not any(
                        field.startswith("uid:") and all(x.isdigit() for x in field[4:].split(","))
                        for field in row
                    ):
                        return "failed"
            elif row[:2] == ["sl", "local_address"] and "uid" in row:
                header = True
            elif not header or len(row) < 8 or not row[0].removesuffix(":").isdigit():
                return "failed"
        if not header:
            return "failed"
        if not installed:
            return "missing"
        return ReceiverVerifier.owner(result.stdout, state)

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


class UsbStream:
    """Keep the short read timeout, but allow a large frame to make steady progress."""

    def __init__(self, sock):
        self.sock = sock

    def recv(self, size):
        return self.sock.recv(size)

    def sendall(self, data):
        remaining = memoryview(data)
        deadline = time.perf_counter() + 2
        while remaining:
            timeout = deadline - time.perf_counter()
            if timeout <= 0 or not select.select([], [self.sock], [], timeout)[1]:
                raise TimeoutError(_("The tablet took too long to respond."))
            try:
                count = self.sock.send(remaining)
            except (BlockingIOError, socket.timeout):
                continue
            if not count:
                raise ConnectionError(_("The tablet connection closed."))
            remaining = remaining[count:]
            deadline = time.perf_counter() + 2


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

    def _run(self, *args: str, **options):
        try:
            return run_command([self.adb, *args], **options)
        except subprocess.TimeoutExpired as error:
            raise ConnectionError(
                _("ADB did not respond in time. Reconnect the cable or restart ADB.")
            ) from error
        except subprocess.CalledProcessError as error:
            # The reason goes to stderr, which the Windows app adds to its diagnostics, without the
            # tablet's serial. The window gets a sentence instead of a command line.
            reason = (error.stderr or "").strip()
            if self.serial:
                reason = reason.replace(self.serial, "(tablet)")
            print(f"adb failed ({error.returncode}): {reason}", file=sys.stderr)
            raise ConnectionError(
                _("ADB command failed. Reconnect the cable or restart ADB.")
            ) from error

    @staticmethod
    def _waiting_hint(rows: list[list[str]]) -> str:
        """What to do about the USB devices ADB lists but can't use yet."""
        states = {row[1] for row in rows}
        if "unauthorized" in states:
            return _("Unlock the tablet and allow USB debugging.")
        # "SERIAL no permissions (missing udev rules? …) usb:1-2", or "(no serial number)" first.
        if any("no permissions" in " ".join(row) for row in rows):
            return _(
                "Ubuntu blocked USB access to the tablet. Install android-sdk-platform-tools-common, then reconnect the cable."
            )
        if states & {"offline", "authorizing", "connecting"}:
            return _("The tablet isn't responding over USB yet. Unlock it or reconnect the cable.")
        return _("Plug in a USB-C cable or create a code.")

    def connect(self, stop, emit) -> UsbStream:
        while not stop.is_set():
            rows = AdbDeviceSelector.parse_usb_rows(
                self._run("devices", "-l").stdout,
                self.requested,
            )
            devices = [row[0] for row in rows if row[1] == "device"]
            if len(devices) > 1 and self.serial not in devices:
                emit(
                    "waiting",
                    _(
                        "More than one Android device is connected. Connect only the tablet you want to use."
                    ),
                )
                stop.wait(1)
                continue
            if not devices:
                emit("waiting", self._waiting_hint(rows))
                stop.wait(1)
                continue

            if self.serial not in devices:
                self.serial = devices[0]
            owner = self._query_receiver_owner(LISTEN)
            if owner != "otter":
                emit(
                    "waiting",
                    _("Install Otter on the tablet.")
                    if owner == "missing"
                    else _("Open Otter on the tablet.")
                    if owner is None
                    else _(
                        "Another app on the tablet is using Otter's connection. Close it, then open Otter."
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
                return UsbStream(self.sock)
            except OSError:
                self.close()
                emit("waiting", _("Open Otter on the tablet."))
                stop.wait(1)
        raise InterruptedError()

    def _query_receiver_owner(self, state: str) -> str | None:
        result = self._run("-s", self.serial, "shell", RECEIVER_QUERY, check=False)
        status = ReceiverVerifier.query_status(result, state)
        if status == "failed":
            raise ConnectionError(_("ADB command failed. Reconnect the cable or restart ADB."))
        return status

    def _setup_dynamic_forward(self) -> None:
        listing = self._run("-s", self.serial, "forward", "--list", check=False).stdout
        for stale in ReceiverVerifier.stale_forwards(listing, self.serial):
            self._run("-s", self.serial, "forward", "--remove", f"tcp:{stale}", check=False)
        port_text = self._run(
            "-s", self.serial, "forward", "tcp:0", f"tcp:{TABLET_PORT}"
        ).stdout.strip()
        if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            raise RuntimeError(_("Couldn't read the port ADB assigned."))
        self.port = int(port_text)

    def verify(self) -> None:
        status = self._query_receiver_owner(ESTABLISHED)
        if status == "missing":
            raise RuntimeError(_("Install Otter on the tablet."))
        if status is None:
            raise RuntimeError(_("Open Otter on the tablet."))
        if status != "otter":
            raise RuntimeError(
                _(
                    "Another app on the tablet is using Otter's connection. Close it, then open Otter."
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
                self._run(
                    "-s",
                    self.serial,
                    "forward",
                    "--remove",
                    f"tcp:{self.port}",
                    timeout=3,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            self.port = None
