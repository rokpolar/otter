"""Shared Wi-Fi contract vectors (protocol/vectors/wifi_v1.json), also run by Swift and Android."""

import json
import socket
import struct
import threading
import unittest
from pathlib import Path

from otter_sidecar.network import contract as c
from otter_sidecar.protocol import read_exact

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "protocol/vectors/wifi_v1.json").read_text(
        encoding="utf-8"
    )
)


def read_frame(sock, stop) -> bytes:
    (length,) = struct.unpack("<I", read_exact(sock, 4, stop))
    c.check_frame_length(length)
    return read_exact(sock, length, stop)


class WifiVectorTests(unittest.TestCase):
    def test_constants(self):
        k = VECTORS["constants"]
        self.assertEqual(k["prefaceMagic"].encode(), c.PREFACE_MAGIC)
        self.assertEqual(k["networkVersion"], c.NETWORK_VERSION)
        self.assertEqual(
            k["features"], {"heartbeat": c.FEATURE_HEARTBEAT, "recvReport": c.FEATURE_RECV_REPORT}
        )
        self.assertEqual(k["maxAuthMessage"], c.MAX_AUTH_MESSAGE)
        self.assertEqual(bytes.fromhex(k["proofDomain"]), c.PROOF_DOMAIN)
        self.assertEqual(k["invitationPrefix"], c.INVITATION_PREFIX)
        self.assertEqual(k["maxInvitationJson"], c.MAX_INVITATION_JSON)
        self.assertEqual(k["expirySkewSeconds"], c.EXPIRY_SKEW_SECONDS)
        self.assertEqual(k["preferredTcpPort"], c.PREFERRED_TCP_PORT)
        self.assertEqual(
            (k["discoveryGroup"], k["discoveryPort"]), (c.DISCOVERY_GROUP, c.DISCOVERY_PORT)
        )
        self.assertEqual(k["discoveryMagic"].encode(), c.DISCOVERY_MAGIC)
        self.assertEqual(k["maxDiscoveryDatagram"], c.MAX_DISCOVERY_DATAGRAM)
        self.assertEqual(sorted(k["errorCodes"]), sorted(c.ERROR_CODES))
        types = (
            c.PING,
            c.PONG,
            c.RECV_REPORT,
            c.WIFI_OFFER,
            c.WIFI_PROVISION,
            c.WIFI_PROVISION_RESULT,
        )
        self.assertEqual(tuple(k["controlTypes"].values()), types)
        from otter_sidecar.protocol import CAPS_WIFI_PAIRING, PacketType

        self.assertEqual(k["capsWifiPairing"], CAPS_WIFI_PAIRING)
        # New control types never collide with media or existing optional packets.
        self.assertFalse(set(types) & {int(t) for t in PacketType})

    def test_preface(self):
        for case in VECTORS["preface"]:
            with self.subTest(case["name"]):
                data, want = bytes.fromhex(case["bytes"]), case["expect"]
                if want["result"] == "ok":
                    self.assertEqual(
                        c.parse_preface(data), c.Preface(want["version"], want["features"])
                    )
                    if case.get("canonical"):
                        self.assertEqual(c.preface(want["features"]), data)
                else:
                    with self.assertRaises(c.ContractError) as caught:
                        c.parse_preface(data)
                    self.assertEqual(caught.exception.code, want["result"])

    def test_frames(self):
        for case in VECTORS["frames"]:
            with self.subTest(case["name"]):
                left, right = socket.socketpair()
                wire = bytes.fromhex(case["stream"])
                worker = threading.Thread(target=lambda: (right.sendall(wire), right.close()))
                worker.start()
                try:
                    for want in case["expect"]:
                        self.assertEqual(
                            len(read_frame(left, threading.Event())), want["bodyLength"]
                        )
                    error = c.ContractError if case["end"] == "reject" else ConnectionError
                    self.assertRaises(error, read_frame, left, threading.Event())
                finally:
                    worker.join()
                    left.close()

    def test_messages(self):
        for case in VECTORS["messages"]:
            with self.subTest(case["name"]):
                body, want = bytes.fromhex(case["body"]), case["expect"]
                if want is None:
                    self.assertRaises(c.ContractError, c.parse_message, body)
                    continue
                self.assertEqual(c.parse_message(body), want)
                if case.get("canonical"):
                    self.assertEqual(c.encode_message(want), struct.pack("<I", len(body)) + body)

    def test_pin_proofs(self):
        for case in VECTORS["pinProofs"]:
            fields = [c.b64decode(case[key]) for key in ("pin", "peerId", "sessionId", "nonce")]
            self.assertEqual(c.pin_mac(case["code"], *fields), c.b64decode(case["mac"]))

    def test_proofs(self):
        def args(case):
            return [c.b64decode(case[k]) for k in ("secret", "pin", "peerId", "sessionId", "nonce")]

        for case in VECTORS["proofs"]:
            with self.subTest(case["name"]):
                secret, pin, peer, session, nonce = args(case)
                self.assertEqual(
                    c.proof_transcript(pin, peer, session, nonce).hex(), case["transcript"]
                )
                mac = c.proof_mac(secret, pin, peer, session, nonce)
                self.assertEqual(c.b64encode(mac), case["mac"])
                self.assertTrue(c.verify_proof(secret, pin, peer, session, nonce, mac))
        base = VECTORS["proofs"][0]
        for case in VECTORS["proofMismatches"]:
            with self.subTest(case["name"]):
                changed = base | {case["field"]: case["value"]}
                self.assertFalse(c.verify_proof(*args(changed), c.b64decode(changed["mac"])))

    def test_spki_pin(self):
        v = VECTORS["spkiPin"]
        der = bytes.fromhex(v["certificate"])
        self.assertEqual(c.certificate_spki(der).hex(), v["spki"])
        self.assertEqual(c.b64encode(c.spki_pin(der)), v["pin"])
        self.assertRaises(c.ContractError, c.spki_pin, der[:-1])
        self.assertRaises(c.ContractError, c.spki_pin, der[:40])

    def test_invitations(self):
        for case in VECTORS["invitations"]:
            with self.subTest(case["name"]):
                want = case["expect"]
                if "error" in want:
                    with self.assertRaises(c.ContractError) as caught:
                        c.parse_invitation(case["text"], case["now"])
                    if want["error"] != "invalid":
                        self.assertEqual(caught.exception.code, want["error"])
                    continue
                got = c.parse_invitation(case["text"], case["now"])
                self.assertEqual(c.b64encode(got.id), want["id"])
                self.assertEqual(c.b64encode(got.token), want["token"])
                self.assertEqual(c.b64encode(got.pin), want["pin"])
                self.assertEqual(
                    [{"host": e.host, "port": e.port} for e in got.endpoints], want["endpoints"]
                )
                self.assertEqual((got.expires, got.label), (want["exp"], want["label"]))
                if case.get("canonical"):
                    self.assertEqual(c.encode_invitation(got), case["text"])

    def test_discovery(self):
        for case in VECTORS["discovery"]:
            with self.subTest(case["name"]):
                data, want = bytes.fromhex(case["bytes"]), case["expect"]
                got = c.parse_discovery(data)
                if want is None:
                    self.assertIsNone(got)
                    continue
                self.assertEqual(
                    (got.kind, got.request_id.hex(), got.pairing_open),
                    (want["kind"], want["requestId"], want["pairingOpen"]),
                )
                if got.kind != "probe":
                    self.assertEqual(
                        (got.tcp_port, got.host_hint.hex(), got.label),
                        (want["tcpPort"], want["hostHint"], want["label"]),
                    )
                if case.get("canonical"):
                    self.assertEqual(c.encode_discovery(got), data)

    def test_controls(self):
        for case in VECTORS["controls"]:
            with self.subTest(case["name"]):
                body, want, kind = bytes.fromhex(case["body"]), case["expect"], case["type"]
                self.assertEqual(c.parse_control(kind, body), want)
                if not case.get("canonical"):
                    continue
                if kind in (c.PING, c.PONG):
                    built = c.ping(want["seq"], want["timeMicros"])
                elif kind == c.RECV_REPORT:
                    built = c.recv_report(*want.values())
                elif kind == c.WIFI_OFFER:
                    built = c.wifi_offer(want["label"])
                elif kind == c.WIFI_PROVISION:
                    endpoints = [c.Endpoint(e["host"], e["port"]) for e in want["endpoints"]]
                    built = c.wifi_provision(
                        c.b64decode(want["pin"]),
                        c.b64decode(want["peerId"]),
                        c.b64decode(want["secret"]),
                        want["label"],
                        endpoints,
                    )
                else:
                    built = c.wifi_provision_result(c.b64decode(want["peerId"]), want["status"])
                self.assertEqual(built, body)


if __name__ == "__main__":
    unittest.main()
