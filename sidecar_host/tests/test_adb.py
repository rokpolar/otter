import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from otter_sidecar.adb import AdbConnection, SetupRequired, is_usb
from otter_sidecar.i18n import _

WIRELESS = "adb-HA1B2C3-AbCdEf._adb-tls-connect._tcp device product:x model:y transport_id:3"


class UsbOnlyTests(unittest.TestCase):
    def test_usb_port_is_required_on_macos_and_linux(self):
        with patch("otter_sidecar.adb.sys.platform", "darwin"):
            self.assertTrue(is_usb("HA1 device usb:1-2 transport_id:10".split()))
            self.assertFalse(is_usb("HA1 device transport_id:10".split()))
            self.assertFalse(is_usb(WIRELESS.split()))

    def test_windows_rejects_wireless_names_without_a_usb_field(self):
        with patch("otter_sidecar.adb.sys.platform", "win32"):
            self.assertTrue(is_usb("HA1 device product:x transport_id:10".split()))
            self.assertFalse(is_usb(WIRELESS.split()))
            self.assertFalse(is_usb("192.168.0.7:5555 device".split()))
            self.assertFalse(is_usb("emulator-5554 device".split()))

    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.run")
    def test_wireless_only_waits_instead_of_forwarding(self, run, _executable):
        run.return_value = SimpleNamespace(stdout="List of devices attached\n" + WIRELESS + "\n")
        stop = threading.Event()
        self.assertRaises(InterruptedError, AdbConnection().connect, stop, lambda *_: stop.set())
        self.assertEqual(run.call_count, 1)

    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.socket.create_connection")
    @patch("otter_sidecar.adb.run")
    def test_usb_tablet_wins_over_its_wireless_twin(self, run, _connect, _executable):
        run.side_effect = [
            SimpleNamespace(
                stdout="List of devices attached\nHA1 device usb:1-2\n" + WIRELESS + "\n"
            ),
            SimpleNamespace(stdout="40511\n"),
        ]
        connection = AdbConnection()
        with patch("otter_sidecar.adb.sys.platform", "linux"):
            connection.connect(threading.Event(), lambda *_: None)
        self.assertEqual(connection.serial, "HA1")


class AdbTests(unittest.TestCase):
    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.socket.create_connection")
    @patch("otter_sidecar.adb.run")
    def test_session_owns_only_its_dynamic_forward(self, run, connect, _executable):
        run.side_effect = [
            SimpleNamespace(
                stdout="List of devices attached\nUSB123 device usb:1-2\n192.168.1.2:5555 device\n"
            ),
            SimpleNamespace(stdout="40511\n"),
            SimpleNamespace(stdout=""),
        ]
        connection = AdbConnection()
        connection.connect(threading.Event(), lambda *_: None)
        self.assertEqual(connection.serial, "USB123")
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["adb-test", "-s", "USB123", "forward", "tcp:0", "tcp:27183"],
        )
        connection.close()
        self.assertEqual(
            run.call_args_list[2].args[0],
            ["adb-test", "-s", "USB123", "forward", "--remove", "tcp:40511"],
        )
        connect.assert_called_once_with(("127.0.0.1", 40511), timeout=2)

    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.run")
    def test_multiple_tablets_require_explicit_selection(self, run, _executable):
        run.return_value = SimpleNamespace(
            stdout="List of devices attached\nA device usb:1-1\nB device usb:1-2\n"
        )
        self.assertRaises(
            SetupRequired, AdbConnection().connect, threading.Event(), lambda *_: None
        )
        self.assertEqual(run.call_count, 1)

    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.run")
    def test_unauthorized_device_can_cancel_wait(self, run, _executable):
        run.return_value = SimpleNamespace(
            stdout="List of devices attached\nA unauthorized usb:1-1\n"
        )
        stop, messages = threading.Event(), []

        def emit(state, message):
            messages.append(message)
            stop.set()

        self.assertRaises(InterruptedError, AdbConnection().connect, stop, emit)
        self.assertEqual(messages[0], _("Unlock the tablet and allow USB debugging."))
