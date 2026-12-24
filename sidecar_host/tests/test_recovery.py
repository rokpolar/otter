import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from otter_sidecar.application.streaming import StreamingSession
from otter_sidecar.cli import NdjsonHostBridge
from otter_sidecar.domain.model import Options
from otter_sidecar.network import contract as c
from otter_sidecar.network.discovery import Interface
from otter_sidecar.network.listener import WifiListener, bind_all
from otter_sidecar.network.service import WifiService
from otter_sidecar.network.stores import MemoryVault, PeerStore
from otter_sidecar.network.stream import Health, WifiWriter
from otter_sidecar.process import run_command
from otter_sidecar.protocol import TOUCH
from otter_sidecar.transport.adb import AdbConnection, UsbStream

LO = Interface("lo", "127.0.0.1", 8)


class RecoveryTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows pipe readers")
    def test_timeout_with_live_grandchild_has_no_readers(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready"
            child = (
                "import subprocess,sys,time; "
                "subprocess.Popen([sys.executable,'-c','import time; time.sleep(5)'],"
                "stdout=sys.stdout,stderr=sys.stderr); "
                "open(sys.argv[1],'w').close(); time.sleep(10)"
            )
            with self.assertRaises(subprocess.TimeoutExpired):
                run_command([sys.executable, "-c", child, str(ready)], timeout=1)
            self.assertTrue(ready.exists())
            self.assertFalse([t for t in threading.enumerate() if "_readerthread" in t.name])

    def test_wifi_slow_write_burst_and_idr_recovery_without_force(self):
        for count in (4, 9):
            inside, resume, done = threading.Event(), threading.Event(), threading.Event()
            sent, errors = [], []
            key, delta, fresh = [b"\x65a"], [b"\x41b"], [b"\x65c"]

            def send(nals):
                sent.append(nals)
                if nals == key:
                    inside.set()
                    resume.wait(2)
                elif nals == fresh or sent.count(delta) == 4:
                    done.set()

            sender = Mock()
            sender.send.side_effect = send
            health = Health(0, 0)
            writer = WifiWriter(Mock(), health, threading.Event(), errors.append)
            try:
                writer.submit(sender, key, None)
                self.assertTrue(inside.wait(1))
                for index in range(count):
                    writer.submit(sender, delta, None)
                if count > 6:
                    self.assertTrue(writer.resync)
                    writer.submit(sender, fresh, None)
                resume.set()
                self.assertTrue(done.wait(1))
                self.assertEqual(sent, [key, fresh] if count > 6 else [key] + [delta] * 4)
                self.assertEqual(health.drops, count if count > 6 else 0)
                self.assertFalse(errors)
            finally:
                resume.set()
                writer.close()

    def test_partial_usb_provision_fails_session(self):
        session = StreamingSession(Options(), threading.Event(), Mock(), Mock(), Mock())
        session.usb_pairing = True
        session.output = Mock()
        error = OSError("partial")
        session.output.sendall.side_effect = error
        self.assertRaises(OSError, session.provision, b"test")
        self.assertIs(session.failure, error)
        self.assertTrue(session.stop.is_set())

    def test_transient_input_recovers_and_limits_warnings(self):
        session = StreamingSession(Options(), threading.Event(), Mock(), Mock(), Mock())
        session.input_ready = True
        session.capture = Mock()
        session.capture.touch.side_effect = [PermissionError("blocked")] * 5 + [None]
        with patch(
            "otter_sidecar.application.streaming.read_packet",
            side_effect=[(TOUCH, bytes(8))] * 6 + [EOFError()],
        ):
            session._receive_input(None)
        self.assertEqual(session.capture.touch.call_count, 6)
        self.assertEqual(session.capture.cancel_input.call_count, 5)
        self.assertEqual(session.emit.call_count, 3)

    def test_oversize_line_is_drained(self):
        output = io.StringIO()
        bridge = NdjsonHostBridge(io.StringIO("x" * 50000 + '\n{"action":"pause"}\n'), output)
        bridge.serve()
        self.assertEqual(
            [json.loads(s)["state"] for s in output.getvalue().splitlines()],
            ["error", "paused", "paused"],
        )

    @patch("otter_sidecar.process.subprocess.Popen")
    def test_inherited_pipe_cannot_hold_cleanup(self, spawn):
        process = spawn.return_value
        process.communicate.side_effect = subprocess.TimeoutExpired("fake", 2)
        self.assertRaises(subprocess.TimeoutExpired, run_command, ["fake"], timeout=2)
        self.assertEqual([a.kwargs["timeout"] for a in process.communicate.call_args_list], [2, 1])
        process.kill.assert_called_once()

    @patch("otter_sidecar.transport.adb.executable", return_value="fake")
    def test_usb_query_and_previous_serial(self, executable):
        connection = AdbConnection()
        connection.serial = "B"
        connection._run = Mock()
        header = "sl local_address rem_address st uid\n"
        package = "package:com.rokpolar.otter uid:1000\n"
        for listing in ("", package, "Error\n" + header):
            connection._run.return_value = SimpleNamespace(stdout=listing)
            self.assertRaises(ConnectionError, connection._query_receiver_owner, "0A")
        connection._run.return_value = SimpleNamespace(stdout=header)
        self.assertEqual(connection._query_receiver_owner("0A"), "missing")
        connection._run.side_effect = [
            SimpleNamespace(stdout="List of devices attached\nA device usb:1\nB device usb:2\n"),
            SimpleNamespace(stdout=package + header),
        ]
        stopped = threading.Event()
        self.assertRaises(
            InterruptedError, connection.connect, stopped, lambda *args: stopped.set()
        )
        self.assertEqual(connection._run.call_args.args[:2], ("-s", "B"))

    @patch("otter_sidecar.transport.adb.select.select")
    def test_usb_partial_write_resets_timeout(self, select):
        sock = Mock()
        sock.send.side_effect = [2, 1]
        select.side_effect = [([], [sock], []), ([], [sock], []), ([], [], [])]
        stream = UsbStream(sock)
        stream.sendall(b"abc")
        self.assertEqual(bytes(sock.send.call_args.args[0]), b"c")
        self.assertRaises(TimeoutError, stream.sendall, b"x")

    def test_huge_integer(self):
        self.assertRaises(c.ContractError, c.parse_json_object, b'{"v":' + b"9" * 5000 + b"}")


class NetworkRecoveryTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows DPAPI")
    def test_status_reads_existing_dpapi_only(self):
        import ctypes as ct

        class Blob(ct.Structure):
            _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, OTTER_CONFIG_DIR=directory),
            patch("otter_sidecar.network.stores.native") as native,
        ):
            path = Path(directory) / "wifi.dpapi"
            service = WifiService(Mock(), lambda: [])
            service.handle("status")
            service.publish()
            self.assertEqual(service.last["peers"], [])
            self.assertFalse(path.exists())
            data = b'{"peers":{"a":{"label":"Tablet"}}}'
            buffer = ct.create_string_buffer(data)
            plain = Blob(len(data), ct.addressof(buffer))
            encrypted = Blob()
            self.assertTrue(
                ct.windll.crypt32.CryptProtectData(
                    ct.byref(plain), None, None, None, None, 1, ct.byref(encrypted)
                )
            )
            try:
                raw = ct.string_at(encrypted.data, encrypted.size)
            finally:
                ct.windll.kernel32.LocalFree(ct.c_void_p(encrypted.data))
            path.write_bytes(raw)
            service.handle("status")
            service.publish()
            self.assertEqual(service.last["peers"], [{"id": "a", "label": "Tablet"}])
            self.assertEqual(path.read_bytes(), raw)
            native.assert_not_called()
            self.assertIsNone(service.store)

    @patch("otter_sidecar.network.listener.threading.Thread")
    @patch("otter_sidecar.network.listener.time.sleep")
    @patch("otter_sidecar.network.listener.socket.socket")
    def test_link_local_only_retries_and_recovers(self, factory, sleep, thread):
        link = Interface("lo", "fe80::1", 64, scope=3)
        sockets = [Mock() for _ in range(6)]
        factory.side_effect = sockets
        for i, sock in enumerate(sockets):
            sock.getsockname.return_value = ("", 27184 if i < 4 else 40000)
        for i in (0, 2):
            sockets[i].bind.side_effect = OSError()
        with patch("sys.stderr", io.StringIO()):
            listener = WifiListener(Mock(), Mock(), [LO, link], "Host")
        for sock in sockets[:4]:
            sock.close.assert_called_once()
        self.assertEqual([s.bind.call_args.args[0][1] for s in sockets[::2]], [27184, 27184, 0])
        self.assertEqual(listener.endpoints, (c.Endpoint(LO.address, 40000),))

    @patch("otter_sidecar.network.service.time")
    @patch("otter_sidecar.network.service.Discovery")
    @patch("otter_sidecar.network.service.WifiListener")
    def test_refresh_retries_partial_binding(self, factory, discovery, clock):
        clock.monotonic.return_value = 0
        other = Interface("other", "10.0.0.1", 24)
        link = Interface("lo", "fe80::1", 64, scope=3)
        service = WifiService(Mock(), lambda: [LO, link, other], PeerStore(MemoryVault()))
        service.identity = Mock()
        partial, complete = Mock(), Mock()
        partial.active_address.return_value = complete.active_address.return_value = None
        partial.pairing_active.return_value = False
        partial.sockets = {1: LO, 2: link}
        complete.sockets = {1: LO, 2: link, 3: other}
        factory.side_effect = [partial, partial, complete]
        service.handle("sharing", True)
        self.assertEqual(service.bound, [LO])
        partial.status.return_value = {}
        partial.endpoints = (c.Endpoint(LO.address, 27184),)
        service.publish()
        self.assertTrue(service.last["pairable"])
        for now, attempts in ((15, 1), (30, 2), (45, 2), (75, 2), (90, 3)):
            clock.monotonic.return_value = now
            service._refresh()
            self.assertEqual(factory.call_count, attempts)
        self.assertEqual(service.bound, [LO, other])
        clock.monotonic.return_value = 1000
        service._refresh()
        self.assertEqual(factory.call_count, 3)

    @patch("otter_sidecar.network.service.Discovery")
    @patch("otter_sidecar.network.service.time")
    def test_partial_binding_preserves_invitation_approval_and_save(self, clock, discovery):
        failed = Interface("other", "10.0.0.1", 24)
        nics = [LO, failed]
        service = WifiService(Mock(), lambda: list(nics), PeerStore(MemoryVault()))
        service.identity = SimpleNamespace(pin=bytes(32))
        service.port = 0
        self.addCleanup(service._unbind)
        clock.monotonic.return_value = 0
        with patch(
            "otter_sidecar.network.listener.bind_all",
            side_effect=lambda nics, port: bind_all([LO], port),
        ):
            service.handle("sharing", True)
            listener = service.listener
            invitation = listener.invite()
            for now in (15, 30, 45, 60):
                clock.monotonic.return_value = now
                service._refresh()
                self.assertIs(service.listener, listener)
                self.assertEqual(listener.status()["invitation"], invitation)
            peer = c.b64encode(bytes(16))
            listener.offer.request = dict(peer_id=peer, secret=c.b64encode(bytes(32)), label="Tab")
            approval = listener.status()["approval"]
            clock.monotonic.return_value = 75
            service._refresh()
            self.assertEqual(service.listener.status()["approval"], approval)
            confirm = service.store.confirm

            def refresh_during_confirm(peer):
                self.assertIsNone(listener.offer)
                service._refresh()
                self.assertIs(service.listener, listener)
                confirm(peer)

            with patch.object(service.store, "confirm", refresh_during_confirm):
                listener.decide(approval, True)
            listener.invite()
            nics.clear()
            service._refresh()
            self.assertIsNone(service.listener)
            self.assertTrue(listener.stop.is_set())

    @patch("otter_sidecar.network.service.Discovery")
    def test_worker_rejects_approval_on_first_save_error(self, discovery):
        failed = threading.Event()
        store = PeerStore(MemoryVault())
        store.put = Mock(side_effect=OSError("save failed"))
        service = WifiService(
            lambda state: failed.set() if state["problem"] else None, lambda: [LO], store
        )
        service.identity = SimpleNamespace(pin=bytes(32))
        service.port = 0
        service.handle("sharing", True)
        listener = service.listener
        listener.invite()
        offer = listener.offer
        offer.request = dict(
            peer_id=c.b64encode(bytes(16)), secret=c.b64encode(bytes(32)), label="Tab"
        )
        try:
            with patch("sys.stderr", io.StringIO()):
                service.command("approve", listener.status()["approval"])
                self.assertTrue(failed.wait(2))
            store.put.assert_called_once()
            self.assertIsNone(listener.offer)
            self.assertEqual(offer.decision, "rejected")
            self.assertFalse(listener.saving)
            self.assertFalse(service.last["approval"])
            self.assertFalse(service.last["pending"])
            self.assertTrue(service.problem)
        finally:
            service.close(True)

    def test_failed_save_does_not_reject_replacement_invitation(self):
        store = PeerStore(MemoryVault())
        listener = WifiListener(SimpleNamespace(pin=bytes(32)), store, [LO], "Host", 0)
        self.addCleanup(listener.close)
        listener.invite()
        old = listener.offer
        old.request = dict(
            peer_id=c.b64encode(bytes(16)), secret=c.b64encode(bytes(32)), label="Tab"
        )
        error = OSError("save failed")

        def replace_then_fail(*args, **kwargs):
            listener.invite()
            raise error

        with patch.object(store, "put", replace_then_fail), self.assertRaises(OSError) as caught:
            listener.decide(listener.status()["approval"], True)
        self.assertIs(caught.exception, error)
        self.assertEqual(old.decision, "rejected")
        self.assertTrue(listener.status()["invitation"])

    def test_interface_failure_closes_old_network_immediately(self):
        service = WifiService(Mock(), Mock(side_effect=OSError()))
        service.enabled = True
        service.listener = listener = Mock()
        service.discovery = discovery = Mock()
        self.assertRaises(OSError, service.handle, "interface", "other")
        listener.close.assert_called_once()
        discovery.close.assert_called_once()
        service.publish()
        self.assertFalse(service.last["pairable"])

    def test_cancelled_peer_stays_quarantined_on_failed_revoke(self):
        for expire in (False, True):
            with self.subTest(expire=expire):
                self._failed_rollback(expire)

    def _failed_rollback(self, expire):
        store = PeerStore(MemoryVault())
        listener = WifiListener(SimpleNamespace(pin=bytes(32)), store, [LO], "Host", 0)
        self.addCleanup(listener.close)
        listener.invite()
        peer = c.b64encode(bytes(16))
        listener.offer.request = dict(peer_id=peer, secret=c.b64encode(bytes(32)), label="Tab")
        put = store.put

        def cancel_after_save(*args, **kwargs):
            put(*args, **kwargs)
            self.assertIsNone(store.secret(peer))
            if expire:
                listener.clock = lambda: float("inf")
            else:
                listener.cancel()

        with (
            patch.object(store, "put", cancel_after_save),
            patch.object(store, "revoke", side_effect=OSError()) as revoke,
        ):
            listener.decide(listener.status()["approval"], True)
            revoke.assert_called_once_with(peer)
            self.assertIn(peer, store.quarantine)
            self.assertIsNone(store.secret(peer))
            self.assertFalse(store.peers())
            self.assertIsNone(PeerStore(store.vault).secret(peer))
        store.cleanup()
        self.assertNotIn(peer, store.vault.data["peers"])
        self.assertFalse(store.quarantine)

    def test_active_address_and_inventory_failures(self):
        other = Interface("other", "192.168.1.2", 24)
        inventory = Mock(return_value=[LO, other])
        service = WifiService(Mock(), inventory)
        service.listener = listener = Mock()
        listener.active_address.return_value = LO.address
        listener.sockets = {1: LO}
        listener.pairing_active.return_value = False
        service.bound = [LO]
        service.desired = [LO]
        service._refresh()
        self.assertIs(service.listener, listener)
        self.assertEqual(service.nics, [LO, other])
        inventory.side_effect = [OSError(), OSError(), [LO], OSError(), OSError(), OSError()]
        for index in range(6):
            if index == 2:
                service._refresh()
            else:
                self.assertRaises(OSError, service._refresh)
            self.assertEqual(service.listener is None, index == 5)
        listener.close.assert_called_once()

    def test_status_loads_peers_without_binding(self):
        store = PeerStore(MemoryVault())
        store.put(c.b64encode(bytes(16)), bytes(32), "Tablet")
        events = []
        service = WifiService(events.append, lambda: [])
        with patch("otter_sidecar.network.service.platform_store", return_value=store):
            service.handle("status")
            service.publish()
        self.assertEqual(events[0]["peers"], store.peers())
        self.assertIsNone(service.listener)

    @unittest.skipUnless(hasattr(socket, "SO_EXCLUSIVEADDRUSE"), "Windows exclusive bind")
    def test_windows_close_first_rebind_or_fallback(self):
        sockets, port = bind_all([LO], 0)
        (server,) = sockets
        with server, socket.create_connection((LO.address, port), timeout=2) as tablet:
            server.settimeout(2)
            accepted, address = server.accept()
            accepted.close()
            self.assertEqual(tablet.recv(1), b"")
        with patch.object(c, "PREFERRED_TCP_PORT", port):
            listener = WifiListener(Mock(), Mock(), [LO], "Host", port)
        self.addCleanup(listener.close)
        self.assertGreater(listener.port, 0)
        self.assertEqual(listener.endpoints, (c.Endpoint(LO.address, listener.port),))

    def test_immediate_loopback_rebind(self):
        sockets, port = bind_all([LO], 0)
        for sock in sockets:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.assertTrue(sock.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE))
            sock.close()
        again, rebound = bind_all([LO], port)
        for sock in again:
            sock.close()
        self.assertEqual(rebound, port)

    @patch("otter_sidecar.network.listener.threading.Thread")
    @patch("otter_sidecar.network.listener.time.sleep")
    @patch("otter_sidecar.network.listener.bind_all")
    def test_preferred_retry_and_ephemeral_fallback(self, bind, sleep, thread):
        link = Interface("local", "fe80::1", 64, scope=3)
        bind.side_effect = [OSError(), OSError(), ({Mock(): LO, Mock(): link}, 40000)]
        listener = WifiListener(Mock(), Mock(), [LO, link], "Host")
        self.assertEqual([a.args[1] for a in bind.call_args_list], [27184, 27184, 0])
        self.assertTrue(1 <= sleep.call_args.args[0] <= 2)
        self.assertEqual(listener.endpoints, (c.Endpoint(LO.address, 40000),))

    @patch("otter_sidecar.network.listener.socket.socket")
    def test_failed_nic_does_not_close_other_sockets(self, factory):
        bad, good = Mock(), Mock()
        bad.bind.side_effect = OSError()
        good.getsockname.return_value = (LO.address, 5555)
        factory.side_effect = [bad, good]
        with patch("sys.stderr", io.StringIO()):
            sockets, port = bind_all([Interface("gone", "10.0.0.1", 24), LO], 0)
        self.assertEqual((sockets, port), ({good: LO}, 5555))
        bad.close.assert_called_once()
        good.close.assert_not_called()

    def test_cancel_during_save_rolls_back(self):
        store = PeerStore(MemoryVault())
        listener = WifiListener(SimpleNamespace(pin=bytes(32)), store, [LO], "Host", 0)
        self.addCleanup(listener.close)
        listener.invite()
        peer = c.b64encode(bytes(16))
        listener.offer.request = dict(peer_id=peer, secret=c.b64encode(bytes(32)), label="Tab")
        approval = listener.status()["approval"]
        save = store.vault.save

        def slow_save(data):
            self.assertFalse(listener.cv._is_owned())
            listener.cancel()
            save(data)

        store.vault.save = slow_save
        listener.decide(approval, True)
        self.assertFalse(store.peers())
        self.assertFalse(listener.status()["approval"])
