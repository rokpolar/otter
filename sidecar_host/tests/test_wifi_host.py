"""Fault injection at the real listener, session, storage and IPC boundaries."""

import io
import json
import secrets
import socket
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otter_sidecar.application.controller import HostController
from otter_sidecar.application.streaming import VideoSender
from otter_sidecar.cli import NdjsonHostBridge
from otter_sidecar.domain.model import Video
from otter_sidecar.network import contract as c
from otter_sidecar.network import listener as listener_module
from otter_sidecar.network.adapter import SocketStream, WriteStalled
from otter_sidecar.network.discovery import Discovery, Interface
from otter_sidecar.network.identity import HostIdentity
from otter_sidecar.network.listener import WifiListener, bind_all
from otter_sidecar.network.service import WifiService
from otter_sidecar.network.stores import MemoryVault, PeerStore, SecretVault, platform_store
from otter_sidecar.network.stream import Health, SerializedOutput, WifiWriter
from otter_sidecar.protocol.packets import packet, read_exact, read_packet
from otter_sidecar.transport.wifi import WifiConnection
from test_wifi_tls_spike import HELLO, OPENSSL, client_context, receive, send

LO = Interface("lo", "127.0.0.1", 8)


def wait(check, seconds=4):
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.01)


@unittest.skipUnless(OPENSSL, "needs openssl")
class ListenerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.identity = HostIdentity(PeerStore(MemoryVault()))

    def setUp(self):
        self.store = PeerStore(MemoryVault())
        self.now = time.time()
        self.host = WifiListener(
            self.identity, self.store, [LO], "Test", 0, timeout=1, clock=lambda: self.now
        )
        self.addCleanup(self.host.close)
        self.stop = threading.Event()
        self.peer = c.b64encode(secrets.token_bytes(16))
        self.secret = secrets.token_bytes(32)

    def tablet(self, features=3):
        raw = socket.create_connection((LO.address, self.host.port), timeout=3)
        sock = client_context().wrap_socket(raw)
        self.addCleanup(sock.close)
        self.assertEqual(c.spki_pin(sock.getpeercert(True)), self.identity.pin)
        sock.sendall(c.preface(features))
        self.assertEqual(read_exact(sock, 8, self.stop), c.preface(3))
        return sock

    def request(self):
        invite = c.parse_invitation(self.host.invite(), int(self.now))
        return c.message(
            "pair_request",
            invitation_id=c.b64encode(invite.id),
            token=c.b64encode(invite.token),
            peer_id=self.peer,
            secret=c.b64encode(self.secret),
            label="Tab <one>",
        )

    def recv(self, sock):
        return receive(sock, self.stop, time.monotonic() + 3)

    def pair(self, sock, req):
        send(sock, req)
        self.assertEqual(self.recv(sock), c.message("pair_pending"))

    def auth(self, sock, valid=True):
        send(sock, c.message("connect_request", peer_id=self.peer))
        reply = self.recv(sock)
        if reply["type"] == "error":
            return reply
        mac = c.proof_mac(
            self.secret,
            self.identity.pin,
            c.b64decode(self.peer),
            c.b64decode(reply["session_id"]),
            c.b64decode(reply["nonce"]),
        )
        send(sock, c.message("proof", mac=c.b64encode(mac if valid else bytes(32))))
        return self.recv(sock)

    def waiter(self):
        conn = WifiConnection(self.host)
        self.addCleanup(conn.close)
        thread = threading.Thread(
            target=conn.connect, args=(self.stop, lambda *args: None), daemon=True
        )
        thread.start()
        wait(lambda: self.host.waiter is conn)
        return conn

    def test_reservation_competition_idempotent_retry_and_durable_commit(self):
        req = self.request()
        first = self.tablet()
        self.pair(first, req)
        self.assertEqual(self.host.status()["invitation"], "")
        other = self.tablet()
        send(other, dict(req, peer_id=c.b64encode(bytes(16))))
        self.assertEqual(self.recv(other)["code"], "busy")
        wait(lambda: len(self.host.pending) == 1)
        retry = self.tablet()
        self.pair(retry, req)
        self.host.decide("stale", True)
        self.assertIsNone(self.store.secret(self.peer))
        self.host.decide(req["invitation_id"], True)
        self.assertEqual(PeerStore(self.store.vault).secret(self.peer), self.secret)
        for sock in (first, retry):
            self.assertEqual(self.recv(sock)["type"], "pair_accepted")

    def test_partial_refresh_waits_for_pairing_reply(self):
        failed = Interface("missing", "10.0.0.1", 24)
        service = WifiService(Mock(), lambda: [LO, failed], self.store)
        service.identity = self.identity
        service.listener = self.host
        service.desired = [LO, failed]
        service.bound = [LO]
        service.retry_at = 0
        self.addCleanup(service._unbind)
        original = listener_module.send
        for approve in (False, True):
            with self.subTest(approve=approve):
                req = self.request()
                sock = self.tablet()
                self.pair(sock, req)
                blocked, resume = threading.Event(), threading.Event()

                def pause_reply(stream, kind, **fields):
                    if kind == "pair_accepted" or fields.get("code") == "rejected":
                        blocked.set()
                        resume.wait(5)
                    original(stream, kind, **fields)

                with patch.object(listener_module, "send", pause_reply):
                    try:
                        self.host.decide(req["invitation_id"], approve)
                        self.assertTrue(blocked.wait(2))
                        self.assertIsNone(self.host.offer)
                        self.assertFalse(self.host.saving)
                        if approve:
                            self.assertEqual(self.store.secret(self.peer), self.secret)
                        service._refresh()
                        self.assertIs(service.listener, self.host)
                        self.assertTrue(self.host.pairing_active())
                    finally:
                        resume.set()
                    reply = self.recv(sock)
                    if approve:
                        self.assertEqual(reply["type"], "pair_accepted")
                    else:
                        self.assertEqual(reply["code"], "rejected")
                    wait(lambda: not self.host.pairing_active())
                sock.close()
                wait(lambda: not self.host.pending)

    @patch("otter_sidecar.network.service.Discovery")
    def test_secondary_address_loss_preserves_pairing_reply(self, discovery):
        other = Interface("lo2", "127.0.0.2", 8)
        original = listener_module.send
        for approve in (False, True):
            with self.subTest(approve=approve):
                store = PeerStore(MemoryVault())
                nics = [LO, other]
                service = WifiService(Mock(), lambda: list(nics), store)
                service.identity = self.identity
                service.port = 0
                service.handle("sharing", True)
                self.addCleanup(service._unbind)
                self.host = service.listener
                removed = next(s for s, n in self.host.sockets.items() if n == other)
                req = self.request()
                sock = self.tablet()
                self.pair(sock, req)
                blocked, resume = threading.Event(), threading.Event()

                def pause_reply(stream, kind, **fields):
                    if kind == "pair_accepted" or fields.get("code") == "rejected":
                        blocked.set()
                        resume.wait(5)
                    original(stream, kind, **fields)

                with patch.object(listener_module, "send", pause_reply):
                    try:
                        self.host.decide(req["invitation_id"], approve)
                        self.assertTrue(blocked.wait(2))
                        nics.remove(other)
                        service._refresh()
                        self.assertIs(service.listener, self.host)
                        self.assertEqual(removed.fileno(), -1)
                        self.assertEqual(service.bound, [LO])
                        self.assertEqual(service.desired, [LO])
                    finally:
                        resume.set()
                    reply = self.recv(sock)
                    if approve:
                        self.assertEqual(reply["type"], "pair_accepted")
                    else:
                        self.assertEqual(reply["code"], "rejected")
                    wait(lambda: not self.host.pairing_active())
                sock.close()
                wait(lambda: not self.host.pending)
                service._unbind()

    @patch("otter_sidecar.network.service.Discovery")
    def test_discovery_restart_clears_previous_warning(self, discovery):
        other = Interface("lo2", "127.0.0.2", 8)
        discovery.side_effect = [OSError("udp busy"), Mock()]
        with patch("sys.stderr", io.StringIO()):
            service, nics, conn, sock = self._dual_address_session(other)
        self.assertIn("27185", service.problem)
        nics.remove(other)
        service._refresh()
        self.assertEqual(service.problem, "")
        self.assertIs(service.listener, self.host)

    def _dual_address_session(self, other):
        nics = [LO, other]
        service = WifiService(Mock(), lambda: list(nics), self.store)
        service.identity = self.identity
        service.port = 0
        self.addCleanup(service._unbind)
        service.handle("sharing", True)
        self.host = service.listener
        self.assertEqual(service.bound, nics)
        self.store.put(self.peer, self.secret, "Tab")
        conn = self.waiter()
        sock = self.tablet()
        self.assertEqual(self.auth(sock)["type"], "session_ready")
        wait(lambda: conn.stream is not None)
        self.assertEqual(self.host.active_address(), LO.address)
        return service, nics, conn, sock

    @patch("otter_sidecar.network.service.Discovery")
    def test_secondary_address_loss_preserves_authenticated_session(self, discovery):
        other = Interface("lo2", "127.0.0.2", 8)
        service, nics, conn, sock = self._dual_address_session(other)
        removed = next(s for s, n in self.host.sockets.items() if n == other)
        nics.remove(other)
        service._refresh()
        self.assertIs(service.listener, self.host)
        self.assertEqual(removed.fileno(), -1)
        self.assertEqual(list(self.host.sockets.values()), [LO])
        self.assertEqual(service.bound, [LO])
        self.assertEqual(self.host.endpoints, (c.Endpoint(LO.address, self.host.port),))
        discovery.return_value.close.assert_called_once()
        self.assertEqual(discovery.call_args.args[0], [LO])
        sock.sendall(HELLO)
        self.assertEqual(
            read_exact(conn.stream, len(HELLO), self.stop, time.monotonic() + 2), HELLO
        )
        self.assertTrue(self.host.thread.is_alive())
        self.assertEqual(self.auth(self.tablet())["code"], "busy")

    @patch("otter_sidecar.network.service.Discovery")
    def test_active_address_loss_ends_session_and_rebinds(self, discovery):
        other = Interface("lo2", "127.0.0.2", 8)
        service, nics, conn, sock = self._dual_address_session(other)
        nics.remove(LO)
        service._refresh()
        self.assertIsNot(service.listener, self.host)
        self.assertTrue(self.host.stop.is_set())
        self.assertEqual(sock.recv(1), b"")
        self.assertEqual(service.bound, [other])
        self.assertEqual(
            service.listener.endpoints, (c.Endpoint(other.address, service.listener.port),)
        )
        with socket.create_connection((other.address, service.listener.port), timeout=2):
            pass

    def test_failed_commit_never_accepts(self):
        req = self.request()
        sock = self.tablet()
        self.pair(sock, req)
        self.store.vault.save = Mock(side_effect=OSError())
        with self.assertRaises(OSError):
            self.host.decide(req["invitation_id"], True)
        self.assertIsNone(self.store.secret(self.peer))
        self.assertIsNone(self.host.offer)
        self.assertEqual(self.recv(sock)["code"], "rejected")

    def test_decline_expiry_and_cancel(self):
        for reason in ("decline", "expiry", "cancel"):
            req = self.request()
            sock = self.tablet()
            self.pair(sock, req)
            if reason == "expiry":
                self.now += 121
            elif reason == "cancel":
                self.host.cancel()
            else:
                self.host.decide(req["invitation_id"], False)
            self.assertEqual(self.recv(sock)["code"], "rejected")
            self.assertIsNone(self.store.secret(self.peer))
            wait(lambda: not self.host.pending)
        req = self.request()
        self.now += 121
        sock = self.tablet()
        send(sock, req)
        self.assertEqual(self.recv(sock)["code"], "expired_invitation")

    def test_proof_slot_revocation_and_legacy_features(self):
        self.store.put(self.peer, self.secret, "Tab")
        conn = self.waiter()
        sock = self.tablet(0)
        self.assertEqual(self.auth(sock)["type"], "session_ready")
        wait(lambda: conn.stream is not None)
        self.assertEqual(conn.features, 0)
        reply = self.auth(self.tablet())
        self.assertEqual(reply["code"], "busy")
        self.assertGreater(reply["retry_after_ms"], 0)
        sock.sendall(HELLO)
        self.assertEqual(read_exact(conn.stream, len(HELLO), self.stop), HELLO)
        self.host.revoke(self.peer)
        self.assertEqual(sock.recv(1), b"")
        self.assertEqual(self.auth(self.tablet())["code"], "revoked")

    def test_pairing_an_already_paired_peer_keeps_its_secret(self):
        self.store.put(self.peer, bytes(32), "Saved")
        sock = self.tablet()
        send(sock, self.request())
        self.assertEqual(self.recv(sock)["code"], "rejected")
        self.assertEqual(self.host.status()["approval"], "")
        self.assertEqual(self.store.secret(self.peer), bytes(32))

    def test_bad_auth_frame_lengths_are_refused_before_the_body(self):
        for length in (0, c.MAX_AUTH_MESSAGE + 1, 0xFFFF_FFFF):
            with self.subTest(length=length):
                sock = self.tablet()
                sock.sendall(length.to_bytes(4, "little"))  # no body follows
                self.assertEqual(self.recv(sock)["code"], "protocol_error")
                self.assertEqual(sock.recv(1), b"")
                wait(lambda: not self.host.pending)
        self.assertIsNone(self.host.slot)

    def test_replayed_proof_fails_against_a_fresh_challenge(self):
        self.store.put(self.peer, self.secret, "Tab")
        proofs = []
        for _ in range(2):
            sock = self.tablet()
            send(sock, c.message("connect_request", peer_id=self.peer))
            ch = self.recv(sock)
            ids = [c.b64decode(self.peer), c.b64decode(ch["session_id"]), c.b64decode(ch["nonce"])]
            proofs.append(c.proof_mac(self.secret, self.identity.pin, *ids))
        self.assertNotEqual(*proofs)
        send(sock, c.message("proof", mac=c.b64encode(proofs[0])))
        self.assertEqual(self.recv(sock)["code"], "invalid_proof")

    def test_vanishing_mid_message_frees_the_handshake_slot(self):
        for _ in range(3):  # more than the two allowed at once
            sock = self.tablet()
            sock.sendall((40).to_bytes(4, "little") + b"{")
            sock.close()
            wait(lambda: not self.host.pending)
        self.store.put(self.peer, self.secret, "Tab")
        conn = self.waiter()
        self.assertEqual(self.auth(self.tablet())["type"], "session_ready")
        wait(lambda: conn.stream is not None)

    def test_the_same_tablet_reconnects_after_its_session_closes(self):
        self.store.put(self.peer, self.secret, "Tab")
        for _ in range(3):
            conn = self.waiter()
            sock = self.tablet()
            self.assertEqual(self.auth(sock)["type"], "session_ready")
            wait(lambda: conn.stream is not None)
            conn.close()
            self.assertEqual(sock.recv(1), b"")
            wait(lambda: self.host.slot is None)

    def test_listener_survives_a_thread_that_cannot_start(self):
        real = threading.Thread.start

        def fail(thread):
            if thread.name.startswith("OtterStreamIO"):
                raise RuntimeError("can't start new thread")
            real(thread)

        with patch.object(threading.Thread, "start", fail):
            with socket.create_connection((LO.address, self.host.port), timeout=3) as raw:
                try:
                    self.assertEqual(raw.recv(1), b"")
                except ConnectionResetError:
                    pass
        self.assertFalse(self.host.pending)
        self.assertEqual(self.auth(self.tablet())["code"], "revoked")

    def test_failing_ui_callback_does_not_end_the_wifi_worker(self):
        controller = HostController(Mock(side_effect=RuntimeError("closed window")))
        self.addCleanup(controller.close)
        service = controller.wifi
        service.inventory = lambda: []
        service.command("interface", "lo")
        wait(lambda: service.last and service.last["interface"] == "lo")
        service.command("interface", "")
        wait(lambda: service.last["interface"] == "")
        self.assertTrue(service.worker.is_alive())

    def pin_request(self, code, pin=None, replace=False):
        sock = self.tablet()
        send(sock, c.message("pin_pair_start", peer_id=self.peer))
        ch = self.recv(sock)
        if ch["type"] == "error":
            return sock, ch
        if replace:
            self.host.invite()
        mac = c.pin_mac(
            code,
            pin or self.identity.pin,
            c.b64decode(self.peer),
            c.b64decode(ch["session_id"]),
            c.b64decode(ch["nonce"]),
        )
        send(
            sock,
            c.message(
                "pin_pair_request",
                peer_id=self.peer,
                secret=c.b64encode(self.secret),
                label="Tablet",
                mac=c.b64encode(mac),
            ),
        )
        return sock, self.recv(sock)

    def test_pin_lockout_and_replacement(self):
        self.host.invite()
        self.assertEqual(
            self.pin_request(self.host.status()["pin_code"], replace=True)[1]["code"],
            "expired_invitation",
        )
        wait(lambda: not self.host.pending)
        code = self.host.status()["pin_code"]
        qr = self.host.status()["invitation"]
        self.assertRegex(code, r"^[0-9]{6}$")
        wrong = "000001" if code == "000000" else "000000"
        for i in range(5):
            self.assertEqual(self.host.status()["invitation"], qr)
            result = self.pin_request(code, bytes(32)) if not i else self.pin_request(wrong)
            self.assertEqual(result[1]["code"], "invalid_token")
            wait(lambda: not self.host.pending)
        self.assertFalse(self.host.status()["pin_code"])
        self.assertFalse(self.host.status()["invitation"])
        self.assertEqual(self.pin_request(code)[1]["code"], "expired_invitation")

    def test_pin_retry_approve_and_reconnect(self):
        self.host.invite()
        code = self.host.status()["pin_code"]
        sock, result = self.pin_request(code)
        self.assertEqual(result["type"], "pair_pending")
        sock.close()
        wait(lambda: not self.host.pending)
        sock, result = self.pin_request(code)
        self.assertEqual(result["type"], "pair_pending")
        self.assertFalse(self.store.peers())
        self.host.decide(self.host.status()["approval"], True)
        self.assertEqual(self.recv(sock)["type"], "pair_accepted")
        self.assertEqual(self.store.secret(self.peer), self.secret)
        conn = self.waiter()
        self.assertEqual(self.auth(self.tablet())["type"], "session_ready")
        wait(lambda: self.host.waiter is None and conn.stream is not None)

    def test_invalid_proof_rate_limit(self):
        self.store.put(self.peer, self.secret, "Tab")
        for index in range(6):
            result = self.auth(self.tablet(), False)
            self.assertEqual(result["code"], "invalid_proof" if index < 5 else "rate_limited")
            wait(lambda: not self.host.pending)

    def test_stalled_tls_and_premature_media(self):
        with socket.create_connection((LO.address, self.host.port), timeout=3) as raw:
            self.assertEqual(raw.recv(1), b"")
        sock = self.tablet()
        sock.sendall(HELLO)
        self.assertEqual(self.recv(sock)["code"], "protocol_error")

    def test_interface_loss_rebind_and_disable(self):
        nics = [LO]
        service = WifiService(Mock(), lambda: list(nics), self.store)
        service.port = self.host.port
        # The preferred port is deliberately occupied. Check the diagnostic as well as fallback.
        with (
            patch("otter_sidecar.network.service.Discovery"),
            patch("sys.stderr", new_callable=io.StringIO) as errors,
        ):
            try:
                service.command("sharing", True)
                wait(lambda: service.listener)
                listener = service.listener
                self.assertNotEqual(listener.port, self.host.port)
                self.assertIn("Wi-Fi bind failed:", errors.getvalue())
                service.command("invite")
                wait(lambda: listener.status()["invitation"])
                nics.clear()
                service.command("interface", "lo")
                wait(listener.stop.is_set)
                self.assertFalse(listener.status()["invitation"])
                with self.assertRaises(ConnectionError):
                    service.connection(None)
                nics.append(LO)
                service.command("interface", "")
                wait(lambda: service.listener)
                rebound = service.listener
                service.command("sharing", False)
                wait(rebound.stop.is_set)
            finally:
                service.close(True)
        self.assertFalse(service.worker.is_alive())

    def test_only_a_change_of_the_served_network_rebinds(self):
        docker = Interface("docker0", "172.17.0.1", 16, excluded=True)
        veth = Interface("veth0", "169.254.7.1", 16, excluded=True)
        other = Interface("eth9", "192.168.77.1", 24)
        # Automatic ignores excluded networks; a chosen network ignores every other one.
        for selected, unrelated in (("", (docker, veth)), ("lo", (docker, other))):
            with (
                self.subTest(selected=selected),
                patch("otter_sidecar.network.service.Discovery"),
                patch("otter_sidecar.network.service.time") as clock,
            ):
                clock.monotonic.return_value = 0
                nics = [LO]
                service = WifiService(Mock(), lambda: list(nics), self.store)
                service.port, service.selected = 0, selected

                def refresh(*current):
                    nics[:] = current
                    clock.monotonic.return_value += 16
                    wait(lambda: service.nics == list(current))

                try:
                    service.command("sharing", True)
                    wait(lambda: service.listener)
                    listener = service.listener
                    service.command("invite")
                    wait(lambda: listener.status()["invitation"])
                    invitation = listener.status()["invitation"]
                    for current in ((LO, *unrelated), (LO, unrelated[0]), (LO,)):
                        refresh(*current)
                        names = sorted(nic.name for nic in current)
                        wait(lambda: service.last["interfaces"] == names)
                        self.assertIs(service.listener, listener)
                        self.assertFalse(listener.stop.is_set())
                        self.assertEqual(listener.status()["invitation"], invitation)
                    refresh(Interface("lo", "127.0.0.2", 8))
                    wait(lambda: service.listener not in (None, listener))
                    self.assertTrue(listener.stop.is_set())
                finally:
                    service.close(True)

    def test_live_video_heartbeat_loss_closes_capture_and_slot(self):
        from otter_sidecar.application.streaming import StreamingSession
        from otter_sidecar.domain.model import Options, TransportConfig

        self.store.put(self.peer, self.secret, "Tab")
        capture = Mock()
        capture.prepare.return_value = Video(1280, 800, 30, 8)
        session = StreamingSession(
            Options(transport=TransportConfig("wifi")),
            self.stop,
            Mock(),
            None,
            lambda *args: capture,
            lambda _: WifiConnection(self.host),
        )

        def frames():
            yield [b"\x67a", b"\x68b", b"\x65c"]
            session.stop.wait(10)

        capture.frames.side_effect = frames
        errors = []

        def run():
            try:
                session.run()
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(self.stop.set)
        wait(lambda: self.host.waiter)
        sock = self.tablet()
        self.assertEqual(self.auth(sock)["type"], "session_ready")
        sock.sendall(HELLO)
        self.assertEqual([read_packet(sock, self.stop)[0] for _ in range(3)], [16, 2, 3])
        ping = c.ping(9, 1)
        sock.sendall(packet(c.PING, ping))
        self.assertEqual(read_packet(sock, self.stop), (c.PONG, ping))
        self.assertEqual(read_packet(sock, self.stop)[0], c.PING)
        thread.join(7)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(errors[0], ConnectionError)
        capture.close.assert_called_once()
        self.assertIsNone(self.host.slot)
        self.assertFalse(session.writer.thread.is_alive())

    def test_renewal_preserves_pin(self):
        store = PeerStore(MemoryVault())
        old = HostIdentity(store)
        cert = store.data["identity"]["cert"]
        store.data["identity"]["expires"] = 0
        self.assertEqual(old.pin, HostIdentity(store).pin)
        self.assertNotEqual(cert, store.data["identity"]["cert"])

    def test_adb_wire_provision_and_legacy_skip(self):
        from otter_sidecar.application.streaming import StreamingSession
        from otter_sidecar.domain.model import Options
        from otter_sidecar.transport.adb import AdbConnection

        ui = []
        service = WifiService(ui.append, store=self.store)
        service.listener = self.host
        service.enabled = True
        service.identity = self.identity
        server, tablet = socket.socketpair()
        self.addCleanup(tablet.close)
        self.addCleanup(server.close)
        server.settimeout(0.2)
        tablet.settimeout(0.2)
        adb = Mock(spec=AdbConnection)
        adb.connect.return_value = server
        capture = Mock()
        capture.prepare.return_value = Video(1280, 800, 30, 8)
        session = StreamingSession(
            Options(), self.stop, Mock(), lambda _: adb, lambda *args: capture, wifi=service
        )

        def frames():
            yield [b"\x67a", b"\x68b", b"\x65c"]
            session.stop.wait(5)

        capture.frames.side_effect = frames
        thread = threading.Thread(target=session.run, daemon=True)
        thread.start()
        self.addCleanup(self.stop.set)
        tablet.sendall(HELLO)

        def receive_media():
            return read_packet(tablet, self.stop, time.monotonic() + 2)

        kind, caps = receive_media()
        adb.verify.assert_called_once()
        self.assertEqual(kind, 16)
        self.assertTrue(caps[3] & 32)
        self.assertEqual([receive_media()[0] for _ in range(2)], [2, 3])
        # Legacy clients send no offer, even with the host switch on.
        service.handle("provision")
        with self.assertRaises(socket.timeout):
            tablet.recv(1)
        tablet.sendall(packet(c.WIFI_OFFER, c.wifi_offer("Tablet")))
        wait(lambda: service.usb)
        service.publish()
        service.handle("provision", ui[-1]["usbToken"])
        kind, body = receive_media()
        self.assertEqual(kind, c.WIFI_PROVISION)
        data = c.parse_control(kind, body)
        self.assertFalse(self.store.peers())
        reply = c.wifi_provision_result(c.b64decode(data["peerId"]), 0)
        tablet.sendall(packet(c.WIFI_PROVISION_RESULT, reply))
        wait(self.store.peers)
        self.assertEqual(self.store.secret(data["peerId"]), c.b64decode(data["secret"]))
        self.stop.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(service.usb)

    def test_usb_explicit_only_and_confirmed_before_trusting(self):
        ui = []
        service = WifiService(ui.append, store=self.store)
        session = Mock()
        service.offer(session, "Tablet")
        service.handle("provision", None)
        session.provision.assert_not_called()
        service.listener = self.host
        service.identity = self.identity
        service.publish()
        service.handle("provision", "stale")
        session.provision.assert_not_called()
        service.handle("provision", ui[-1]["usbToken"])
        body = session.provision.call_args.args[0]
        provision = c.parse_control(c.WIFI_PROVISION, body)
        service.result(session, dict(status=0, peerId=self.peer))
        self.assertFalse(self.store.peers())
        service.result(session, dict(status=0, peerId=provision["peerId"]))
        self.assertEqual(self.store.secret(provision["peerId"]), c.b64decode(provision["secret"]))
        service.end_usb(session)
        service.handle("provision", None)
        self.assertEqual(session.provision.call_count, 1)

    def test_bridge_does_not_record_invitation_or_proof_secret(self):
        stdout = io.StringIO()
        bridge = NdjsonHostBridge(io.StringIO(), stdout)
        controller = bridge._controller
        self.addCleanup(controller.close)
        service = controller.wifi
        service.listener = self.host
        service.store = self.store
        req = self.request()
        service.publish()
        self.assertIn(
            req["token"],
            c.b64decode(json.loads(stdout.getvalue())["wifi"]["invitation"].split(":")[1]).decode(),
        )
        self.pair(self.tablet(), req)
        service.publish()
        self.assertNotIn(req["secret"], stdout.getvalue())
        controller.log.add("otter-pair:" + req["token"])
        controller.log.add("pin_code=012345")
        controller.log.add("secret=" + req["secret"])
        log = controller.diagnostics(controller.options)
        for item in ("012345", "otter-pair:", req["secret"], req["token"]):
            self.assertNotIn(item, log)


def secret_service(locked=False, unlocks=True, entry=None):
    """libsecret as SecretVault sees it. A dismissed prompt unlocks nothing and raises nothing."""
    api = Mock()
    collection = api.Collection.for_alias_sync.return_value
    collection.get_locked.return_value = locked
    service = api.Service.get_sync.return_value
    service.unlock_sync.return_value = (1, [collection]) if unlocks else (0, [])
    api.password_lookup_sync.return_value = json.dumps(entry) if entry else None
    return api


class SecretVaultTests(unittest.TestCase):
    def test_enabled_status_leaves_quarantined_peers_untouched(self):
        api = secret_service(entry={"peers": {"a": {"label": "Tab", "pending": True}}})
        store = self.open(api)
        service = WifiService(Mock(), lambda: [], store)
        service.enabled = True
        for locked in (False, True):
            api.Collection.for_alias_sync.return_value.get_locked.return_value = locked
            service.handle("status")
            service.publish()
            self.assertEqual(service.last["peers"], [])
            self.assertEqual(store.quarantine, {"a"})
            api.Service.get_sync.return_value.unlock_sync.assert_not_called()
            api.password_store_sync.assert_not_called()

    def test_status_never_unlocks_or_writes(self):
        for locked, existing in ((True, False), (False, False), (False, True)):
            api = secret_service(locked=locked, unlocks=False)
            collection = api.Collection.for_alias_sync.return_value
            item = Mock()
            item.get_secret.return_value.get_text.return_value = json.dumps(self.ENTRY)
            collection.search_sync.return_value = [item] if existing else []
            modules = {"gi": Mock(), "gi.repository": Mock(Secret=api)}
            service = WifiService(Mock(), lambda: [])
            with patch.dict(sys.modules, modules), patch.object(sys, "platform", "linux"):
                service.handle("status")
                service.publish()
                self.assertIsNone(service.store)
                self.assertEqual(
                    service.last["peers"], [{"id": "a", "label": "Tab"}] if existing else []
                )
                api.Service.get_sync.return_value.unlock_sync.assert_not_called()
                api.password_lookup_sync.assert_not_called()
                api.password_store_sync.assert_not_called()
                if locked:
                    collection.search_sync.assert_not_called()

    ENTRY = {"peers": {"a": {"label": "Tab", "secret": c.b64encode(bytes(32))}}}

    def open(self, api):
        modules = {"gi": Mock(), "gi.repository": Mock(Secret=api)}
        with patch.dict(sys.modules, modules), patch.object(sys, "platform", "linux"):
            return platform_store()

    def test_dismissed_unlock_never_touches_the_keyring(self):
        api = secret_service(locked=True, unlocks=False)
        store = self.open(api)
        self.assertIsInstance(store.vault, MemoryVault)
        store.put(c.b64encode(bytes(16)), bytes(32), "Tab")
        api.password_lookup_sync.assert_not_called()
        api.password_store_sync.assert_not_called()

    def test_saved_entry_loads_without_being_written(self):
        for locked in (False, True):
            with self.subTest(locked=locked):
                api = secret_service(locked=locked, entry=self.ENTRY)
                store = self.open(api)
                self.assertIsInstance(store.vault, SecretVault)
                self.assertEqual(store.peers(), [{"id": "a", "label": "Tab"}])
                self.assertEqual(
                    api.Service.get_sync.return_value.unlock_sync.call_count, int(locked)
                )
                api.password_store_sync.assert_not_called()

    def test_empty_keyring_must_accept_an_entry(self):
        api = secret_service()
        self.assertTrue(self.open(api).vault.persistent)
        api.password_store_sync.assert_called_once()
        api.password_store_sync.return_value = False
        self.assertFalse(self.open(api).vault.persistent)

    def test_missing_service_or_collection_falls_back_to_memory(self):
        no_collection, no_service = secret_service(), secret_service()
        no_collection.Collection.for_alias_sync.return_value = None
        no_service.Service.get_sync.side_effect = RuntimeError("no D-Bus")
        for api in (no_collection, no_service):
            self.assertFalse(self.open(api).vault.persistent)
            api.password_store_sync.assert_not_called()


class NetworkTests(unittest.TestCase):
    @unittest.skipIf(hasattr(socket, "SO_EXCLUSIVEADDRUSE"), "POSIX sockets")
    def test_port_is_free_again_after_the_host_closes_first(self):
        sockets, port = bind_all([LO], 0)
        (server,) = sockets
        self.assertTrue(server.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR))
        with socket.create_connection((LO.address, port), timeout=3) as tablet:
            server.setblocking(True)
            accepted, _address = server.accept()
            accepted.close()
            self.assertEqual(tablet.recv(1), b"")
        server.close()
        again, rebound = bind_all([LO], port)
        for sock in again:
            sock.close()
        self.assertEqual(rebound, port)

    def test_subnets(self):
        self.assertTrue(Interface("eth", "192.168.1.2", 24).allows("192.168.1.3"))
        self.assertFalse(Interface("eth", "192.168.1.2", 24).allows("192.168.2.1"))
        self.assertTrue(Interface("eth", "fd00::1", 64).allows("fd00::2"))
        self.assertFalse(Interface("eth", "fd00::1", 64).allows("fd00:1::2"))

    def test_discovery_probe_reply(self):
        discovery = Discovery([LO], 27184, bytes(32), "Test", lambda: True, 0)
        self.addCleanup(discovery.close)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((LO.address, 0))
            sock.settimeout(2)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(LO.address))
            probe = c.Discovery("probe", secrets.token_bytes(8))
            sock.sendto(c.encode_discovery(probe), (c.DISCOVERY_GROUP, discovery.port))
            response = c.parse_discovery(sock.recv(512))
            self.assertEqual(
                response, c.Discovery("reply", probe.request_id, True, 27184, bytes(8), "Test")
            )

    def test_negotiation_echo_timeout_and_congestion(self):
        old = Health(0, 0)
        self.assertIsNone(old.tick(10))
        self.assertIsNone(old.receive(c.PING, bytes(12), 10))
        health = Health(3, 0)
        ping = health.tick(2)[5:]
        self.assertEqual(health.receive(c.PING, ping, 2), packet(c.PONG, ping))
        health.receive(c.PONG, ping, 2.125)
        self.assertEqual(health.rtt, 125)
        health.receive(c.PONG, ping, 6)
        self.assertRaises(TimeoutError, health.tick, 8.125)
        reports = Health(2, 0)
        for n in range(1, 4):
            reports.receive(c.RECV_REPORT, c.recv_report(12, 6, 1, 99, 5, 2000), n * 2)
            reports.tick(n * 2)
            self.assertEqual(reports.snapshot()["congested"], n == 3)

    def test_stall_aborts_and_releases_worker(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        if left.family in (socket.AF_INET, socket.AF_INET6):
            left.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        left.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        right.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        stream = SocketStream(left, send_limit=8192)
        self.addCleanup(stream.close)
        start = time.monotonic()
        with self.assertRaises(WriteStalled):
            stream.sendall(bytes(8 << 20))
        self.assertTrue(1.9 < time.monotonic() - start < 4)
        stream.close()
        self.assertFalse(stream.thread.is_alive())

    def test_blocked_video_concurrent_pong_and_idr_recovery(self):
        ready, resume = threading.Event(), threading.Event()
        wire = bytearray()

        class Slow:
            def sendall(self, data):
                if not wire:
                    ready.set()
                    resume.wait(2)
                wire.extend(data)

        stop = threading.Event()
        output = SerializedOutput(Slow())
        errors = []
        writer = WifiWriter(output, Health(3, 0), stop, errors.append)
        self.addCleanup(writer.close)
        sender = VideoSender(
            output,
            Video(1280, 800, 30, 8),
            Mock(),
            time.monotonic(),
            threading.Event(),
            packet(16, b""),
        )
        force = Mock()
        key = [b"\x67a", b"\x68b", b"\x65c"]
        dependent = [b"\x41d"]
        writer.submit(sender, key, force)
        self.assertTrue(ready.wait(1))
        writer.submit(sender, dependent, force)
        writer.control(packet(c.PONG, bytes(12)))
        writer.submit(sender, dependent, force)
        force.assert_called_once()
        resume.set()
        wait(lambda: sender.frames_sent == 1)
        writer.submit(sender, dependent, force)
        writer.submit(sender, key, force)
        wait(lambda: sender.frames_sent == 2)
        writer.close()
        self.assertFalse(errors)
        sock = Mock()
        sock.recv = io.BytesIO(wire).read
        self.assertEqual(
            [read_packet(sock, threading.Event())[0] for i in range(7)], [16, 2, 3, 19, 3, 2, 3]
        )
