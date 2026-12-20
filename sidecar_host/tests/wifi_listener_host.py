#!/usr/bin/env python3
"""Real host for the Kotlin WifiMacInteropTest fixture (OTTER_WIFI_PYTHON_HOST)."""

import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from otter_sidecar.network import contract as c
from otter_sidecar.network.discovery import Discovery, Interface
from otter_sidecar.network.identity import HostIdentity
from otter_sidecar.network.listener import WifiListener
from otter_sidecar.network.stores import MemoryVault, PeerStore
from otter_sidecar.network.stream import Health
from otter_sidecar.protocol.packets import HELLO, Hello, read_packet
from otter_sidecar.transport.wifi import WifiConnection


def main():
    store = PeerStore(MemoryVault())
    identity = HostIdentity(store)
    nics = [Interface("lo", "127.0.0.1", 8)]
    host = WifiListener(identity, store, nics, "Python Host", port=0)
    udp = Discovery(nics, host.port, identity.pin, host.label, lambda: True, 0)
    connection = WifiConnection(host)
    stop = threading.Event()
    try:
        print("otdc", udp.port, "tcp", host.port, flush=True)
        print(
            json.dumps(
                {"invitation": host.invite(), "pin_code": host.status()["pin_code"]},
                separators=(",", ":"),
            ),
            flush=True,
        )
        if os.environ.get("OTTER_WIFI_LOCKOUT") == "1":
            sys.stdin.readline()
            assert not host.status()["pin_code"] and not store.peers()
            return
        limit = time.monotonic() + 20
        while not host.status()["approval"]:
            assert time.monotonic() < limit
            time.sleep(0.01)
        print("event pending", host.status()["pending"], flush=True)
        host.decide(host.status()["approval"], True)
        stream = connection.connect(stop, lambda *args: None)
        assert connection.features == 3
        kind, body = read_packet(stream, stop, limit)
        assert kind == HELLO
        hello = Hello.parse(body)
        health = Health(connection.features, time.monotonic() - 2)
        stream.sendall(health.tick(time.monotonic()))
        for expected in (c.PONG, c.RECV_REPORT):
            kind, body = read_packet(stream, stop, limit)
            assert kind == expected
            health.receive(kind, body, time.monotonic())
        assert health.rtt is not None and health.report["framesDecoded"] == 7
        print(
            f"outcome hello {hello.width}x{hello.height} fps {hello.fps} bitrate {hello.bitrate} tablet {store.peers()[0]['label']} trusted {len(store.peers())}",
            flush=True,
        )
    finally:
        connection.close()
        udp.close()
        host.close()


if __name__ == "__main__":
    main()
