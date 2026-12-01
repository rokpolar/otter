import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from otter_sidecar.adb import AdbConnection, SetupRequired
from otter_sidecar.i18n import _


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
        run.return_value = SimpleNamespace(stdout="List of devices attached\nA device\nB device\n")
        self.assertRaises(
            SetupRequired, AdbConnection().connect, threading.Event(), lambda *_: None
        )
        self.assertEqual(run.call_count, 1)

    @patch("otter_sidecar.adb.executable", return_value="adb-test")
    @patch("otter_sidecar.adb.run")
    def test_unauthorized_device_can_cancel_wait(self, run, _executable):
        run.return_value = SimpleNamespace(stdout="List of devices attached\nA unauthorized\n")
        stop, messages = threading.Event(), []

        def emit(state, message):
            messages.append(message)
            stop.set()

        self.assertRaises(InterruptedError, AdbConnection().connect, stop, emit)
        self.assertEqual(messages[0], _("Unlock the tablet and allow USB debugging."))
