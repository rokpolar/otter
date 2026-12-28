"""TLS admission, one-use pairing reservations and a single non-preemptible stream slot."""

import hmac
import secrets
import select
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace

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


def routable(nics):
    # Invitations cannot carry the receiving device's IPv6 zone.
    return [n for n in nics if not (n.ip.version == 6 and n.ip.is_link_local)]


def bind_all(nics, port):
    sockets = {}
    failure = OSError("No available interface")
    for nic in nics:
        sock = None
        try:
            v6 = nic.ip.version == 6
            sock = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
            if v6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            address = (nic.address, port)
            if v6 and nic.ip.is_link_local:
                address += (0, nic.scope or socket.if_nametoindex(nic.name))
            sock.bind(address)
            sock.listen(8)
            sock.setblocking(False)
            port = sock.getsockname()[1]
            sockets[sock] = nic
        except OSError as error:
            failure = error
            if sock is not None:
                sock.close()
            print(f"Wi-Fi bind failed: {type(error).__name__} ({error.errno})", file=sys.stderr)
    if not routable(sockets.values()):
        for sock in sockets:
            sock.close()
        raise failure
    return sockets, port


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
        self.saving = set()
        self.pairing_replies = set()
        self._polling = None
        self.slot = None
        self.waiter = None
        if not nics:
            raise OSError()
        try:
            self.sockets, self.port = bind_all(nics, port)
        except OSError:
            if not port:
                raise
            if port == c.PREFERRED_TCP_PORT:
                time.sleep(1.25)
                try:
                    self.sockets, self.port = bind_all(nics, port)
                except OSError:
                    self.sockets, self.port = bind_all(nics, 0)
            else:
                self.sockets, self.port = bind_all(nics, 0)
        self.endpoints = self._endpoints()
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def _endpoints(self):
        return tuple(c.Endpoint(n.address, self.port) for n in routable(self.sockets.values()))[
            : c.MAX_ENDPOINTS
        ]

    def retain_interfaces(self, served):
        """Retire listening sockets without touching the authenticated stream."""
        with self.cv:
            previous = self.sockets
            self.sockets = {sock: nic for sock, nic in previous.items() if nic in served}
            self.endpoints = self._endpoints()
            if self.offer:
                if self.endpoints:
                    self.offer.invitation = replace(self.offer.invitation, endpoints=self.endpoints)
                else:
                    self.cancel()
            # Winsock must not close a handle while another thread selects on it.
            self.cv.wait_for(lambda: self._polling is not previous)
            for sock in previous.keys() - self.sockets.keys():
                sock.close()

    def _current(self):
        if self.offer and self.clock() >= self.offer.invitation.expires:
            self.offer.decision = "rejected"
            self.offer = None
            self.cv.notify_all()
        return self.offer

    def invite(self):
        with self.cv:
            self.cancel()
            if not self.endpoints:
                raise OSError("No routable invitation endpoint")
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

    def pairing_active(self):
        with self.cv:
            return self._current() is not None or bool(self.saving) or bool(self.pairing_replies)

    def pairing_reply_addresses(self):
        with self.cv:
            addresses = set()
            for stream in self.pairing_replies:
                try:
                    addresses.add(stream.local_address())
                except OSError:
                    pass
            return addresses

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
            if not approve:
                self.cancel()
                return
            peer = req["peer_id"]
            if peer in self.saving:
                return
            self.saving.add(peer)
        try:
            try:
                self.store.put(peer, c.b64decode(req["secret"], 32), req["label"], pending=True)
            except Exception:
                with self.cv:
                    if self.offer is offer:
                        self.offer = None
                    offer.decision = "rejected"
                    self.cv.notify_all()
                raise
            with self.cv:
                commit = self._current() is offer and not self.stop.is_set()
                if commit:
                    # Consume the approval atomically. Keep slow vault I/O outside cv.
                    self.offer = None
            if not commit:
                self.store.discard_pending(peer)
                return
            try:
                self.store.confirm(peer)
            except Exception:
                with self.cv:
                    offer.decision = "rejected"
                    self.cv.notify_all()
                self.store.discard_pending(peer)
                raise
            with self.cv:
                self.saving.discard(peer)
                offer.decision = "ok"
                self.cv.notify_all()
        finally:
            with self.cv:
                self.saving.discard(peer)

    def active_address(self):
        with self.cv:
            if self.slot:
                try:
                    return self.slot[1].local_address()
                except OSError:
                    return None

    def disconnect(self, peer=None):
        with self.cv:
            if self.slot and (peer is None or peer == self.slot[0]):
                self.slot[1].shutdown()
            for stream, (address, claimed) in self.pending.items():
                if peer is not None and claimed == peer:
                    stream.shutdown()

    def revoke(self, peer):
        with self.cv:
            if self.offer and self.offer.request and self.offer.request["peer_id"] == peer:
                self.cancel()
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
                with self.cv:
                    if not self.sockets:
                        self.cv.wait(0.2)
                        continue
                    self._polling = self.sockets
                try:
                    ready = select.select(list(self._polling), [], [], 0.2)[0]
                finally:
                    with self.cv:
                        self._polling = None
                        self.cv.notify_all()
                for sock in ready:
                    opened = stream = None  # What to close if this connection can't be served.
                    try:
                        with self.cv:
                            if sock not in self.sockets or self.stop.is_set():
                                continue
                            raw, addr = sock.accept()
                            opened = raw
                            ip = addr[0]
                            if (
                                not self.sockets[sock].allows(ip)
                                or len(self.pending) >= 8
                                or sum(a == ip for a, p in self.pending.values()) >= 2
                            ):
                                raw.close()
                                continue
                            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                            tls = self.identity.context.wrap_socket(
                                raw, server_side=True, do_handshake_on_connect=False
                            )
                            opened = tls
                            stream = SocketStream(
                                tls, send_limit=65536, receive_limit=65536, write_timeout=2
                            )
                            self.pending[stream] = (ip, None)
                            threading.Thread(
                                target=self._serve, args=(stream, ip), daemon=True
                            ).start()
                    except (OSError, RuntimeError):  # RuntimeError: no thread could be started.
                        if stream is not None:
                            with self.cv:
                                self.pending.pop(stream, None)
                            stream.shutdown()
                        elif opened is not None:
                            opened.close()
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
            with self.cv:
                self.pairing_replies.add(stream)
            self._pair(stream, request)
            with self.cv:
                self.pairing_replies.discard(stream)
            request = self._receive(stream, {"connect_request"})
        peer = request["peer_id"]
        with self.cv:
            self.pending[stream] = (ip, peer)
            if sum(p == peer and time.monotonic() - at < 60 for a, p, at in self.failures) >= 5:
                raise Refused("rate_limited")
            secret = self.store.secret(peer)
            if peer in self.saving or not secret:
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
                # Refusals send their error here in _serve, after _pair has unwound.
                self.pairing_replies.discard(stream)
                self.pending.pop(stream, None)
            if not handed:
                stream.close()
