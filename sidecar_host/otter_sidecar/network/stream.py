"""One writer per session, independently timed heartbeats, bounded video admission."""

import threading
import time
from collections import deque

from ..protocol.packets import MAX_PACKET, packet
from . import contract as c


class Health:
    def __init__(self, features, now):
        self.features = features
        self.last = self.reply = now
        self.pending = deque(maxlen=3)
        self.seq = 0
        self.rtt = None
        self.report = None
        self.queue_ms = self.write_ms = self.drops = 0
        self.previous = None
        self.windows = 0
        self.slow = False
        self.lock = threading.Lock()

    def receive(self, kind, body, now):
        with self.lock:
            if self.features & c.FEATURE_RECV_REPORT and kind == c.RECV_REPORT:
                report = c.parse_control(kind, body)
                if report:
                    self.report = report
                    self.slow |= report["decoderBacklog"] >= 5
            if self.features & c.FEATURE_HEARTBEAT and len(body) >= 12:
                if kind == c.PING:
                    return packet(c.PONG, body[:12])
                if kind == c.PONG and body[:12] in self.pending:
                    self.pending.remove(body[:12])
                    self.reply = now
                    sent = int.from_bytes(body[4:12], "little") / 1e6
                    self.rtt = round(max(0, now - sent) * 1000, 1)
                    self.slow |= self.rtt > 200

    def tick(self, now):
        with self.lock:
            heartbeat = self.features & c.FEATURE_HEARTBEAT
            if heartbeat and now - self.reply >= 6:
                raise TimeoutError()
            if now - self.last < 2:
                return
            self.last = now
            pressure = self.slow or self.drops >= 3 or self.queue_ms >= 100 or self.write_ms >= 150
            if self.windows < 3:
                self.windows = self.windows + 1 if pressure else 0
            self.previous = (self.queue_ms, self.write_ms, self.drops)
            self.slow = False
            self.queue_ms = self.write_ms = self.drops = 0
            if heartbeat:
                self.seq = (self.seq + 1) & 0xFFFFFFFF
                body = c.ping(self.seq, int(now * 1e6))
                self.pending.append(body)
                return packet(c.PING, body)

    def snapshot(self):
        with self.lock:
            age, duration, drops = self.previous or (self.queue_ms, self.write_ms, self.drops)
            return dict(
                rtt=self.rtt,
                report=self.report,
                queueMs=round(age),
                writeMs=round(duration),
                dropped=drops,
                congested=self.windows >= 3,
            )


class SerializedOutput:
    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()

    def sendall(self, data):
        with self.lock:
            self.sock.sendall(data)
            if hasattr(self.sock, "drain"):
                self.sock.drain()


class WifiWriter:
    """Only the producer edits reference state. A fresh IDR can replace queued dependencies."""

    def __init__(self, output, health, stop, fail):
        self.output, self.health, self.stop, self.fail = output, health, stop, fail
        self.cv = threading.Condition()
        self.controls = deque()
        self.pending = deque()
        self.parameters = {}
        self.resync = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def control(self, data):
        if data:
            with self.cv:
                if len(self.controls) >= 16:
                    raise ConnectionError()
                self.controls.append(data)
                self.cv.notify()

    def submit(self, sender, nals, force):
        # Parameter sets may arrive separately or on a discarded access unit.
        for nal in nals:
            kind = nal[0] & 31
            if kind in (7, 8) and len(nal) <= 65535:
                self.parameters[kind] = nal
        idr = any(n[0] & 31 == 5 for n in nals)
        if idr:
            nals = [
                self.parameters[k]
                for k in (7, 8)
                if k in self.parameters and not any(n[0] & 31 == k for n in nals)
            ] + list(nals)
        with self.cv:
            oversized = sum(len(n) + 4 for n in nals) > MAX_PACKET - 12
            if force is None and idr and not oversized and self.pending:
                with self.health.lock:
                    self.health.drops += len(self.pending)
                self.pending.clear()
                self.resync = True
            if (
                len(self.pending) >= (6 if force is None else 1)
                or oversized
                or (self.resync and not idr)
            ):
                with self.health.lock:
                    self.health.drops += 1
                request_key = not self.resync or idr
                self.resync = True
            else:
                self.pending.append((sender, nals, time.perf_counter(), self.resync))
                self.resync = False
                self.cv.notify()
                return
        # Backend calls can block. The writer must still drain the admitted frame.
        if request_key and force:
            force()

    def _run(self):
        try:
            while not self.stop.is_set():
                with self.cv:
                    if self.controls:
                        data = self.controls.popleft()
                    elif self.pending:
                        sender, nals, at, reset = self.pending.popleft()
                        data = None
                    else:
                        self.cv.wait(0.1)
                        continue
                if data:
                    self.output.sendall(data)
                    continue
                start = time.perf_counter()
                if reset:
                    sender.sent_sets = None
                sender.send(nals)
                with self.health.lock:
                    self.health.queue_ms = max(self.health.queue_ms, (start - at) * 1000)
                    self.health.write_ms = max(
                        self.health.write_ms, (time.perf_counter() - start) * 1000
                    )
        except Exception as exc:
            self.fail(exc)

    def close(self):
        self.stop.set()
        with self.cv:
            self.cv.notify()
        self.thread.join(3)
