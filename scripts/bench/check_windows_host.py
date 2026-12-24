#!/usr/bin/env python3
"""Does the Windows host work end to end on this PC, before a tablet is connected?

Runs the packaged sidecar the way Otter.exe does and plays the tablet itself: TLS 1.3 with the SPKI
pin, pairing, the HMAC proof, HELLO, CAPS, CONFIG, FRAME, heartbeats, TOUCH and GESTURE. The screen
capture, the encoder, the display layout, the credential vault and the pointer are the real ones.

  python scripts/bench/check_windows_host.py wifi    pairing, video, input, reconnects, refusals
  python scripts/bench/check_windows_host.py usb     the same video over a stand-in adb, Wi-Fi pairing by cable
  python scripts/bench/check_windows_host.py tablet ADDRESS FILE [--code 123456] [--seconds 5]
      only the tablet, for an Otter window that is already open. Use a temporary FILE
      shared across reconnects and remove it after the last check (the QA driver does this).

`wifi` opens a small window and clicks only inside it, so leave the mouse alone for a minute. `usb`
extends to the virtual display and puts the layout back. Keep the monitor on and leave a KVM switch
alone meanwhile, or Windows makes the virtual display the main one and there is nothing to extend.
Settings and pairings go to a scratch folder with Korean and spaces in its name. Needs
`build/windows` (dotnet publish) and FFmpeg.
Exit codes: 0 every check passed, 1 not.
"""

import argparse
import collections
import ctypes
import json
import os
import queue
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sidecar_host"))

from otter_sidecar.backends.win32 import POINT, load_user32  # noqa: E402
from otter_sidecar.network import contract as c  # noqa: E402
from otter_sidecar.protocol import packets as p  # noqa: E402
from otter_sidecar.protocol.camera import CAMERA_PACKETS  # noqa: E402
from otter_sidecar.protocol.mic import MIC_PACKETS  # noqa: E402

FAILED = []
NEVER = threading.Event()


def check(name, passed, detail=""):
    print(f"{'ok  ' if passed else 'FAIL'} {name}" + (f": {detail}" if detail else ""), flush=True)
    if not passed:
        FAILED.append(name)


class Host:
    """The packaged sidecar with the environment that PythonRuntimeLocator gives it."""

    def __init__(self, app: Path, scratch: Path, **environment):
        env = os.environ | {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "OTTER_WIFI_HELPER": str(app / "Otter.exe"),
            "OTTER_LANG": "ko",
            "OTTER_CONFIG_DIR": str(scratch),
            **environment,
        }
        self.process = subprocess.Popen(
            ["py", "-3", "-u", str(app / "SidecarRuntime/sidecar_launcher.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.events: list[dict] = []
        self.wifi: dict = {}
        self.changed = threading.Condition()
        self.errors = b""
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            event = json.loads(line.decode("utf-8"))
            with self.changed:
                if event["state"] == "wifi":
                    self.wifi = event["wifi"]
                else:
                    self.events.append(event)
                self.changed.notify_all()

    def _drain(self):
        for line in self.process.stderr:
            self.errors += line

    def send(self, action, **fields):
        self.process.stdin.write((json.dumps({"action": action, **fields}) + "\n").encode())
        self.process.stdin.flush()

    def wait(self, ready, seconds=15):
        with self.changed:
            if not self.changed.wait_for(ready, seconds):
                last = self.events[-1] if self.events else None
                raise TimeoutError(f"last event {last}, problem {self.wifi.get('problem')!r}")

    def wait_state(self, state, since, seconds=20):
        self.wait(lambda: any(e["state"] == state for e in self.events[since:]), seconds)
        return next(e for e in self.events[since:] if e["state"] == state)

    def stop(self):
        """After a failure: what the host said last, and nothing left running."""
        if self.process.poll() is None:
            for event in self.events[-4:]:
                print("    host:", event["state"], event["detail"])
            print("    stderr:", self.errors.decode()[-1500:])
            self.process.stdin.close()
            self.process.wait(15)

    def quit(self):
        self.send("quit")
        code = self.process.wait(15)
        time.sleep(0.2)
        check("host quits cleanly", code == 0 and not self.errors, self.errors.decode()[-600:])


class Tablet:
    """One connection of the Android app."""

    def __init__(self, sock, features=0):
        self.sock, self.features = sock, features
        self.sock.settimeout(0.1)
        self.seen = collections.Counter()
        self.stream = bytearray()
        self.unread = bytearray()
        self.config = self.caps = None
        self.pings = self.pongs = 0
        self.last_pts = 0
        self.last_frame_at = None
        self.max_gap = 0.0
        self.lock = threading.Lock()

    @classmethod
    def wifi(cls, address, port, pin):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        sock = context.wrap_socket(socket.create_connection((address, port), timeout=5))
        shown = c.spki_pin(sock.getpeercert(binary_form=True))
        if sock.version() != "TLSv1.3" or not shown.startswith(pin):
            sock.close()
            raise ssl.SSLError("pin mismatch")
        sock.sendall(c.preface(c.KNOWN_FEATURES))
        tablet = cls(sock)
        tablet.features = c.parse_preface(p.read_exact(sock, 8, NEVER)).features
        tablet.pin = shown
        return tablet

    def ask(self, kind, seconds=10, **fields):
        self.sock.sendall(c.encode_message(c.message(kind, **fields)))
        return self.answer(seconds)

    def answer(self, seconds=10):
        limit = time.monotonic() + seconds
        size = int.from_bytes(p.read_exact(self.sock, 4, NEVER, limit), "little")
        return c.parse_message(p.read_exact(self.sock, size, NEVER, limit))

    def pair_by_code(self, peer, secret, code, label):
        ask = self.ask("pin_pair_start", peer_id=c.b64encode(peer))
        if ask["type"] == "error":
            return ask
        session, nonce = c.b64decode(ask["session_id"]), c.b64decode(ask["nonce"])
        return self.ask(
            "pin_pair_request",
            peer_id=c.b64encode(peer),
            secret=c.b64encode(secret),
            label=label,
            mac=c.b64encode(c.pin_mac(code, self.pin, peer, session, nonce)),
        )

    def sign_in(self, peer, secret):
        ask = self.ask("connect_request", peer_id=c.b64encode(peer))
        if ask["type"] == "error":
            return ask
        session, nonce = c.b64decode(ask["session_id"]), c.b64decode(ask["nonce"])
        mac = c.proof_mac(secret, self.pin, peer, session, nonce)
        return self.ask("proof", mac=c.b64encode(mac))

    def send(self, kind, body):
        with self.lock:
            self.sock.sendall(p.packet(kind, body))

    def hello(self, width, height, fps, bitrate):
        self.send(p.HELLO, struct.pack("<HIIIHH", 1, width, height, 320, fps, bitrate))

    def packet(self, limit):
        """The next packet, or None at the limit. A half-received one waits for the next call."""
        while True:
            if len(self.unread) >= 4:
                size = 4 + int.from_bytes(self.unread[:4], "little")
                if len(self.unread) >= size:
                    payload = bytes(self.unread[4:size])
                    del self.unread[:size]
                    return payload[0], payload[1:]
            if time.monotonic() >= limit:
                return None
            try:
                part = self.sock.recv(65536)
            except TimeoutError:
                continue
            if not part:
                raise ConnectionError("the host hung up")
            self.unread += part

    def watch(self, seconds, answer=True, until=lambda: False):
        """Reads video for a while and keeps the heartbeat going. Returns when the host hangs up."""
        limit, beat = time.monotonic() + seconds, 0.0
        while time.monotonic() < limit and not until():
            if answer and self.features & c.FEATURE_HEARTBEAT and time.monotonic() - beat > 1:
                beat = time.monotonic()
                self.pings += 1
                self.send(c.PING, c.ping(self.pings, int(beat * 1e6)))
                report = (self.last_pts, self.seen[p.FRAME], self.seen[p.FRAME], 0, 0, 1000)
                self.send(c.RECV_REPORT, c.recv_report(*report))
            try:
                received = self.packet(limit)
            except OSError:
                return False
            if received is None:
                return True
            kind, body = received
            self.seen[kind] += 1
            if kind == p.CAPS:
                self.caps = struct.unpack("<HBI", body)
            elif kind == p.CONFIG:
                size = int.from_bytes(body[:2], "little")
                sps, rest = body[2 : 2 + size], body[2 + size :]
                size = int.from_bytes(rest[:2], "little")
                self.config = (sps, rest[2 : 2 + size], *struct.unpack("<IIH", rest[2 + size :]))
                for nal in self.config[:2]:
                    self.stream += b"\0\0\0\1" + nal
            elif kind == p.FRAME:
                now = time.monotonic()
                if self.last_frame_at is not None:
                    self.max_gap = max(self.max_gap, now - self.last_frame_at)
                self.last_frame_at = now
                self.last_pts, _key, count = struct.unpack_from("<QBH", body)
                at = 11
                for _ in range(count):
                    (size,) = struct.unpack_from("<I", body, at)
                    self.stream += b"\0\0\0\1" + body[at + 4 : at + 4 + size]
                    at += 4 + size
                assert at == len(body), "FRAME has trailing bytes"
            elif kind == c.PING and answer:
                self.send(c.PONG, body)
            elif kind == c.PONG:
                self.pongs += 1
        return True

    def close(self):
        self.sock.close()


def check_video(name, tablet, seconds, width, height, fps, flags):
    started = time.monotonic()
    tablet.last_frame_at = started
    alive = tablet.watch(seconds)
    gap = max(tablet.max_gap, time.monotonic() - tablet.last_frame_at)
    if seconds >= 4:
        check(f"{name}: no four-second stall", gap < 4, f"max gap {gap:.3f} s including startup")
    # Over Wi-Fi the heartbeat starts while the capture is still being prepared.
    order = [kind for kind in tablet.seen if kind not in (c.PING, c.PONG)][:3]
    check(
        f"{name}: CAPS, CONFIG and FRAME arrive in order",
        alive and order == [p.CAPS, p.CONFIG, p.FRAME],
    )
    if not tablet.config:
        return
    check(f"{name}: CAPS says Windows and what works", tablet.caps == (1, 2, flags), tablet.caps)
    sps, pps, *size = tablet.config
    check(
        f"{name}: CONFIG has SPS, PPS and the size",
        (sps[0] & 31, pps[0] & 31, size) == (7, 8, [width, height, fps]),
        size,
    )
    decoded = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "h264",
            "-i",
            "pipe:0",
            "-map",
            "0:v",
            "-progress",
            "pipe:1",
            "-f",
            "null",
            "-",
        ],
        input=bytes(tablet.stream),
        capture_output=True,
    )
    frames = [int(x[6:]) for x in decoded.stdout.decode().split() if x.startswith("frame=")][-1]
    sent = tablet.seen[p.FRAME]
    check(
        f"{name}: every frame decodes",
        frames == sent and not decoded.stderr,
        f"{sent} frames, {sent / seconds:.0f} fps incl. start {decoded.stderr.decode()[-200:]}",
    )


def discover(address, pin):
    """A PROBE to the multicast group, and the optional DNS-SD record."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((address, 0))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
        sock.settimeout(3)
        probe = c.Discovery("probe", secrets.token_bytes(8))
        sock.sendto(c.encode_discovery(probe), (c.DISCOVERY_GROUP, c.DISCOVERY_PORT))
        reply = c.parse_discovery(sock.recv(600))
    check("OTDC discovery answers", reply.kind == "reply" and reply.request_id == probe.request_id)
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        print("skip mDNS: python-zeroconf is not installed (optional)")
        return reply
    found = queue.Queue()

    class Listener:
        def add_service(self, zc, kind, name):
            found.put(zc.get_service_info(kind, name))

        update_service = remove_service = lambda *_args: None

    with Zeroconf(interfaces=[address]) as zc:
        ServiceBrowser(zc, "_otter._tcp.local.", Listener())
        try:
            info = found.get(timeout=6)
            check(
                "mDNS publishes the port and the hint",
                info
                and info.port == reply.tcp_port
                and info.properties[b"hint"].decode() == reply.host_hint.hex(),
            )
        except queue.Empty:
            check("mDNS publishes the port and the hint", False)
    return reply


def check_input(tablet):
    """Clicks, drags, scrolls and right-clicks through the connection, inside our own window."""
    import tkinter

    user = load_user32()
    before = POINT()
    have_cursor = user.GetCursorPos(ctypes.byref(before)) != 0
    width, height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    left, top = width // 2 - 200, height // 2 - 150
    root = tkinter.Tk()
    root.overrideredirect(True)
    root.geometry(f"400x300+{left}+{top}")
    root.attributes("-topmost", True)
    seen = []
    for name in (
        "<ButtonPress-1>",
        "<B1-Motion>",
        "<ButtonRelease-1>",
        "<ButtonPress-3>",
        "<MouseWheel>",
    ):
        root.bind(name, lambda e, name=name: seen.append((name, e.x, e.y, e.delta)))

    def at(x, y):
        return round((left + x) * 65535 / (width - 1)), round((top + y) * 65535 / (height - 1))

    def settle(seconds=0.25):
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            root.update()
            tablet.watch(0.02)

    try:
        settle(0.5)
        for action, x, y in ((0, 100, 100), (1, 140, 120), (1, 180, 140), (2, 180, 140)):
            tablet.send(p.TOUCH, struct.pack("<BBHHHbb", action, 1, *at(x, y), 40000, 10, -10))
            settle(0.1)
        settle()
        wanted = [
            ("<ButtonPress-1>", 100, 100),
            ("<B1-Motion>", 140, 120),
            ("<B1-Motion>", 180, 140),
            ("<ButtonRelease-1>", 180, 140),
        ]
        # A real mouse that moves meanwhile adds points in between, so look for ours in order.
        points = iter([s[:3] for s in seen])
        check("pen DOWN, MOVE, UP land on the exact pixel", all(w in points for w in wanted), seen)
        seen.clear()
        for phase, dy in ((0, 0), (1, 6000), (1, -9000), (2, 0)):
            tablet.send(p.GESTURE, struct.pack("<BBHHhh", 0, phase, *at(200, 150), 0, dy))
            settle(0.1)  # Tk adds up wheel messages that arrive together.
        tablet.send(p.GESTURE, struct.pack("<BBHHhh", 1, 0, *at(200, 150), 0, 0))
        settle(0.5)
        wheel = [s[3] for s in seen if s[0] == "<MouseWheel>"]
        check("GESTURE scrolls both ways", len(wheel) == 2 and wheel[0] > 0 > wheel[1], wheel)
        check("GESTURE right-clicks", [s[:3] for s in seen][-1:] == [("<ButtonPress-3>", 200, 150)])
    finally:
        root.destroy()
        if have_cursor:
            user.SetCursorPos(before.x, before.y)


def check_wifi(app, scratch):
    host = Host(app, scratch)
    peer, secret, label = secrets.token_bytes(16), secrets.token_bytes(32), "한글 태블릿 é"
    options = {"mode": "mirror", "transport": {"kind": "wifi"}}
    try:
        host.send("sharing", value=True)
        host.wait(lambda: host.wifi.get("port"))
        address = next(a for a in host.wifi["addresses"] if "#" in a).split(": ")[1].split("  ")[0]
        port = host.wifi["port"]
        check("sharing listens", not host.wifi["problem"], f"{host.wifi['addresses']} TCP {port}")
        host.send("start", options=options)
        host.wait_state("waiting", 0)
        host.send("invite")
        host.wait(lambda: host.wifi["pin_code"])
        invitation = c.parse_invitation(host.wifi["invitation"], int(time.time()))
        reply = discover(address, invitation.pin)
        check(
            "discovery points at this host",
            (reply.tcp_port, reply.host_hint) == (port, invitation.pin[:8]),
        )

        try:
            Tablet.wifi(address, port, bytes(32))
            check("a wrong SPKI pin ends the handshake", False)
        except ssl.SSLError:
            check("a wrong SPKI pin ends the handshake", True)

        code = host.wifi["pin_code"]
        tablet = Tablet.wifi(address, port, reply.host_hint)
        wrong = tablet.pair_by_code(peer, secret, "000001" if code == "000000" else "000000", label)
        check("a wrong code is refused", wrong.get("code") == "invalid_token")
        tablet.close()
        tablet = Tablet.wifi(address, port, reply.host_hint)
        check(
            "the code is accepted",
            tablet.pair_by_code(peer, secret, code, label)["type"] == "pair_pending",
        )
        host.wait(lambda: host.wifi["approval"])
        check(
            "the PC asks with the tablet's name",
            host.wifi["pending"] == label,
            host.wifi["pending"],
        )
        host.send("approve", value=host.wifi["approval"])
        check("allowing it completes pairing", tablet.answer()["type"] == "pair_accepted")
        since = len(host.events)
        check("the HMAC proof signs in", tablet.sign_in(peer, secret)["type"] == "session_ready")
        tablet.hello(1920, 1200, 30, 8)
        user = load_user32()
        ratio = min(1920 / user.GetSystemMetrics(0), 1200 / user.GetSystemMetrics(1))
        size = [int(user.GetSystemMetrics(i) * ratio) & ~1 for i in (0, 1)]
        flags = p.CAPS_INPUT | p.CAPS_GESTURES
        check_video("Wi-Fi mirror", tablet, 7, *size, 30, flags)
        check("heartbeats go both ways", tablet.pongs >= 4 and tablet.seen[c.PING] >= 2)
        reports = [(e["rtt"], e.get("dropped")) for e in host.events[since:] if e.get("rtt") is not None]
        check("RTT reaches the window", bool(reports), f"(ms, dropped) {reports}")
        check_input(tablet)

        # The tablet never sends these to Windows; if one arrives it must not matter.
        for kind in (*CAMERA_PACKETS, *MIC_PACKETS, 0x3F):
            tablet.send(kind, bytes(40))
        other = Tablet.wifi(address, port, invitation.pin)
        check("a second connection is told busy", other.sign_in(peer, secret).get("code") == "busy")
        other.close()
        frames = tablet.seen[p.FRAME]
        alive = tablet.watch(1)
        silent = not {0x23, 0x27} & set(tablet.seen)
        check(
            "camera, microphone and unknown packets are ignored",
            alive and silent and tablet.seen[p.FRAME] > frames,
        )

        since = len(host.events)
        tablet.close()
        host.wait_state("waiting", since)
        check("a tablet that leaves puts the host back to waiting", True)
        tablet = Tablet.wifi(address, port, invitation.pin)
        check(
            "it reconnects without a code", tablet.sign_in(peer, secret)["type"] == "session_ready"
        )
        tablet.hello(1200, 1920, 30, 8)
        tablet.watch(4, until=lambda: tablet.seen[p.FRAME] > 20)
        check("video resumes", tablet.seen[p.FRAME] > 20)
        started = time.monotonic()
        ended = not tablet.watch(12, answer=False)
        check("a silent tablet is dropped", ended, f"after {time.monotonic() - started:.1f} s")
        tablet.close()

        host.send("invite")
        host.wait(lambda: host.wifi["invitation"])
        invitation = c.parse_invitation(host.wifi["invitation"], int(time.time()))
        tablet = Tablet.wifi(address, port, invitation.pin)
        answer = tablet.ask(
            "pair_request",
            invitation_id=c.b64encode(invitation.id),
            token=c.b64encode(invitation.token),
            peer_id=c.b64encode(secrets.token_bytes(16)),
            secret=c.b64encode(secrets.token_bytes(32)),
            label="QR",
        )
        host.wait(lambda: host.wifi["approval"])
        host.send("decline", value=host.wifi["approval"])
        check(
            "a QR request can be declined",
            (answer["type"], tablet.answer().get("code")) == ("pair_pending", "rejected"),
        )
        tablet.close()

        host.send("revoke", value=c.b64encode(peer))
        host.wait(lambda: not host.wifi["peers"])
        tablet = Tablet.wifi(address, port, invitation.pin)
        check(
            "a removed tablet can't sign in", tablet.sign_in(peer, secret).get("code") == "revoked"
        )
        tablet.close()
        host.send("sharing", value=False)
        host.wait(lambda: not host.wifi["enabled"] and not host.wifi["port"])
        with socket.socket() as sock:
            sock.settimeout(1)
            check("turning sharing off closes the port", sock.connect_ex((address, port)) != 0)
        check(
            "only the encrypted vault is written",
            [f.name for f in scratch.iterdir()] == ["wifi.dpapi"],
        )
        host.quit()
    finally:
        host.stop()


ADB = """import sys
a = " ".join(sys.argv[1:])
if a == "devices -l":
    print("List of devices attached\\nSERIAL7 device product:p model:M device:d transport_id:1")
elif "pm list packages" in a:
    print("package:com.rokpolar.otter uid:10251")
    print("sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid")
    for state in ("0A", "01"):
        print("0: 0100007F:6A2F 00000000:0000", state, "00000000:00000000 00:00000000 00000000 10251 0 1")
elif "tcp:0" in a:
    print({port})
"""


def layout():
    from otter_sidecar.backends.win32 import DISPLAY_ATTACHED, DISPLAY_PRIMARY
    from otter_sidecar.backends.windows import WindowsBackend

    backend = WindowsBackend.__new__(WindowsBackend)
    backend.user = load_user32()

    return sorted(
        (backend._identity(device), bool(device.flags & DISPLAY_PRIMARY), backend._geometry(mode))
        for device, mode in backend._displays()
        if device.flags & DISPLAY_ATTACHED
    )


def layout_returns(before):
    """The host says "paused" at once and tidies up right after."""
    limit = time.monotonic() + 5
    while layout() != before and time.monotonic() < limit:
        time.sleep(0.05)
    return layout() == before


def check_usb(app, scratch):
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(10)
    stub = scratch / "가짜 adb"
    stub.mkdir()
    (stub / "adb.py").write_text(
        ADB.replace("{port}", str(listener.getsockname()[1])), encoding="utf-8"
    )
    (stub / "adb.cmd").write_text(f'@"{sys.executable}" "%~dp0adb.py" %*\n', encoding="ascii")
    before = layout()
    host = Host(app, scratch, OTTER_ADB=str(stub / "adb.cmd"))
    size = (1920, 1200)
    try:
        for position in ("right", "left", "above", "below"):
            host.send("start", options={"mode": "extend", "position": position, "fps": 60})
            tablet = Tablet(listener.accept()[0])
            tablet.hello(*size, 60, 18)
            flags = p.CAPS_EXTENDED | p.CAPS_INPUT | p.CAPS_GESTURES | p.CAPS_WIFI_PAIRING
            check_video(f"USB extend {position}", tablet, 3, *size, 60, flags)
            if position != "below":
                since = len(host.events)
                host.send("pause")
                check("pausing hangs up", not tablet.watch(5))
                host.wait_state("paused", since)
                check(f"the layout is back after {position}", layout_returns(before))
                tablet.close()

        host.send("sharing", value=True)
        host.wait(lambda: host.wifi.get("port"))
        tablet.send(c.WIFI_OFFER, c.wifi_offer("케이블 태블릿"))
        tablet.watch(3, until=lambda: host.wifi["usbToken"])
        host.send("provision", value=host.wifi["usbToken"])
        body = None
        while body is None:
            kind, data = tablet.packet(time.monotonic() + 5)
            body = data if kind == c.WIFI_PROVISION else None
        offer = c.parse_control(c.WIFI_PROVISION, body)
        peer, secret = c.b64decode(offer["peerId"]), body[2 + 32 + 16 : 2 + 32 + 16 + 32]
        tablet.send(c.WIFI_PROVISION_RESULT, c.wifi_provision_result(peer, 0))
        tablet.watch(3, until=lambda: host.wifi["peers"])
        check(
            "the cable saves the tablet for Wi-Fi",
            host.wifi["peers"][0]["label"] == "케이블 태블릿",
        )
        since = len(host.events)
        host.send("start", options={"mode": "mirror", "transport": {"kind": "wifi"}})
        tablet.watch(5)
        host.wait_state("waiting", since)
        tablet.close()
        address = next(a for a in host.wifi["addresses"] if "#" in a).split(": ")[1].split("  ")[0]
        tablet = Tablet.wifi(address, host.wifi["port"], b"")
        check("and it signs in over Wi-Fi", tablet.sign_in(peer, secret)["type"] == "session_ready")
        tablet.close()
        host.quit()
        check("the layout is back at the end", layout_returns(before))
    finally:
        host.stop()
        listener.close()


def play_tablet(address, file, code, seconds):
    """Prints one word per step, for windows/tests/Otter.Packaged.Qa."""
    reply = discover(address, b"")
    tablet = Tablet.wifi(address, reply.tcp_port, reply.host_hint)
    if code:
        peer, secret = secrets.token_bytes(16), secrets.token_bytes(32)
        answer = tablet.pair_by_code(peer, secret, code.replace(" ", ""), "한글 태블릿")
        print(answer.get("code", answer["type"]), flush=True)
        answer = tablet.answer(60)
        print(answer.get("code", answer["type"]), flush=True)
        if answer["type"] != "pair_accepted":
            return
        file.write_bytes(peer + secret)
    saved = file.read_bytes()
    answer = tablet.sign_in(saved[:16], saved[16:])
    print(answer.get("code", answer["type"]), flush=True)
    if answer["type"] == "session_ready":
        tablet.hello(1920, 1200, 30, 8)
        stayed = tablet.watch(seconds)
        print("frames", tablet.seen[p.FRAME], "left" if stayed else "dropped", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("connection", choices=("wifi", "usb", "tablet"))
    parser.add_argument("address", nargs="?")
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--code")
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument(
        "--app", type=Path, default=ROOT / "build/windows", help="the published app"
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.connection == "tablet":
        return play_tablet(args.address, args.file, args.code, args.seconds)
    with tempfile.TemporaryDirectory(prefix="오터 검증 ") as scratch:
        try:
            (check_wifi if args.connection == "wifi" else check_usb)(
                args.app.resolve(), Path(scratch)
            )
        except Exception as error:
            check(f"finished ({type(error).__name__})", False, error)
            raise
        finally:
            print(f"{len(FAILED)} failed" if FAILED else "every check passed")
    sys.exit(bool(FAILED))


if __name__ == "__main__":
    main()
