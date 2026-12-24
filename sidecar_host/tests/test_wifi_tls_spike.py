"""W0b spike: loopback TLS 1.3 with an ephemeral self-signed host identity, SPKI pinning,
pair/connect exchange with the HMAC proof, and cancellation (docs/WIFI-PROTOCOL.md).

The host side here is throwaway test code; W2/W5 build the real listener. Needs the `openssl`
command to mint the ephemeral certificate (the Python standard library cannot create one).
"""

import os
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from otter_sidecar.network import contract as c
from otter_sidecar.network.adapter import SocketStream
from otter_sidecar.protocol import read_exact


def find_openssl() -> str | None:
    """Git for Windows brings openssl but leaves it off PATH, which would skip every TLS test."""
    if os.name == "nt" and not shutil.which("openssl") and (git := shutil.which("git")):
        for folder in Path(git).resolve().parents:
            if (folder / "usr/bin/openssl.exe").is_file():
                os.environ["PATH"] += os.pathsep + str(folder / "usr/bin")
                break
    return shutil.which("openssl")


OPENSSL = find_openssl()
HELLO = struct.pack("<IBHIIIHH", 19, 0x01, 1, 1920, 1200, 320, 30, 18)


def make_identity(directory: str) -> tuple[str, str, bytes]:
    key, cert = os.path.join(directory, "key.pem"), os.path.join(directory, "cert.pem")
    subprocess.run(
        [
            OPENSSL,
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-days",
            "3650",
            "-subj",
            "/CN=Otter Host",
            "-sha256",
        ],
        check=True,
        capture_output=True,
    )
    with open(cert, encoding="ascii") as handle:
        der = ssl.PEM_cert_to_DER_cert(handle.read())
    return cert, key, c.spki_pin(der)


def server_context(cert: str, key: str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(cert, key)
    context.num_tickets = 0  # no resumption, so no early data: every connection re-authenticates
    return context


def client_context() -> ssl.SSLContext:
    # Chain/name validation is replaced by the exact SPKI pin check right after the handshake,
    # before any application byte is sent (the Android/Swift clients do it inside the handshake).
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class PinMismatch(Exception):
    pass


def send(sock, obj):
    sock.sendall(c.encode_message(obj))


def receive(sock, stop, deadline=None):
    (length,) = struct.unpack("<I", read_exact(sock, 4, stop, deadline))
    return c.parse_message(read_exact(sock, c.check_frame_length(length), stop, deadline))


class SpikeHost:
    """Minimal host: one invitation, a peer table, strict state order, single stream slot."""

    def __init__(self, cert, key, pin):
        self.context, self.pin = server_context(cert, key), pin
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.settimeout(0.1)
        self.peers: dict[bytes, bytes] = {}
        self.invitation = (secrets.token_bytes(16), secrets.token_bytes(32))
        self.stop = threading.Event()
        self.outcomes: list[str] = []
        self.received_any_message = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(5)
        self.listener.close()

    def serve(self):
        while not self.stop.is_set():
            try:
                raw, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with raw:
                try:
                    raw.settimeout(5)
                    with self.context.wrap_socket(raw, server_side=True) as tls:
                        self.outcomes.append(self.session(tls))
                except (OSError, InterruptedError, c.ContractError) as error:
                    # ssl.SSLError, ConnectionError and TimeoutError are OSErrors.
                    self.outcomes.append(f"closed:{type(error).__name__}")

    def session(self, tls) -> str:
        assert tls.version() == "TLSv1.3"
        tls.settimeout(0.1)
        deadline = time.monotonic() + 5
        tls.sendall(c.preface(c.FEATURE_HEARTBEAT))
        try:
            peer_preface = c.parse_preface(read_exact(tls, 8, self.stop, deadline))
        except c.ContractError as error:
            if error.code == "incompatible_version":
                send(tls, c.message("error", code="incompatible_version"))
            return error.code
        first = receive(tls, self.stop, deadline)
        self.received_any_message.set()
        if first["type"] == "pair_request":
            invitation_id, token = self.invitation
            if c.b64decode(first["invitation_id"]) != invitation_id:
                send(tls, c.message("error", code="expired_invitation"))
                return "expired_invitation"
            if not secrets.compare_digest(c.b64decode(first["token"]), token):
                send(tls, c.message("error", code="invalid_token"))
                return "invalid_token"
            send(tls, c.message("pair_pending"))
            self.peers[c.b64decode(first["peer_id"])] = c.b64decode(first["secret"])  # "approved"
            self.invitation = (b"", b"")  # consumed
            send(tls, c.message("pair_accepted"))
            first = receive(tls, self.stop, deadline)
        if first["type"] != "connect_request":
            send(tls, c.message("error", code="protocol_error"))
            return "protocol_error"
        peer_id = c.b64decode(first["peer_id"])
        if peer_id not in self.peers:
            send(tls, c.message("error", code="revoked"))
            return "revoked"
        session_id, nonce = secrets.token_bytes(16), secrets.token_bytes(32)
        send(
            tls,
            c.message("challenge", session_id=c.b64encode(session_id), nonce=c.b64encode(nonce)),
        )
        proof = receive(tls, self.stop, deadline)
        if proof["type"] != "proof":
            send(tls, c.message("error", code="protocol_error"))
            return "protocol_error"
        mac = c.b64decode(proof["mac"])
        if not c.verify_proof(self.peers[peer_id], self.pin, peer_id, session_id, nonce, mac):
            send(tls, c.message("error", code="invalid_proof"))
            return "invalid_proof"
        send(tls, c.message("session_ready"))
        features = peer_preface.features & c.FEATURE_HEARTBEAT
        kind_length = read_exact(tls, 5, self.stop, deadline)
        body = read_exact(tls, struct.unpack("<I", kind_length[:4])[0] - 1, self.stop, deadline)
        return f"streaming:{kind_length[4]}:{len(body)}:{features}"


class SpikeTablet:
    def __init__(self, port, pin):
        self.port, self.pin = port, pin

    def connect(self):
        raw = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        tls = client_context().wrap_socket(raw)
        if tls.version() != "TLSv1.3" or c.spki_pin(tls.getpeercert(binary_form=True)) != self.pin:
            tls.close()
            raise PinMismatch()
        tls.sendall(c.preface(c.FEATURE_HEARTBEAT | c.FEATURE_RECV_REPORT))
        stop = threading.Event()
        negotiated = c.parse_preface(read_exact(tls, 8, stop)).features
        return tls, stop, negotiated

    def authenticate(self, tls, stop, peer_id, secret, *, replay_mac=None):
        send(tls, c.message("connect_request", peer_id=c.b64encode(peer_id)))
        reply = receive(tls, stop)
        if reply["type"] != "challenge":
            return reply, None
        session_id, nonce = c.b64decode(reply["session_id"]), c.b64decode(reply["nonce"])
        mac = replay_mac or c.proof_mac(secret, self.pin, peer_id, session_id, nonce)
        send(tls, c.message("proof", mac=c.b64encode(mac)))
        return receive(tls, stop), mac


@unittest.skipUnless(OPENSSL, "openssl command needed to mint an ephemeral certificate")
class WifiTlsSpikeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.cert, cls.key, cls.pin = make_identity(cls.directory.name)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        self.host = SpikeHost(self.cert, self.key, self.pin)
        self.peer_id, self.secret = secrets.token_bytes(16), secrets.token_bytes(32)

    def tearDown(self):
        self.host.close()

    def wait_outcomes(self, count):
        deadline = time.monotonic() + 5
        while len(self.host.outcomes) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        return self.host.outcomes

    def test_pair_then_connect_and_stream_with_exact_pin(self):
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, features = tablet.connect()
        with tls:
            self.assertEqual(features, c.FEATURE_HEARTBEAT)  # host offered heartbeat only
            invitation_id, token = self.host.invitation
            send(
                tls,
                c.message(
                    "pair_request",
                    invitation_id=c.b64encode(invitation_id),
                    token=c.b64encode(token),
                    peer_id=c.b64encode(self.peer_id),
                    secret=c.b64encode(self.secret),
                    label="Spike Tab",
                ),
            )
            self.assertEqual(receive(tls, stop)["type"], "pair_pending")
            self.assertEqual(receive(tls, stop)["type"], "pair_accepted")
            reply, _ = tablet.authenticate(tls, stop, self.peer_id, self.secret)
            self.assertEqual(reply, c.message("session_ready"))
            tls.sendall(HELLO)  # the media protocol starts unchanged
            self.assertEqual(self.wait_outcomes(1), [f"streaming:1:18:{c.FEATURE_HEARTBEAT}"])

    def test_saved_peer_reconnects_with_fresh_proof_each_time(self):
        self.host.peers[self.peer_id] = self.secret
        tablet = SpikeTablet(self.host.port, self.pin)
        macs = []
        for _ in range(2):
            tls, stop, _ = tablet.connect()
            with tls:
                reply, mac = tablet.authenticate(tls, stop, self.peer_id, self.secret)
                self.assertEqual(reply["type"], "session_ready")
                macs.append(mac)
                tls.sendall(HELLO)
        self.assertNotEqual(macs[0], macs[1])  # fresh nonce/session per connection
        self.assertEqual(self.wait_outcomes(2), [f"streaming:1:18:{c.FEATURE_HEARTBEAT}"] * 2)

    def test_mismatched_pin_stops_before_any_credential_is_sent(self):
        wrong = bytes(b ^ 0xFF for b in self.pin)
        with self.assertRaises(PinMismatch):
            SpikeTablet(self.host.port, wrong).connect()
        self.wait_outcomes(1)
        self.assertFalse(self.host.received_any_message.is_set())

    def test_wrong_secret_is_rejected_with_invalid_proof(self):
        self.host.peers[self.peer_id] = self.secret
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, _ = tablet.connect()
        with tls:
            reply, _ = tablet.authenticate(tls, stop, self.peer_id, secrets.token_bytes(32))
        self.assertEqual(reply, c.message("error", code="invalid_proof"))
        self.assertEqual(self.wait_outcomes(1), ["invalid_proof"])

    def test_replayed_proof_is_rejected(self):
        self.host.peers[self.peer_id] = self.secret
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, _ = tablet.connect()
        with tls:
            _, mac = tablet.authenticate(tls, stop, self.peer_id, self.secret)
            tls.sendall(HELLO)
        tls, stop, _ = tablet.connect()
        with tls:
            reply, _ = tablet.authenticate(tls, stop, self.peer_id, self.secret, replay_mac=mac)
        self.assertEqual(reply["code"], "invalid_proof")

    def test_unknown_peer_and_wrong_token_are_refused(self):
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, _ = tablet.connect()
        with tls:
            reply, _ = tablet.authenticate(tls, stop, self.peer_id, self.secret)
        self.assertEqual(reply["code"], "revoked")
        tls, stop, _ = tablet.connect()
        with tls:
            invitation_id, _ = self.host.invitation
            send(
                tls,
                c.message(
                    "pair_request",
                    invitation_id=c.b64encode(invitation_id),
                    token=c.b64encode(secrets.token_bytes(32)),
                    peer_id=c.b64encode(self.peer_id),
                    secret=c.b64encode(self.secret),
                    label="Spike Tab",
                ),
            )
            self.assertEqual(receive(tls, stop)["code"], "invalid_token")

    def test_media_before_session_ready_closes_the_connection(self):
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, _ = tablet.connect()
        with tls:
            tls.sendall(HELLO)
        outcome = self.wait_outcomes(1)[0]
        self.assertEqual(outcome, "closed:ContractError")

    def test_blocked_auth_read_cancels_promptly(self):
        tablet = SpikeTablet(self.host.port, self.pin)
        tls, stop, _ = tablet.connect()
        with tls:
            failure = []

            def wait():
                try:
                    receive(tls, stop)
                except InterruptedError:
                    failure.append("cancelled")

            reader = threading.Thread(target=wait)
            tls.settimeout(0.05)
            reader.start()
            time.sleep(0.2)
            started = time.monotonic()
            stop.set()
            reader.join(2)
            self.assertEqual(failure, ["cancelled"])
            self.assertLess(time.monotonic() - started, 0.5)

    def test_closing_the_socket_aborts_a_stalled_tls_handshake(self):
        # A peer that opens TCP and never speaks TLS must not pin the accept thread forever.
        listener = socket.create_server(("127.0.0.1", 0))
        with listener:
            client = socket.create_connection(listener.getsockname())
            raw, _ = listener.accept()
            tls = server_context(self.cert, self.key).wrap_socket(
                raw, server_side=True, do_handshake_on_connect=False
            )
            stream = SocketStream(tls)
            errors = []

            def handshake():
                try:
                    stream.wait_ready(10)
                except (OSError, ssl.SSLError) as error:
                    errors.append(error)

            worker = threading.Thread(target=handshake)
            worker.start()
            time.sleep(0.2)
            started = time.monotonic()
            stream.close()
            worker.join(2)
            client.close()
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertLess(time.monotonic() - started, 1)


if __name__ == "__main__":
    unittest.main()
