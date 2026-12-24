"""Controller-owned Wi-Fi sharing. UI commands are serialized independently of capture."""

import queue
import secrets
import socket
import sys
import threading
import time

from ..i18n import _
from ..transport.wifi import WifiConnection, wifi_unavailable
from . import contract as c
from .discovery import Discovery, interfaces
from .identity import HostIdentity
from .listener import WifiListener, routable
from .stores import platform_store


class WifiService:
    def __init__(self, notify, inventory=interfaces, store=None):
        self.notify, self.inventory, self.store = notify, inventory, store
        self.listener = self.discovery = self.identity = None
        self.lock = threading.RLock()
        self.usb = None
        self.provision = None
        self.selected = ""
        self.nics = []
        self.bound = []
        self.desired = []
        self.retry_at = 0
        self.retry_delay = 0
        self.saved_peers = []
        self.inventory_failures = 0
        self.enabled = self.requested = False
        self.problem = ""
        self.last = None
        self.port = c.PREFERRED_TCP_PORT
        self.label = (
            socket.gethostname().split(".")[0].encode()[:60].decode(errors="ignore") or "Otter"
        )
        self.command_lock = threading.Lock()
        self.commands = queue.Queue()
        self.done = threading.Event()
        self.worker = None

    def command(self, action, value=None):
        if action == "sharing":
            self.requested = value is True
        with self.command_lock:
            if self.done.is_set():
                return
            if not self.worker:
                self.worker = threading.Thread(target=self._run, daemon=True)
                self.worker.start()
            self.commands.put((action, value))

    def _run(self):
        refresh = 0
        try:
            while not self.done.is_set():
                try:
                    action, value = self.commands.get(timeout=0.2)
                except queue.Empty:
                    action, value = None, None
                if self.done.is_set():
                    return
                try:
                    if action:
                        if action in ("sharing", "interface", "port"):
                            refresh = time.monotonic() + 15
                        self.handle(action, value)
                    if self.enabled and time.monotonic() >= refresh:
                        refresh = time.monotonic() + 15
                        self._refresh()
                except Exception as error:
                    print(f"Wi-Fi setup failed: {type(error).__name__}", file=sys.stderr)
                    self.problem = _(
                        "Wi-Fi setup failed. Check the selected network, credential store and firewall."
                    )
                self.publish()
        finally:
            self._unbind()

    def _unbind(self):
        self.bound = []
        with self.lock:
            self.provision = None
            listener, self.listener = self.listener, None
        if listener:
            listener.close()
        if self.discovery:
            self.discovery.close()
            self.discovery = None

    def _inventory(self):
        try:
            current = self.inventory()
        except Exception:
            self.inventory_failures += 1
            if self.inventory_failures >= 3:
                self._unbind()
            raise
        if self.inventory_failures:
            self.problem = ""
        self.inventory_failures = 0
        return current

    def _refresh(self):
        if self.store:
            self.store.cleanup()
        current = self._inventory()
        served = self._served(current)
        retry = False
        listener = self.listener
        served_addresses = {n.address for n in served}
        active_addr = listener.active_address() if listener else None
        if active_addr in served_addresses:
            self.nics = current
            if not set(listener.sockets.values()).issubset(served):
                listener.retain_interfaces(served)
                self.bound = routable(listener.sockets.values())
                self.desired = [n for n in self.desired if n in served]
                self._start_discovery(listener)
            return
        if active_addr is not None:
            self._bind(current)
            return
        reply_addrs = (
            listener.pairing_reply_addresses() if listener and listener.pairing_active() else set()
        )
        if reply_addrs:
            if reply_addrs.issubset(served_addresses):
                self.nics = current
                if not set(listener.sockets.values()).issubset(served):
                    listener.retain_interfaces(served)
                    self.bound = routable(listener.sockets.values())
                    self.desired = [n for n in self.desired if n in served]
                    self._start_discovery(listener)
                return
            self._bind(current)
            return
        if listener and self.bound and set(listener.sockets.values()).issubset(served):
            unchanged = set(served) == set(self.desired)
            complete = set(routable(served)) == set(self.bound)
            if (
                (unchanged and (complete or time.monotonic() < self.retry_at))
                or listener.pairing_active()
                or self.provision
            ):
                self.nics = current
                return
            retry = unchanged
        self._bind(current, retry=retry)

    def _served(self, nics):
        return [n for n in nics if (n.name == self.selected if self.selected else not n.excluded)]

    def _bind(self, current, *, retry=False):
        self._unbind()
        self.nics = current
        served = self._served(current)
        self.desired = served
        self.problem = ""
        if not served:
            self.problem = _(
                "No local network to use. Connect to Wi-Fi or Ethernet, or choose another network in Settings."
            )
            return
        if not self.store:
            self.store = platform_store()
        if not self.identity:
            self.identity = HostIdentity(self.store)
        if self.done.is_set():
            return
        listener = WifiListener(self.identity, self.store, served, self.label, self.port)
        self.bound = routable(listener.sockets.values())
        # Keep inventory polling frequent, but space out disruptive partial-bind retries.
        self.retry_delay = min(300, 2 * self.retry_delay) if retry else 30
        self.retry_at = time.monotonic() + self.retry_delay
        with self.lock:
            self.listener = listener
        self._start_discovery(listener)

    def _start_discovery(self, listener):
        if self.discovery:
            self.discovery.close()
            self.discovery = None
        warning = _("Discovery is unavailable. Use the address and check UDP port 27185.")
        try:
            self.discovery = Discovery(
                list(listener.sockets.values()),
                listener.port,
                self.identity.pin,
                self.label,
                lambda: bool(listener.status()["invitation"]),
            )
        except OSError as error:
            print(f"Wi-Fi discovery failed: {type(error).__name__}", file=sys.stderr)
            self.problem = warning
        else:
            if self.problem == warning:
                self.problem = ""

    def handle(self, action, value=None):
        if action == "sharing":
            self.enabled = value is True
            self.problem = ""
            if self.enabled:
                self._bind(self._inventory())
            else:
                self._unbind()
        elif action == "port":
            self.port = value
            if self.enabled:
                self._bind(self._inventory())
        elif action == "revoke" and not self.listener:
            store = self.store or platform_store(read_only=True)
            if store:
                store.revoke(value)
                self.saved_peers = store.peers()
        elif action == "interface" and isinstance(value, str):
            if value != self.selected:
                self._unbind()
            self.selected = value
            if self.enabled:
                self._bind(self._inventory())
        elif action == "status":
            if not self.store:
                snapshot = platform_store(read_only=True)
                self.saved_peers = snapshot.peers() if snapshot else []
            if not self.enabled:
                self.nics = self._inventory()
            self.last = None
        elif self.listener:
            if action == "invite":
                self.listener.invite()
            elif action == "cancel":
                self.listener.cancel()
            elif action in ("approve", "decline"):
                self.listener.decide(value, action == "approve")
            elif action == "revoke":
                self.listener.revoke(value)
            elif action == "disconnect":
                self.listener.disconnect()
            elif action == "provision":
                self._provision(value)

    def publish(self):
        with self.lock:
            listener = self.listener
            if self.provision and time.monotonic() >= self.provision[-1]:
                self.provision = None
                self.problem = _("USB pairing timed out. Reconnect the cable and try again.")
            status = dict(
                enabled=self.enabled,
                pairable=bool(listener and listener.endpoints),
                interface=self.selected,
                interfaces=sorted(
                    {n.name for n in self.nics} | ({self.selected} if self.selected else set())
                ),
                addresses=[],
                port=0,
                problem=self.problem,
                peers=self.store.peers() if self.store else self.saved_peers,
                pending="",
                approval="",
                invitation="",
                pin_code="",
                expires=0,
                activePeer="",
                temporary=bool(self.store and not self.store.vault.persistent),
                usbToken=self.usb[2] if self.usb and listener else "",
                usb=self.usb[1] if self.usb and listener and not self.provision else "",
            )
            if listener:
                status.update(
                    listener.status(),
                    addresses=[n.display for n in listener.sockets.values()],
                    port=listener.port,
                )
        if self.last != status:
            self.last = status
            self.notify(status)

    def connection(self, config):
        with self.lock:
            if not self.requested:
                return wifi_unavailable(config)
            if not self.listener:
                raise ConnectionError(_("Connect from a saved tablet or create a code."))
            return WifiConnection(self.listener)

    def offer(self, session, label):
        with self.lock:
            if not self.usb:
                self.usb = (session, label, secrets.token_hex(12))

    def end_usb(self, session):
        with self.lock:
            if self.usb and self.usb[0] is session:
                self.usb = self.provision = None

    def _provision(self, token):
        with self.lock:
            if not self.usb or self.provision or token != self.usb[2]:
                return
            session, label, _token = self.usb
            peer, secret = secrets.token_bytes(16), secrets.token_bytes(32)
            body = c.wifi_provision(
                self.identity.pin, peer, secret, self.label, self.listener.endpoints
            )
            self.provision = (c.b64encode(peer), secret, label, time.monotonic() + 30)
        session.provision(body)

    def result(self, session, result):
        with self.lock:
            if (
                not self.listener
                or not self.usb
                or self.usb[0] is not session
                or not self.provision
            ):
                return
            peer, secret, label, expiry = self.provision
            if result["peerId"] != peer or time.monotonic() >= expiry:
                return
            self.provision = None
            if result["status"] == 0:
                try:
                    self.store.put(peer, secret, label)
                except Exception as error:
                    print(f"Wi-Fi save failed: {type(error).__name__}", file=sys.stderr)
                    self.problem = _(
                        "Wi-Fi setup failed. Check the selected network, credential store and firewall."
                    )
                    return
                self.usb = None
            else:
                self.problem = _("The tablet could not save Wi-Fi pairing.")

    def close(self, wait):
        self.done.set()
        self.commands.put((None, None))
        if self.worker and wait:
            self.worker.join(3)
