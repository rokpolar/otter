import io
import json
import threading
import time
import unittest
from unittest.mock import patch

from otter_sidecar import cli
from otter_sidecar.application.controller import HostController
from otter_sidecar.domain.errors import SetupRequired
from otter_sidecar.domain.model import WIFI_PORT, Options, TransportConfig
from otter_sidecar.i18n import _


class TransportConfigTests(unittest.TestCase):
    def test_legacy_options_select_usb(self):
        # A 1.2.0 settings payload from the WPF shell or the Linux app: no transport key.
        legacy = {"mode": "mirror", "resolution": "fit1920", "fps": 0, "serial": "HA1"}
        options = Options.parse(legacy)
        self.assertEqual(options.transport, TransportConfig())
        self.assertFalse(options.transport.is_wifi)
        self.assertEqual(options.serial, "HA1")
        self.assertEqual(Options().transport.kind, "usb")
        self.assertEqual(Options.parse({"transport": None}).transport.kind, "usb")

    def test_wifi_config_parses_with_the_preferred_port(self):
        options = Options.parse({"transport": {"kind": "wifi"}})
        self.assertTrue(options.transport.is_wifi)
        self.assertEqual(options.transport.port, WIFI_PORT)
        self.assertEqual(
            Options.parse({"transport": {"kind": "wifi", "port": 0}}).transport.port, 0
        )
        # Unknown keys from a newer shell are ignored, like unknown top-level keys.
        config = TransportConfig.parse({"kind": "wifi", "port": 30000, "future": 1})
        self.assertEqual(config.to_dict(), {"kind": "wifi", "port": 30000})

    def test_invalid_transport_is_rejected(self):
        for value in (
            "wifi",
            {"kind": "bluetooth"},
            {"kind": "wifi", "port": 70000},
            {"kind": "wifi", "port": "27184"},
            {"kind": "wifi", "port": True},
        ):
            with self.assertRaises(ValueError, msg=value):
                Options.parse({"transport": value})


class TransportRoutingTests(unittest.TestCase):
    def setUp(self):
        self.events, self.usb, self.wifi = [], [], []
        self.controller = None

    def tearDown(self):
        if self.controller:
            self.controller.close()
            self.assertFalse(self.controller.thread.is_alive())

    def start(self, options, **factories):
        def usb(serial):
            self.usb.append(serial)
            raise SetupRequired("usb stub")

        self.controller = HostController(
            self.events.append, connection_factory=usb, backend_factory=None, **factories
        )
        self.controller.start(options)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not any(e["state"] == "error" for e in self.events):
            time.sleep(0.01)
        return [e for e in self.events if e["state"] == "error"]

    def test_usb_options_use_the_usb_factory_with_the_serial(self):
        errors = self.start(Options(serial="HA1"), wifi_connection_factory=self.wifi.append)
        self.assertEqual(self.usb, ["HA1"])
        self.assertEqual(self.wifi, [])
        self.assertEqual(errors[0]["detail"], "usb stub")

    def test_wifi_options_never_fall_back_to_usb(self):
        def wifi(config):
            self.wifi.append(config)
            raise SetupRequired("wifi stub")

        config = TransportConfig(kind="wifi", port=0)
        errors = self.start(Options(transport=config), wifi_connection_factory=wifi)
        self.assertEqual(self.wifi, [config])
        self.assertEqual(self.usb, [])
        self.assertEqual(errors[0]["detail"], "wifi stub")
        self.assertFalse(self.controller.enabled, "a setup error waits for the user")

    def test_disabled_sharing_requires_explicit_enable(self):
        errors = self.start(Options(transport=TransportConfig(kind="wifi")))
        self.assertEqual(
            errors[0]["detail"],
            _("Turn on Accept Wi-Fi connections in Settings and choose a network."),
        )
        self.assertEqual(self.usb, [])


class BridgeTransportTests(unittest.TestCase):
    def test_bridge_passes_transport_through_and_defaults_to_usb(self):
        started = []
        done = threading.Event()

        class Controller:
            def __init__(self, callback):
                pass

            def start(self, options):
                started.append(Options.parse(options))

            def pause(self):
                pass

            def close(self):
                done.set()

        commands = [
            {"action": "start", "options": {"mode": "mirror"}},
            {"action": "start", "options": {"transport": {"kind": "wifi", "port": 27190}}},
            {"action": "start", "options": {"transport": {"kind": "carrier-pigeon"}}},
            {"action": "quit"},
        ]
        stdin = io.StringIO("".join(json.dumps(c) + "\n" for c in commands))
        stdout = io.StringIO()
        with patch.object(cli, "HostController", Controller):
            cli.NdjsonHostBridge(stdin, stdout).serve()
        self.assertTrue(done.is_set())
        self.assertEqual([o.transport.kind for o in started], ["usb", "wifi"])
        self.assertEqual(started[1].transport.port, 27190)
        error = json.loads(stdout.getvalue().splitlines()[0])
        self.assertEqual(error["detail"], _("Unsupported connection type."))


if __name__ == "__main__":
    unittest.main()
