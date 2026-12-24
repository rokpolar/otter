import io
import subprocess
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from otter_sidecar.i18n import _
from otter_sidecar.transport.adb import ESTABLISHED, AdbConnection, is_usb, receiver

WIRELESS = "adb-HA1B2C3-AbCdEf._adb-tls-connect._tcp device product:x model:y transport_id:3"
TCP_HEADER = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def socket_row(address, state, uid):
    zeros = "00000000000000000000000000000000:0000"
    return f"   0: {address} {zeros} {state} 00000000:00000000 00:00000000 00000000 {uid} 0 1 1\n"


# Real Android 16 shapes: Otter (uid 10251) listening on [::ffff:127.0.0.1]:27183 (0x6A2F).
OTTER_LISTENING = (
    "package:com.rokpolar.otter uid:10251\n"
    + TCP_HEADER
    + socket_row("0100007F:9609", "01", 2000)
    + TCP_HEADER
    + socket_row("0000000000000000FFFF00000100007F:6A2F", "0A", 10251)
)


class ReceiverTests(unittest.TestCase):
    def test_otter_listening_is_trusted(self):
        self.assertEqual(receiver(OTTER_LISTENING), "otter")

    def test_another_app_on_the_port_is_not(self):
        listing = OTTER_LISTENING.replace(
            " 0A 00000000:00000000 00:00000000 00000000 10251",
            " 0A 00000000:00000000 00:00000000 00000000 10172",
        )
        self.assertEqual(receiver(listing), "other")

    def test_any_foreign_listener_spoils_it(self):
        listing = OTTER_LISTENING + socket_row("0100007F:6A2F", "0A", 10172)
        self.assertEqual(receiver(listing), "other")

    def test_missing_app_or_closed_screen(self):
        self.assertIsNone(receiver("package:com.rokpolar.otter uid:10251\n" + TCP_HEADER))
        self.assertIsNone(receiver(OTTER_LISTENING.replace(":6A2F", ":6A30")))
        # A connection to the port (not LISTEN) does not count as the receiver.
        self.assertIsNone(
            receiver(OTTER_LISTENING.replace(":6A2F 0000", ":6A30 0000").replace(" 0A ", " 01 "))
        )
        listing = OTTER_LISTENING.replace("package:com.rokpolar.otter uid:10251\n", "")
        self.assertEqual(receiver(listing), "other")

    def test_other_profiles_share_the_app(self):
        listing = OTTER_LISTENING.replace("uid:10251", "uid:10251,1010251").replace(
            " 10251 ", " 1010251 "
        )
        self.assertEqual(receiver(listing), "otter")

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_impostor_gets_no_forward(self, run, _executable):
        impostor = OTTER_LISTENING.replace("uid:10251", "uid:10999")
        run.side_effect = [
            SimpleNamespace(stdout="List of devices attached\nHA1 device usb:1-2\n"),
            SimpleNamespace(stdout=impostor),
        ]
        stop, messages = threading.Event(), []

        def emit(_state, message):
            messages.append(message)
            stop.set()

        with patch("otter_sidecar.transport.adb.sys.platform", "linux"):
            self.assertRaises(InterruptedError, AdbConnection().connect, stop, emit)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            messages[0],
            _("Another app on the tablet is using Otter's connection. Close it, then open Otter."),
        )


# Real Android 16 shapes of a live session: adbd (uid 2000) connected to 27183, and the socket
# Otter accepted on [::ffff:127.0.0.1]:27183 (0x6A2F).
def session(accepted_uid):
    return (
        "package:com.rokpolar.otter uid:10251\n"
        + TCP_HEADER
        + socket_row("0100007F:996D", "01", 2000)
        + TCP_HEADER
        + socket_row("0000000000000000FFFF00000100007F:6A2F", "0A", 10251)
        + socket_row("0000000000000000FFFF00000100007F:6A2F", "01", accepted_uid)
    )


class SessionOwnerTests(unittest.TestCase):
    def test_session_accepted_by_otter(self):
        self.assertEqual(receiver(session(10251), ESTABLISHED), "otter")

    def test_session_accepted_by_another_app(self):
        self.assertEqual(receiver(session(10172), ESTABLISHED), "other")
        # Otter still listening does not vouch for a connection another app accepted.
        self.assertEqual(receiver(session(10172)), "otter")

    def test_adbd_side_of_the_connection_is_not_the_receiver(self):
        # adbd's socket has 27183 as its remote port, so it never counts.
        self.assertIsNone(receiver(OTTER_LISTENING, ESTABLISHED))

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_verify(self, run, _executable):
        connection = AdbConnection("HA1")
        run.return_value = SimpleNamespace(stdout=session(10251))
        connection.verify()
        self.assertEqual(run.call_args[0][0][:3], ["adb-test", "-s", "HA1"])
        for listing in (session(10172), OTTER_LISTENING):
            run.return_value = SimpleNamespace(stdout=listing)
            self.assertRaises(RuntimeError, connection.verify)


class DeviceChoiceTests(unittest.TestCase):
    def _waiting_listings(self, run, serials):
        """Each round: `adb devices -l` with one tablet, then its receiver query (none yet)."""
        rounds = []
        for serial in serials:
            rounds.append(
                SimpleNamespace(stdout=f"List of devices attached\n{serial} device usb:1-2\n")
            )
            rounds.append(
                SimpleNamespace(stdout="package:com.rokpolar.otter uid:10251\n" + TCP_HEADER)
            )
        run.side_effect = rounds

    def _connect(self, connection, rounds):
        stop, seen = threading.Event(), []

        def emit(*_args):
            seen.append(1)
            if len(seen) == rounds:
                stop.set()

        with patch("otter_sidecar.transport.adb.sys.platform", "linux"):
            self.assertRaises(InterruptedError, connection.connect, stop, emit)

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_automatic_choice_follows_a_swapped_tablet(self, run, _executable):
        self._waiting_listings(run, ["A", "B", "B"])
        connection = AdbConnection()
        with patch.object(connection, "close"), patch("threading.Event.wait"):
            self._connect(connection, 3)
        queried = [c.args[0][2] for c in run.call_args_list if c.args[0][1] == "-s"]
        self.assertEqual(queried, ["A", "B", "B"])

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_a_chosen_serial_ignores_other_tablets(self, run, _executable):
        run.side_effect = [
            SimpleNamespace(stdout="List of devices attached\nB device usb:1-2\n")
        ] * 2
        with patch("threading.Event.wait"):
            self._connect(AdbConnection("A"), 2)
        self.assertTrue(all(c.args[0][1] == "devices" for c in run.call_args_list))


class UsbOnlyTests(unittest.TestCase):
    def test_usb_port_is_required_on_macos_and_linux(self):
        with patch("otter_sidecar.transport.adb.sys.platform", "darwin"):
            self.assertTrue(is_usb("HA1 device usb:1-2 transport_id:10".split()))
            self.assertFalse(is_usb("HA1 device transport_id:10".split()))
            self.assertFalse(is_usb(WIRELESS.split()))

    def test_windows_rejects_wireless_names_without_a_usb_field(self):
        with patch("otter_sidecar.transport.adb.sys.platform", "win32"):
            self.assertTrue(is_usb("HA1 device product:x transport_id:10".split()))
            self.assertFalse(is_usb(WIRELESS.split()))
            self.assertFalse(is_usb("192.168.0.7:5555 device".split()))
            self.assertFalse(is_usb("emulator-5554 device".split()))

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_wireless_only_waits_instead_of_forwarding(self, run, _executable):
        run.return_value = SimpleNamespace(stdout="List of devices attached\n" + WIRELESS + "\n")
        stop = threading.Event()
        self.assertRaises(
            InterruptedError, AdbConnection().connect, stop, lambda *_args: stop.set()
        )
        self.assertEqual(run.call_count, 1)

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.socket.create_connection")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_usb_tablet_wins_over_its_wireless_twin(self, run, _connect, _executable):
        run.side_effect = [
            SimpleNamespace(
                stdout="List of devices attached\nHA1 device usb:1-2\n" + WIRELESS + "\n"
            ),
            SimpleNamespace(stdout=OTTER_LISTENING),
            SimpleNamespace(stdout=""),
            SimpleNamespace(stdout="40511\n"),
        ]
        connection = AdbConnection()
        with patch("otter_sidecar.transport.adb.sys.platform", "linux"):
            connection.connect(threading.Event(), lambda *_args: None)
        self.assertEqual(connection.serial, "HA1")


class AdbTests(unittest.TestCase):
    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.socket.create_connection")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_session_owns_only_its_dynamic_forward(self, run, connect, _executable):
        run.side_effect = [
            SimpleNamespace(
                stdout="List of devices attached\nUSB123 device usb:1-2\n192.168.1.2:5555 device\n"
            ),
            SimpleNamespace(stdout=OTTER_LISTENING),
            # Left by a killed host: this tablet's Otter port goes, the rest stays.
            SimpleNamespace(
                stdout="USB123 tcp:40000 tcp:27183\nOTHER tcp:40001 tcp:27183\nUSB123 tcp:5000 tcp:8080\n"
            ),
            SimpleNamespace(stdout=""),
            SimpleNamespace(stdout="40511\n"),
            SimpleNamespace(stdout=""),
        ]
        connection = AdbConnection()
        connection.connect(threading.Event(), lambda *_args: None)
        self.assertEqual(connection.serial, "USB123")
        forwards = [call.args[0][3:] for call in run.call_args_list if "forward" in call.args[0]]
        self.assertEqual(
            forwards[:3],
            [
                ["forward", "--list"],
                ["forward", "--remove", "tcp:40000"],
                ["forward", "tcp:0", "tcp:27183"],
            ],
        )
        connection.close()
        self.assertEqual(
            run.call_args_list[-1].args[0],
            ["adb-test", "-s", "USB123", "forward", "--remove", "tcp:40511"],
        )
        self.assertIs(run.call_args.kwargs["check"], False)
        connect.assert_called_once_with(("127.0.0.1", 40511), timeout=2)

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_multiple_tablets_wait_for_selection(self, run, _executable):
        run.return_value = SimpleNamespace(
            stdout="List of devices attached\nA device usb:1-1\nB device usb:1-2\n"
        )
        stop = threading.Event()
        events = []

        def emit(state, detail):
            events.append(state)
            stop.set()

        self.assertRaises(InterruptedError, AdbConnection().connect, stop, emit)
        self.assertEqual(events, ["waiting"])
        self.assertEqual(run.call_count, 1)

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_waiting_says_why_the_tablet_is_not_usable(self, run, _executable):
        unlock = _("Unlock the tablet and allow USB debugging.")
        blocked = _(
            "Ubuntu blocked USB access to the tablet. Install android-sdk-platform-tools-common, then reconnect the cable."
        )
        quiet = _("The tablet isn't responding over USB yet. Unlock it or reconnect the cable.")
        denied = (
            "no permissions (missing udev rules? user is in the plugdev group);"
            " see [http://developer.android.com/tools/device.html] usb:1-1 transport_id:1"
        )
        for rows, expected in (
            ("A unauthorized usb:1-1", unlock),
            (f"A {denied}", blocked),
            (f"(no serial number) {denied}", blocked),
            ("A offline usb:1-1", quiet),
            ("A authorizing usb:1-1", quiet),
            ("A offline usb:1-1\nB unauthorized usb:1-2", unlock),
            ("", _("Plug in a USB-C cable or create a code.")),
        ):
            with self.subTest(rows), patch("otter_sidecar.transport.adb.sys.platform", "linux"):
                run.return_value = SimpleNamespace(stdout=f"List of devices attached\n{rows}\n")
                stop, messages = threading.Event(), []

                def emit(_state, message):
                    messages.append(message)
                    stop.set()

                self.assertRaises(InterruptedError, AdbConnection().connect, stop, emit)
                self.assertEqual(messages, [expected])

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_a_silent_adb_reads_as_a_sentence(self, run, _executable):
        run.side_effect = subprocess.TimeoutExpired(["adb-test", "devices"], 8)
        connection = AdbConnection("A")
        message = _("ADB did not respond in time. Reconnect the cable or restart ADB.")
        for action in (lambda: connection.connect(threading.Event(), Mock()), connection.verify):
            with self.assertRaises(ConnectionError) as raised:
                action()
            self.assertEqual(str(raised.exception), message)
        connection.port = 40511
        connection.close()  # Cleanup never fails on it.
        self.assertIsNone(connection.port)

    @patch("otter_sidecar.transport.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.transport.adb.run_command")
    def test_a_failing_adb_reads_as_a_sentence_and_keeps_the_serial_out(self, run, _executable):
        # The cable can come out between listing the tablet and forwarding its port.
        run.side_effect = subprocess.CalledProcessError(
            1, ["adb-test", "devices"], stderr="adb.exe: device 'SERIAL7' not found\n"
        )
        with (
            patch("sys.stderr", io.StringIO()) as log,
            self.assertRaises(ConnectionError) as raised,
        ):
            AdbConnection("SERIAL7").connect(threading.Event(), Mock())
        self.assertEqual(
            str(raised.exception),
            _("ADB command failed. Reconnect the cable or restart ADB."),
        )
        self.assertEqual(log.getvalue(), "adb failed (1): adb.exe: device '(tablet)' not found\n")
