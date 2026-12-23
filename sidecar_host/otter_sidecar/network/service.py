"""Controller-owned Wi-Fi sharing. UI commands are serialized independently of capture."""

import queue
import secrets
import socket
import threading
import time

from ..i18n import _
from ..transport.wifi import WifiConnection, wifi_unavailable
from . import contract as c
from .discovery import Discovery, interfaces
from .identity import HostIdentity
from .listener import WifiListener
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
                            refresh = time.monotonic() + 5
                        self.handle(action, value)
                    if self.enabled and time.monotonic() >= refresh:
                        refresh = time.monotonic() + 5
                        current = self._inventory()
                        if not self.listener or self._served(self.nics) != self._served(current):
                            self._bind(current)
                        else:
                            self.nics = current
                except Exception:
                    self.problem = _(
                        "Wi-Fi setup failed. Check the selected network, credential store and firewall."
                    )
                self.publish()
        finally:
            self._unbind()

    def _unbind(self):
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
            return self.inventory()
        except Exception:
            # A stale binding may now point at a network outside the user's selection.
            self._unbind()
            raise

    def _served(self, nics):
        return [n for n in nics if (n.name == self.selected if self.selected else not n.excluded)]

    def _bind(self, current):
        self._unbind()
        self.nics = current
        served = self._served(current)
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
        with self.lock:
            self.listener = listener
        try:
            self.discovery = Discovery(
                served,
                listener.port,
                self.identity.pin,
                self.label,
                lambda: bool(listener.status()["invitation"]),
            )
        except OSError:
            self.problem = _("Discovery is unavailable. Use the address and check UDP port 27185.")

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
        elif action == "revoke" and self.store and not self.listener:
            self.store.revoke(value)
        elif action == "interface" and isinstance(value, str):
            self.selected = value
            if self.enabled:
                self._bind(self._inventory())
        elif action == "status":
            self.nics = self.inventory() if not self.enabled else self.nics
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
                interface=self.selected,
                interfaces=sorted(
                    {n.name for n in self.nics} | ({self.selected} if self.selected else set())
                ),
                addresses=[],
                port=0,
                problem=self.problem,
                peers=self.store.peers() if self.store else [],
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
            self.provision = (c.b64encode(peer), secret, label, time.monotonic() + 30)
            body = c.wifi_provision(
                self.identity.pin, peer, secret, self.label, self.listener.endpoints
            )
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
                except Exception:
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
