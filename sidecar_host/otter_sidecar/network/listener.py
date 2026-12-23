"""TLS admission, one-use pairing reservations and a single non-preemptible stream slot."""

import hmac
import secrets
import select
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from ..protocol.packets import read_exact
from . import contract as c
from .adapter import SocketStream


class Refused(Exception):
    pass


@dataclass
class Reservation:
    invitation: c.Invitation = field(repr=False)
    code: str = field(default_factory=lambda: f"{secrets.randbelow(1_000_000):06d}", repr=False)
    pin_failures: int = 0
    request: dict | None = field(default=None, repr=False)
    decision: str | None = None


def send(stream, kind, **fields):
    stream.sendall(c.encode_message(c.message(kind, **fields)))
    stream.drain()


def bind_all(nics, port):
    sockets = {}
    try:
        for nic in nics:
            v6 = nic.ip.version == 6
            sock = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
            sockets[sock] = nic
            if v6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # A connection this host closed holds the port in TIME_WAIT for a minute.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            address = (nic.address, port)
            if v6 and nic.ip.is_link_local:
                address += (0, nic.scope or socket.if_nametoindex(nic.name))
            sock.bind(address)
            port = sock.getsockname()[1]
            sock.listen(8)
            sock.setblocking(False)
        return sockets, port
    except OSError:
        for sock in sockets:
            sock.close()
        raise


class WifiListener:
    def __init__(
        self, identity, store, nics, label, port=c.PREFERRED_TCP_PORT, timeout=10, clock=time.time
    ):
        self.identity, self.store, self.label = identity, store, c.check_label(label)
        self.timeout, self.clock = timeout, clock
        self.cv = threading.Condition()
        self.stop = threading.Event()
        self.offer = None
        self.pending = {}
        self.failures = deque(maxlen=1024)
        self.slot = None
        self.waiter = None
        if not nics:
            raise OSError()
        try:
            self.sockets, self.port = bind_all(nics, port)
        except OSError:
            if not port:
                raise
            self.sockets, self.port = bind_all(nics, 0)
        self.endpoints = tuple(c.Endpoint(n.address, self.port) for n in nics)[:8]
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def _current(self):
        if self.offer and self.clock() >= self.offer.invitation.expires:
            self.offer.decision = "rejected"
            self.offer = None
            self.cv.notify_all()
        return self.offer

    def invite(self):
        with self.cv:
            self.cancel()
            self.offer = Reservation(
                c.Invitation(
                    secrets.token_bytes(16),
                    secrets.token_bytes(32),
                    self.identity.pin,
                    self.endpoints,
                    int(self.clock()) + 120,
                    self.label,
                )
            )
            return c.encode_invitation(self.offer.invitation)

    def cancel(self):
        with self.cv:
            if self.offer:
                self.offer.decision = "rejected"
                self.offer = None
                self.cv.notify_all()

    def status(self):
        with self.cv:
            offer = self._current()
            pending = offer.request if offer else None
            return dict(
                pin_code=offer.code if offer and not pending else "",
                invitation=c.encode_invitation(offer.invitation) if offer and not pending else "",
                approval=c.b64encode(offer.invitation.id) if pending else "",
                pending=pending["label"] if pending else "",
                expires=offer.invitation.expires if offer and not pending else 0,
                activePeer=self.slot[0] if self.slot else "",
            )

    def decide(self, approval, approve):
        with self.cv:
            offer = self._current()
            if not offer or not offer.request or c.b64encode(offer.invitation.id) != approval:
                return
            req = offer.request
            if approve:
                self.store.put(req["peer_id"], c.b64decode(req["secret"], 32), req["label"])
                offer.decision = "ok"
                self.offer = None
                self.cv.notify_all()
            else:
                self.cancel()

    def disconnect(self, peer=None):
        with self.cv:
            if self.slot and (peer is None or peer == self.slot[0]):
                self.slot[1].shutdown()
            for stream, (address, claimed) in self.pending.items():
                if peer is not None and claimed == peer:
                    stream.shutdown()

    def revoke(self, peer):
        with self.cv:
            self.store.revoke(peer)
            self.disconnect(peer)

    def close(self):
        with self.cv:
            self.stop.set()
            self.cancel()
            self.disconnect()
            for stream in self.pending:
                stream.shutdown()
            self.cv.notify_all()
        self.thread.join(1)

    def _accept(self):
        try:
            while not self.stop.is_set():
                for sock in select.select(list(self.sockets), [], [], 0.2)[0]:
                    try:
                        raw, addr = sock.accept()
                        ip = addr[0]
                        with self.cv:
                            if (
                                self.stop.is_set()
                                or not self.sockets[sock].allows(ip)
                                or len(self.pending) >= 8
                                or sum(a == ip for a, p in self.pending.values()) >= 2
                            ):
                                raw.close()
                                continue
                            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                            tls = self.identity.context.wrap_socket(
                                raw, server_side=True, do_handshake_on_connect=False
                            )
                            stream = SocketStream(
                                tls, send_limit=65536, receive_limit=65536, write_timeout=2
                            )
                            self.pending[stream] = (ip, None)
                            threading.Thread(
                                target=self._serve, args=(stream, ip), daemon=True
                            ).start()
                    except OSError:
                        continue
        finally:
            for sock in self.sockets:
                sock.close()

    def _receive(self, stream, expected):
        deadline = time.monotonic() + self.timeout
        length = int.from_bytes(read_exact(stream, 4, self.stop, deadline), "little")
        request = c.parse_message(
            read_exact(stream, c.check_frame_length(length), self.stop, deadline)
        )
        if request["type"] not in expected:
            raise Refused("protocol_error")
        return request

    def _pin_opening(self, peer):
        offer = self._current()
        if not offer:
            raise Refused("expired_invitation")
        if offer.request and offer.request["peer_id"] != peer:
            raise Refused("busy")
        return offer

    def _pair(self, stream, req):
        opening = None
        if req["type"] == "pin_pair_start":
            peer = req["peer_id"]
            with self.cv:
                opening = self._pin_opening(peer)
            session, nonce = secrets.token_bytes(16), secrets.token_bytes(32)
            send(stream, "challenge", session_id=c.b64encode(session), nonce=c.b64encode(nonce))
            req = self._receive(stream, {"pin_pair_request"})
            if req["peer_id"] != peer:
                raise Refused("protocol_error")
            expected = c.pin_mac(
                opening.code, self.identity.pin, c.b64decode(peer, 16), session, nonce
            )
        with self.cv:
            offer = self._current()
            if not offer or self.stop.is_set():
                raise Refused("expired_invitation")
            if opening:
                if offer is not opening:
                    raise Refused("expired_invitation")
                self._pin_opening(peer)
                if not hmac.compare_digest(expected, c.b64decode(req["mac"], 32)):
                    offer.pin_failures += 1
                    if offer.pin_failures >= 5:
                        self.cancel()
                    raise Refused("invalid_token")
            elif req["invitation_id"] != c.b64encode(offer.invitation.id):
                raise Refused("expired_invitation")
            elif not hmac.compare_digest(offer.invitation.token, c.b64decode(req["token"], 32)):
                raise Refused("invalid_token")
            if offer.request and (
                offer.request["peer_id"] != req["peer_id"]
                or not hmac.compare_digest(offer.request["secret"], req["secret"])
            ):
                raise Refused("busy")
            if self.store.secret(req["peer_id"]) is not None:
                raise Refused("rejected")
            offer.request = offer.request or req
        send(stream, "pair_pending")
        while True:
            with self.cv:
                self._current()
                if stream.pending_input:
                    raise Refused("protocol_error")
                if offer.decision:
                    if offer.decision != "ok":
                        raise Refused(offer.decision)
                    break
            try:
                if not stream.recv(1):
                    raise ConnectionError()
                raise Refused("protocol_error")
            except socket.timeout:
                pass
        send(stream, "pair_accepted")

    def _authenticate(self, stream, ip):
        stream.wait_ready(self.timeout)
        stream.settimeout(min(0.1, self.timeout))
        stream.sendall(c.preface(c.KNOWN_FEATURES))
        stream.drain()
        features = c.parse_preface(
            read_exact(stream, 8, self.stop, time.monotonic() + self.timeout)
        ).features
        with self.cv:
            if sum(a == ip and time.monotonic() - at < 60 for a, p, at in self.failures) >= 20:
                raise Refused("rate_limited")
        request = self._receive(stream, {"pin_pair_start", "pair_request", "connect_request"})
        if request["type"] in ("pin_pair_start", "pair_request"):
            self._pair(stream, request)
            request = self._receive(stream, {"connect_request"})
        peer = request["peer_id"]
        with self.cv:
            self.pending[stream] = (ip, peer)
            if sum(p == peer and time.monotonic() - at < 60 for a, p, at in self.failures) >= 5:
                raise Refused("rate_limited")
            secret = self.store.secret(peer)
            if not secret:
                raise Refused("revoked")
        session, nonce = secrets.token_bytes(16), secrets.token_bytes(32)
        send(stream, "challenge", session_id=c.b64encode(session), nonce=c.b64encode(nonce))
        proof = self._receive(stream, {"proof"})
        if not c.verify_proof(
            secret,
            self.identity.pin,
            c.b64decode(peer, 16),
            session,
            nonce,
            c.b64decode(proof["mac"], 32),
        ):
            raise Refused("invalid_proof")
        with self.cv:
            if self.stop.is_set() or self.store.secret(peer) != secret:
                raise Refused("revoked")
            if self.slot or not self.waiter or self.waiter.cancelled:
                raise Refused("busy")
            if stream.pending_input:
                raise Refused("protocol_error")
            self.slot = (peer, stream)
            owner = self.waiter
        try:
            send(stream, "session_ready")
            with self.cv:
                if (
                    self.stop.is_set()
                    or self.waiter is not owner
                    or owner.cancelled
                    or self.store.secret(peer) != secret
                ):
                    raise ConnectionError()
                owner.stream = stream
                owner.features = features
                self.cv.notify_all()
        except Exception:
            with self.cv:
                self.slot = None
            raise

    def _serve(self, stream, ip):
        handed = False
        try:
            self._authenticate(stream, ip)
            handed = True
        except (c.ContractError, Refused) as exc:
            code = exc.code if isinstance(exc, c.ContractError) else exc.args[0]
            if code in ("invalid_token", "invalid_proof", "protocol_error", "revoked"):
                with self.cv:
                    self.failures.append((ip, self.pending[stream][1], time.monotonic()))
            if code in c.ERROR_CODES:
                try:
                    send(
                        stream,
                        "error",
                        code=code,
                        **(
                            {"retry_after_ms": 2000 if code == "busy" else 60000}
                            if code in ("busy", "rate_limited")
                            else {}
                        ),
                    )
                except OSError:
                    pass
        except OSError:
            pass
        finally:
            with self.cv:
                self.pending.pop(stream, None)
            if not handed:
                stream.close()
