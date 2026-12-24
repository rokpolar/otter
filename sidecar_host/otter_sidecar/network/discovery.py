"""Local interface inventory and OTDC v1. Discovery hints never grant access."""

import ipaddress
import json
import select
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass

from . import contract as c
from .stores import native

PRIVATE = tuple(
    map(
        ipaddress.ip_network,
        (
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "169.254.0.0/16",
            "fc00::/7",
            "fe80::/10",
        ),
    )
)


def private(ip):
    return any(ip in block for block in PRIVATE)


@dataclass(frozen=True)
class Interface:
    name: str
    address: str
    prefix: int
    excluded: bool = False
    scope: int = 0

    @property
    def ip(self):
        return ipaddress.ip_address(self.address)

    def allows(self, remote):
        ip = ipaddress.ip_address(remote.split("%")[0])
        return (
            private(ip) or (self.ip.is_loopback and ip.is_loopback)
        ) and ip in ipaddress.ip_network((self.ip, self.prefix), strict=False)

    @property
    def display(self):
        return f"{self.name}: {self.address}" + (
            "  #" + self.address.split(".")[-1] if self.ip.version == 4 else ""
        )


def interfaces():
    if sys.platform == "win32":
        rows = native("interfaces")
    else:
        result = subprocess.run(
            ["ip", "-j", "-d", "address", "show", "up"], capture_output=True, timeout=4, check=True
        )
        rows = [
            dict(
                name=nic["ifname"],
                address=addr["local"],
                prefix=addr["prefixlen"],
                tunnel=nic.get("linkinfo", {}).get("info_kind")
                in {"bridge", "tun", "wireguard", "veth", "gre", "vxlan", "sit", "ipip"},
            )
            for nic in json.loads(result.stdout)
            for addr in nic["addr_info"]
            if addr["family"] in ("inet", "inet6") and not addr.get("tentative")
        ]
    found = []
    for row in rows:
        name = row["name"]
        desc = (name + " " + row.get("description", "")).lower()
        excluded = (
            row.get("tunnel", False)
            or name.lower().startswith(
                (
                    "tun",
                    "tap",
                    "wg",
                    "ppp",
                    "tailscale",
                    "docker",
                    "veth",
                    "virbr",
                    "vnet",
                    "br-",
                    "zt",
                    "vmnet",
                    "vbox",
                    "utun",
                    "podman",
                )
            )
            or any(
                v in desc
                for v in (
                    "vpn",
                    "virtualbox",
                    "hyper-v",
                    "vmware",
                    "wireguard",
                    "wintun",
                    "tap-",
                    "zerotier",
                    "nordlynx",
                )
            )
        )
        nic = Interface(name, row["address"], row["prefix"], excluded, row.get("scope", 0))
        if private(nic.ip) and nic.prefix > 0:
            found.append(nic)
    return sorted(found, key=lambda n: (n.ip.version, n.name, n.address))


class Discovery:
    def __init__(self, nics, port, pin, label, pairing, udp_port=c.DISCOVERY_PORT):
        self.nics = nics
        self.args = port, pin[:8], label
        self.pairing = pairing
        self.stop = threading.Event()
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp.bind(("", udp_port))
            self.udp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            for nic in nics:
                if nic.ip.version != 4:
                    continue
                try:
                    self.udp.setsockopt(
                        socket.IPPROTO_IP,
                        socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(c.DISCOVERY_GROUP) + socket.inet_aton(nic.address),
                    )
                except OSError:
                    pass
        except OSError:
            self.udp.close()
            raise
        self.port = self.udp.getsockname()[1]
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.mdns = threading.Thread(target=self._mdns, daemon=True)
        self.mdns.start()

    def _mdns(self):
        addresses = [n.address for n in self.nics if n.ip.version == 4]
        if not addresses:
            return
        try:
            from zeroconf import ServiceInfo, Zeroconf

            port, hint, label = self.args
            kind = "_otter._tcp.local."
            with Zeroconf(interfaces=addresses) as zc:
                active = None
                while not self.stop.is_set():
                    status = self.pairing()
                    if status != active:
                        service = ServiceInfo(
                            kind,
                            label.replace(".", "-") + "." + kind,
                            port=port,
                            parsed_addresses=addresses,
                            properties={"v": "1", "pair": str(int(status)), "hint": hint.hex()},
                        )
                        if active is None:
                            zc.register_service(service)
                        else:
                            zc.update_service(service)
                        active = status
                    self.stop.wait(1)
        except Exception:
            # Optional DNS-SD must never take down OTDC or manual pairing.
            return

    def _run(self):
        replies = deque(maxlen=256)
        previous = None
        try:
            while not self.stop.is_set():
                now = time.monotonic()
                pairing = self.pairing()
                if pairing != previous:
                    previous = pairing
                    schedule = deque([now, now + 1, now + 3])
                if schedule and now >= schedule[0]:
                    schedule.popleft()
                    data = c.encode_discovery(
                        c.Discovery("announce", bytes(8), pairing, *self.args)
                    )
                    for nic in self.nics:
                        if nic.ip.version != 4:
                            continue
                        try:
                            self.udp.setsockopt(
                                socket.IPPROTO_IP,
                                socket.IP_MULTICAST_IF,
                                socket.inet_aton(nic.address),
                            )
                            self.udp.sendto(data, (c.DISCOVERY_GROUP, self.port))
                        except OSError:
                            pass
                try:
                    if not select.select([self.udp], [], [], 0.2)[0]:
                        continue
                    data, addr = self.udp.recvfrom(513)
                    probe = c.parse_discovery(data)
                    if (
                        not probe
                        or probe.kind != "probe"
                        or not any(n.allows(addr[0]) for n in self.nics)
                    ):
                        continue
                    if sum(ip == addr[0] and now - at < 1 for ip, at in replies) >= 4:
                        continue
                    replies.append((addr[0], now))
                    self.udp.sendto(
                        c.encode_discovery(
                            c.Discovery("reply", probe.request_id, pairing, *self.args)
                        ),
                        addr,
                    )
                except OSError:
                    continue
        finally:
            self.udp.close()

    def close(self):
        self.stop.set()
        self.thread.join(1)
        self.mdns.join(2)
