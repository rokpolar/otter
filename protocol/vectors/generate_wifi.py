"""Writes wifi_v1.json, the shared Wi-Fi network contract test vectors (docs/WIFI-PROTOCOL.md).

Builds every byte with the standard library only (struct, base64, hashlib, hmac), independent of
the Python, Swift and Kotlin implementations under test. Output is deterministic.
Run: python3 protocol/vectors/generate_wifi.py
"""

import base64
import hashlib
import hmac
import json
import struct
from pathlib import Path

# --- Constants (docs/WIFI-PROTOCOL.md) -------------------------------------------------------

PREFACE_MAGIC = b"OTWF"
NETWORK_VERSION = 1
FEATURE_HEARTBEAT, FEATURE_RECV_REPORT = 0x0001, 0x0002
MAX_AUTH_MESSAGE = 16 * 1024
PROOF_DOMAIN = b"otter-wifi-proof-v1\x00"
INVITATION_PREFIX = "otter-pair:"
MAX_INVITATION_JSON = 1024
EXPIRY_SKEW_SECONDS = 300
DISCOVERY_MAGIC = b"OTDC"
DISCOVERY_GROUP, DISCOVERY_PORT, PREFERRED_TCP_PORT = "224.0.0.184", 27185, 27184
MAX_DISCOVERY_DATAGRAM = 512
PING, PONG, RECV_REPORT, WIFI_OFFER, WIFI_PROVISION, WIFI_PROVISION_RESULT = range(0x12, 0x18)
ERROR_CODES = [
    "busy",
    "incompatible_version",
    "revoked",
    "invalid_token",
    "expired_invitation",
    "invalid_proof",
    "protocol_error",
    "rate_limited",
    "rejected",
]


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def canonical_json(obj) -> bytes:
    # Sorted keys, no whitespace, raw UTF-8; only '"' and '\' are escaped (labels forbid controls).
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def frame(body: bytes) -> bytes:
    return struct.pack("<I", len(body)) + body


# Deterministic test material. Never use these values outside tests.
PEER_ID = bytes(range(0x10, 0x20))
SECRET = bytes(range(0x20, 0x40))
INVITATION_ID = bytes(range(0x40, 0x50))
TOKEN = bytes(range(0x50, 0x70))
SESSION_ID = bytes(range(0x70, 0x80))
NONCE = bytes(range(0x80, 0xA0))
MAC_EXAMPLE = bytes(range(0xA0, 0xC0))

# Self-signed ECDSA P-256 certificate (CN=Otter Host, 2026-12-01..2036-12-01) made once with
# `openssl req -x509 -newkey ec ...`; its private key was discarded. Used only for SPKI pin
# extraction, so the vectors never contain a private key.
TEST_CERT = bytes.fromhex(
    "308201513081f8a00302010202080123456789abcdef300a06082a8648ce3d04030230153113301106035504"
    "030c0a4f7474657220486f7374301e170d3236313230313030303030305a170d333631323031303030303030"
    "5a30153113301106035504030c0a4f7474657220486f73743059301306072a8648ce3d020106082a8648ce3d"
    "030107034200040e4271b20532f59b721beab3c95faf7a1629dd42664d38d74993fbd901361d4f19ad3b7554"
    "f870e5b78e8d1b9715967d0949536489c7fabcda227129cb8c6395a3323030301d0603551d0e04160414a8aa"
    "4625b5f444d5398ae05bc3c11a19573ae2ce300f0603551d130101ff040530030101ff300a06082a8648ce3d"
    "0403020348003045022003f9e2ebc1371fb25345f4e5ede051ff9aad20e99091334b3368de6d2945e2fe0221"
    "00f501fb73817ff7f805fc87c395cd6d8fee31237204f61507fa3ca7fb068ed90b"
)


def der_children(data: bytes):
    """Yields (tag, full TLV bytes, content bytes) for each DER element in data."""
    i = 0
    while i < len(data):
        tag, first = data[i], data[i + 1]
        if first < 0x80:
            length, header = first, 2
        else:
            n = first & 0x7F
            length, header = int.from_bytes(data[i + 2 : i + 2 + n], "big"), 2 + n
        yield tag, data[i : i + header + length], data[i + header : i + header + length]
        i += header + length


def spki_of(cert: bytes) -> bytes:
    (_, _, certificate), = der_children(cert)
    _, _, tbs = next(der_children(certificate))
    fields = list(der_children(tbs))
    offset = 1 if fields[0][0] == 0xA0 else 0  # [0] EXPLICIT version
    return fields[offset + 5][1]  # serial, signature, issuer, validity, subject, SPKI


HOST_SPKI = spki_of(TEST_CERT)
HOST_PIN = hashlib.sha256(HOST_SPKI).digest()
assert HOST_PIN.hex() == "c236beb971dfd425464ef1ca1fb352bafc0a2b777088f1ca1162fc7835b255c2"


# --- Preface ---------------------------------------------------------------------------------


def preface(version=NETWORK_VERSION, features=0, magic=PREFACE_MAGIC):
    return magic + struct.pack("<HH", version, features)


def preface_case(name, data, expect, canonical=False):
    case = {"name": name, "bytes": data.hex(), "expect": expect}
    return case | ({"canonical": True} if canonical else {})


PREFACES = [
    preface_case("heartbeat and receive reports", preface(features=3),
                 {"result": "ok", "version": 1, "features": 3}, canonical=True),
    preface_case("no optional features", preface(), {"result": "ok", "version": 1, "features": 0},
                 canonical=True),
    preface_case("unknown feature bits are dropped", preface(features=0xFFFF),
                 {"result": "ok", "version": 1, "features": 3}),
    preface_case("version 2 is incompatible", preface(version=2),
                 {"result": "incompatible_version", "version": 2}),
    preface_case("version 0 is incompatible", preface(version=0),
                 {"result": "incompatible_version", "version": 0}),
    preface_case("version 65535 is incompatible", preface(version=0xFFFF),
                 {"result": "incompatible_version", "version": 0xFFFF}),
    preface_case("lowercase magic is not Otter", preface(magic=b"otwf"), {"result": "not_otter"}),
    preface_case("wrong magic is not Otter", preface(magic=b"OTWG"), {"result": "not_otter"}),
    preface_case("a HELLO packet is not Otter", bytes.fromhex("1300000001010080"),
                 {"result": "not_otter"}),
    preface_case("TLS-less HTTP is not Otter", b"GET / HT", {"result": "not_otter"}),
]

# --- Authentication message framing ----------------------------------------------------------

HELLO_PACKET = struct.pack("<IBHIIIHH", 19, 0x01, 1, 1920, 1200, 320, 30, 18)

FRAMES = [
    {
        "name": "two coalesced messages keep their boundaries",
        "stream": (frame(b'{"type":"session_ready","v":1}') + frame(b"{}")).hex(),
        "expect": [{"bodyLength": 30}, {"bodyLength": 2}],
        "end": "eof",
    },
    {"name": "zero length is rejected", "stream": frame(b"").hex(), "expect": [], "end": "reject"},
    {
        "name": "length above 16 KiB is rejected before reading the body",
        "stream": struct.pack("<I", MAX_AUTH_MESSAGE + 1).hex(),
        "expect": [],
        "end": "reject",
    },
    {
        # Media sent before SESSION_READY frames as a 19-byte message that then fails as JSON.
        "name": "a media HELLO packet frames as a 19-byte message",
        "stream": HELLO_PACKET.hex(),
        "expect": [{"bodyLength": 19}],
        "end": "eof",
    },
    {
        "name": "length of exactly 16 KiB is accepted by the framer",
        "stream": (struct.pack("<I", MAX_AUTH_MESSAGE) + b" " * MAX_AUTH_MESSAGE).hex(),
        "expect": [{"bodyLength": MAX_AUTH_MESSAGE}],
        "end": "eof",
    },
    {
        "name": "truncated body ends the stream",
        "stream": (struct.pack("<I", 10) + b"{}").hex(),
        "expect": [],
        "end": "eof",
    },
    {
        "name": "length 0xFFFFFFFF is rejected, not read as -1",
        "stream": struct.pack("<I", 0xFFFF_FFFF).hex(),
        "expect": [],
        "end": "reject",
    },
    {
        "name": "a big-endian length is rejected",
        "stream": (struct.pack(">I", 2) + b"{}").hex(),
        "expect": [],
        "end": "reject",
    },
    {
        "name": "a good message is delivered before a hostile length",
        "stream": (frame(b"{}") + struct.pack("<I", MAX_AUTH_MESSAGE + 1)).hex(),
        "expect": [{"bodyLength": 2}],
        "end": "reject",
    },
    {"name": "stream ends inside the length", "stream": "020000", "expect": [], "end": "eof"},
]

# --- Authentication messages -----------------------------------------------------------------


def msg(type_, **fields):
    return {"v": 1, "type": type_} | fields


def pin_proof(code):
    salt = b"otter-wifi-pin-v1\0" + struct.pack("<H", 1) + HOST_PIN + PEER_ID + SESSION_ID + NONCE
    assert len(salt) == 116
    mac = hashlib.pbkdf2_hmac("sha256", code.encode("ascii"), salt, 100_000, dklen=32)
    return dict(code=code, salt=salt.hex(), pin=b64(HOST_PIN), peerId=b64(PEER_ID),
                sessionId=b64(SESSION_ID), nonce=b64(NONCE), mac=b64(mac))


PIN_PROOFS = [pin_proof(code) for code in ("004291", "000000", "999999")]
PIN_START = msg("pin_pair_start", peer_id=b64(PEER_ID))
PIN_REQUEST = msg("pin_pair_request", peer_id=b64(PEER_ID), secret=b64(SECRET),
                  label="Galaxy Tab S9", mac=PIN_PROOFS[0]["mac"])
PAIR_REQUEST = msg("pair_request", invitation_id=b64(INVITATION_ID), token=b64(TOKEN),
                   peer_id=b64(PEER_ID), secret=b64(SECRET), label="Galaxy Tab S9")
CONNECT_REQUEST = msg("connect_request", peer_id=b64(PEER_ID))
CHALLENGE = msg("challenge", session_id=b64(SESSION_ID), nonce=b64(NONCE))
PROOF = msg("proof", mac=b64(MAC_EXAMPLE))


def message_case(name, body, expect, canonical=False):
    raw = body if isinstance(body, bytes) else body.encode()
    case = {"name": name, "body": raw.hex(), "expect": expect}
    return case | ({"canonical": True} if canonical else {})


def canonical_case(name, obj):
    return message_case(name, canonical_json(obj), obj, canonical=True)


def replace(obj, **fields):
    return canonical_json(obj | fields)


def reject(name, body):
    return message_case(name, body, None)


def bad(**fields):
    return replace(CONNECT_REQUEST, **fields)


def raw_pair(label_json: str) -> bytes:
    # pair_request with a hand-written (possibly escaped) label literal.
    head = canonical_json(PAIR_REQUEST)
    start = head.index(b'"label":') + len(b'"label":')
    end = head.index(b',"peer_id"')
    return head[:start] + label_json.encode() + head[end:]


LONG_LABEL = "가" * 21 + "a"  # 63 + 1 = 64 UTF-8 bytes
MESSAGES = [
    canonical_case("pin_pair_start", PIN_START),
    canonical_case("pin_pair_request", PIN_REQUEST),
    canonical_case("pair_request", PAIR_REQUEST),
    canonical_case("pair_pending", msg("pair_pending")),
    canonical_case("pair_accepted", msg("pair_accepted")),
    canonical_case("connect_request", CONNECT_REQUEST),
    canonical_case("challenge", CHALLENGE),
    canonical_case("proof", PROOF),
    canonical_case("session_ready", msg("session_ready")),
    *[canonical_case(f"error {code}", msg("error", code=code)) for code in ERROR_CODES],
    canonical_case("busy error with retry hint", msg("error", code="busy", retry_after_ms=2000)),
    canonical_case("label of exactly 64 UTF-8 bytes", PAIR_REQUEST | {"label": LONG_LABEL}),
    canonical_case("label with quote and backslash", PAIR_REQUEST | {"label": 'Rok\'s "Tab" \\ 2'}),
    message_case(
        "whitespace and key order are not significant to readers",
        '\r\n { "v" : 1 ,\t"peer_id" : "' + b64(PEER_ID) + '", "type":"connect_request" } \n',
        CONNECT_REQUEST,
    ),
    message_case("escaped characters decode before validation",
                 raw_pair('"Tab \\u00e9\\/\\ud83d\\ude00"'),
                 PAIR_REQUEST | {"label": "Tab é/\U0001F600"}),
    # JSON-level rejections
    reject("duplicate key", '{"v":1,"type":"session_ready","type":"session_ready"}'),
    reject("duplicate key spelled with an escape", '{"v":1,"type":"session_ready","\\u0074ype":"x"}'),
    reject("UTF-8 byte order mark", b"\xef\xbb\xbf" + canonical_json(msg("session_ready"))),
    reject("invalid UTF-8", raw_pair('"Tab X"').replace(b"Tab X", b"Tab \xff")),
    reject("overlong UTF-8 encoding", raw_pair('"Tab "').replace(b'"Tab "', b'"Tab \xc0\xaf"')),
    reject("lone surrogate escape", raw_pair('"Tab \\ud800"')),
    reject("raw control character inside a string", raw_pair('"Tab\tS9"')),
    reject("trailing bytes after the object", canonical_json(msg("session_ready")) + b"x"),
    reject("two objects", canonical_json(msg("session_ready")) * 2),
    reject("top-level array", b'[{"v":1,"type":"session_ready"}]'),
    reject("empty object", b"{}"),
    reject("nested object value", b'{"v":1,"type":"session_ready","x":{}}'),
    reject("null value", b'{"v":1,"type":"session_ready","x":null}'),
    reject("fractional version", b'{"v":1.0,"type":"session_ready"}'),
    reject("exponent version", b'{"v":1e0,"type":"session_ready"}'),
    reject("negative integer", canonical_json(msg("error", code="busy", retry_after_ms=-1))),
    reject("leading zero integer", b'{"v":01,"type":"session_ready"}'),
    reject("integer above 2^53-1", canonical_json(msg("error", code="busy",
                                                       retry_after_ms=2**53))),
    reject("string version", b'{"v":"1","type":"session_ready"}'),
    reject("boolean type", b'{"v":1,"type":true}'),
    reject("unquoted key", b'{v:1,"type":"session_ready"}'),
    reject("single quotes", b"{'v':1,'type':'session_ready'}"),
    reject("trailing comma", b'{"v":1,"type":"session_ready",}'),
    reject("NaN literal", b'{"v":NaN,"type":"session_ready"}'),
    # Schema rejections
    reject("version 2", canonical_json(msg("session_ready") | {"v": 2})),
    reject("missing version", b'{"type":"session_ready"}'),
    reject("missing type", b'{"v":1}'),
    reject("unknown type", canonical_json(msg("hello"))),
    reject("unknown field", canonical_json(msg("session_ready", extra="x"))),
    reject("raw PIN forbidden", canonical_json(PIN_START | {"code": "004291"})),
    reject("short PIN proof", canonical_json(PIN_REQUEST | {"mac": b64(bytes(31))})),
    reject("missing field", canonical_json(msg("challenge", nonce=b64(NONCE)))),
    reject("padded base64url", bad(peer_id=b64(PEER_ID) + "==")),
    reject("standard base64 alphabet", bad(peer_id=base64.b64encode(b"\xfb" * 16).decode()
                                            .rstrip("="))),
    reject("non-canonical trailing bits", bad(peer_id=b64(PEER_ID)[:-1] + "x")),
    reject("peer_id of 15 bytes", bad(peer_id=b64(PEER_ID[:15]))),
    reject("peer_id of 17 bytes", bad(peer_id=b64(PEER_ID + b"\x00"))),
    reject("base64url with whitespace", bad(peer_id=b64(PEER_ID)[:10] + " " + b64(PEER_ID)[10:])),
    reject("array where a string is required", b'{"v":1,"type":"connect_request","peer_id":["a"]}'),
    reject("empty label", replace(PAIR_REQUEST, label="")),
    reject("label of 65 UTF-8 bytes", replace(PAIR_REQUEST, label=LONG_LABEL + "b")),
    reject("label with an escaped control character", raw_pair('"Tab\\u0007"')),
    reject("label with DEL", replace(PAIR_REQUEST, label="Tab\x7f")),
    reject("label with a C1 control", replace(PAIR_REQUEST, label="Tab\x85")),
    reject("unknown error code", canonical_json(msg("error", code="nope"))),
    reject("retry hint above ten minutes", canonical_json(msg("error", code="busy",
                                                              retry_after_ms=600_001))),
    reject("16 KiB of whitespace is not a message", b" " * MAX_AUTH_MESSAGE),
    reject("media HELLO body", HELLO_PACKET[4:]),
    # Resource exhaustion and truncation
    reject("deeply nested arrays", b'{"v":1,"type":"session_ready","x":' + b"[" * 16_000),
    reject("deeply nested objects", b'{"a":' * 3_200),
    reject("integer of 4000 digits", b'{"type":"session_ready","v":' + b"9" * 4_000 + b"}"),
    reject("integer of 2^64 + 1 does not wrap to version 1",
           b'{"type":"session_ready","v":' + str(2**64 + 1).encode() + b"}"),
    reject("truncated object", canonical_json(CONNECT_REQUEST)[:-1]),
    reject("truncated string", canonical_json(CONNECT_REQUEST)[:-4]),
    reject("truncated escape", b'{"v":1,"type":"session_ready\\u00'),
    reject("unknown escape", b'{"v":1,"type":"session\\_ready"}'),
    reject("NUL after the object", canonical_json(msg("session_ready")) + b"\x00"),
    reject("label with an escaped NUL", raw_pair('"Tab\\u0000S9"')),
    reject("lone low surrogate escape", raw_pair('"Tab \\udc00"')),
    reject("empty mac", canonical_json(msg("proof", mac=""))),
    reject("proof of 33 bytes", canonical_json(msg("proof", mac=b64(bytes(33))))),
    reject("challenge with a short nonce",
           canonical_json(CHALLENGE | {"nonce": b64(NONCE[:16])})),
]

# --- Reconnection proof ----------------------------------------------------------------------


def transcript(pin, peer_id, session_id, nonce, version=NETWORK_VERSION):
    return PROOF_DOMAIN + struct.pack("<H", version) + pin + peer_id + session_id + nonce


def proof_case(name, secret, pin, peer_id, session_id, nonce):
    data = transcript(pin, peer_id, session_id, nonce)
    assert len(data) == 118
    mac = hmac.new(secret, data, hashlib.sha256).digest()
    return {
        "name": name,
        "secret": b64(secret),
        "pin": b64(pin),
        "peerId": b64(peer_id),
        "sessionId": b64(session_id),
        "nonce": b64(nonce),
        "transcript": data.hex(),
        "mac": b64(mac),
        "macHex": mac.hex(),
    }


PROOFS = [
    proof_case("test certificate pin", SECRET, HOST_PIN, PEER_ID, SESSION_ID, NONCE),
    proof_case("all-zero inputs", bytes(32), bytes(32), bytes(16), bytes(16), bytes(32)),
    proof_case("all-ones inputs", b"\xff" * 32, b"\xff" * 32, b"\xff" * 16, b"\xff" * 16,
               b"\xff" * 32),
]
# Each must NOT verify against PROOFS[0]'s expected mac.
PROOF_MISMATCHES = [
    {"name": "flipped last bit of mac", "field": "mac",
     "value": b64(bytes.fromhex(PROOFS[0]["macHex"])[:-1]
                  + bytes([bytes.fromhex(PROOFS[0]["macHex"])[-1] ^ 1]))},
    {"name": "different nonce", "field": "nonce", "value": b64(NONCE[::-1])},
    {"name": "different session id", "field": "sessionId", "value": b64(SESSION_ID[::-1])},
    {"name": "different peer id", "field": "peerId", "value": b64(PEER_ID[::-1])},
    {"name": "different host pin", "field": "pin", "value": b64(HOST_PIN[::-1])},
    {"name": "different secret", "field": "secret", "value": b64(SECRET[::-1])},
]

# --- SPKI pin --------------------------------------------------------------------------------

PINS = {
    "certificate": TEST_CERT.hex(),
    "spki": HOST_SPKI.hex(),
    "pin": b64(HOST_PIN),
    "pinHex": HOST_PIN.hex(),
}

# --- Invitations -----------------------------------------------------------------------------

NOW = 1796000000  # fixed tablet clock (Unix seconds) for expiry checks
INVITATION = {
    "v": 1,
    "type": "invitation",
    "id": b64(INVITATION_ID),
    "token": b64(TOKEN),
    "pin": b64(HOST_PIN),
    "endpoints": ["192.168.1.123:27184", "[fd00::1:2]:27184"],
    "exp": NOW + 120,
    "label": "Rok's MacBook Pro",
}


def invitation_text(obj=None, raw: bytes | None = None):
    payload = raw if raw is not None else canonical_json(obj)
    return INVITATION_PREFIX + b64(payload)


def endpoint_fields(text):
    host, _, port = text.rpartition(":")
    return {"host": host.strip("[]"), "port": int(port)}


def invitation_case(name, text, expect, now=NOW, canonical=False):
    case = {"name": name, "text": text, "now": now, "expect": expect}
    return case | ({"canonical": True} if canonical else {})


def inv_ok(obj):
    return obj | {"endpoints": [endpoint_fields(e) for e in obj["endpoints"]]}


def inv_reject(name, text, reason="invalid", now=NOW):
    return invitation_case(name, text, {"error": reason}, now=now)


def inv(**fields):
    return invitation_text(INVITATION | fields)


LONGEST = "[0000:0000:0000:0000:0000:0000:0000:0001]:65535"
assert len(LONGEST) == 47
EIGHT = [f"10.0.0.{i}:27184" for i in range(1, 9)]
INVITATIONS = [
    invitation_case("IPv4 and IPv6 endpoints", invitation_text(INVITATION), inv_ok(INVITATION),
                    canonical=True),
    invitation_case("eight endpoints", inv(endpoints=EIGHT), inv_ok(INVITATION | {"endpoints": EIGHT}),
                    canonical=True),
    invitation_case("surrounding whitespace is trimmed", " \t" + invitation_text(INVITATION) + "\r\n",
                    inv_ok(INVITATION)),
    invitation_case("still valid within the clock-skew allowance", invitation_text(INVITATION),
                    inv_ok(INVITATION), now=NOW + 120 + EXPIRY_SKEW_SECONDS),
    invitation_case("highest port and zero octet", inv(endpoints=["10.0.0.0:65535"]),
                    inv_ok(INVITATION | {"endpoints": ["10.0.0.0:65535"]})),
    invitation_case("longest endpoint: uncompressed IPv6 with leading zeros",
                    inv(endpoints=[LONGEST]), inv_ok(INVITATION | {"endpoints": [LONGEST]})),
    invitation_case("IPv6 loopback and uppercase hex", inv(endpoints=["[::1]:1", "[FD00::A]:2"]),
                    inv_ok(INVITATION | {"endpoints": ["[::1]:1", "[FD00::A]:2"]})),
    inv_reject("expired beyond the clock-skew allowance", invitation_text(INVITATION),
               "expired_invitation", now=NOW + 120 + EXPIRY_SKEW_SECONDS + 1),
    inv_reject("wrong prefix", invitation_text(INVITATION).replace("otter-pair:", "otter-pairs:")),
    inv_reject("uppercase prefix", invitation_text(INVITATION).replace("otter-pair:", "OTTER-PAIR:")),
    inv_reject("missing payload", "otter-pair:"),
    inv_reject("padded payload", invitation_text(INVITATION) + "="),
    inv_reject("whitespace inside the payload",
               invitation_text(INVITATION)[:30] + " " + invitation_text(INVITATION)[30:]),
    inv_reject("invitation JSON above 1024 bytes",
               invitation_text(raw=canonical_json(INVITATION)[:-1] + b" " * 1024 + b"}")),
    inv_reject("duplicate key",
               invitation_text(raw=canonical_json(INVITATION)[:-1] + b',"v":1}')),
    inv_reject("version 2", inv(v=2)),
    inv_reject("wrong type", inv(type="pair_request")),
    inv_reject("unknown field", inv(extra=1)),
    inv_reject("missing token", invitation_text({k: v for k, v in INVITATION.items() if k != "token"})),
    inv_reject("pin of 31 bytes", inv(pin=b64(HOST_PIN[:31]))),
    inv_reject("token of 16 bytes", inv(token=b64(TOKEN[:16]))),
    inv_reject("no endpoints", inv(endpoints=[])),
    inv_reject("nine endpoints", inv(endpoints=EIGHT + ["10.0.0.9:27184"])),
    inv_reject("hostname endpoint", inv(endpoints=["otter.local:27184"])),
    inv_reject("IPv4 without port", inv(endpoints=["192.168.1.123"])),
    inv_reject("port 0", inv(endpoints=["192.168.1.123:0"])),
    inv_reject("port 65536", inv(endpoints=["192.168.1.123:65536"])),
    inv_reject("port with leading zero", inv(endpoints=["192.168.1.123:027184"])),
    inv_reject("octet above 255", inv(endpoints=["192.168.1.256:27184"])),
    inv_reject("octet with leading zero", inv(endpoints=["192.168.01.123:27184"])),
    inv_reject("three octets", inv(endpoints=["192.168.1:27184"])),
    inv_reject("IPv6 without brackets", inv(endpoints=["fd00::1:2:27184"])),
    inv_reject("IPv6 zone identifier", inv(endpoints=["[fe80::1%en0]:27184"])),
    inv_reject("invalid IPv6", inv(endpoints=["[fd00::g]:27184"])),
    inv_reject("IPv6 with two compressions", inv(endpoints=["[fd00::1::2]:27184"])),
    inv_reject("IPv6 with embedded IPv4", inv(endpoints=["[::ffff:192.168.1.1]:27184"])),
    inv_reject("IPv6 group of five digits", inv(endpoints=["[fd00::00001]:27184"])),
    inv_reject("IPv6 with nine groups", inv(endpoints=["[1:2:3:4:5:6:7:8:9]:27184"])),
    inv_reject("IPv6 with seven groups and no compression", inv(endpoints=["[1:2:3:4:5:6:7]:27184"])),
    inv_reject("empty IPv6 brackets", inv(endpoints=["[]:27184"])),
    inv_reject("non-string endpoint",
               invitation_text(raw=canonical_json(INVITATION).replace(
                   b'"192.168.1.123:27184"', b"27184"))),
    inv_reject("negative expiry", inv(exp=-1)),
    inv_reject("expiry above 2^53-1", inv(exp=2**53)),
    inv_reject("empty port", inv(endpoints=["192.168.1.123:"])),
    inv_reject("signed port", inv(endpoints=["192.168.1.123:+80"])),
    inv_reject("port that overflows 32 bits", inv(endpoints=["192.168.1.123:4294994480"])),
    inv_reject("empty endpoint", inv(endpoints=[""])),
    inv_reject("string expiry", inv(exp=str(NOW))),
    inv_reject("empty label", inv(label="")),
]

# --- UDP discovery ---------------------------------------------------------------------------

REQUEST_ID = bytes.fromhex("0123456789abcdef")


def discovery(kind, request_id=REQUEST_ID, flags=0, port=None, hint=b"", label=b"",
              version=1, magic=DISCOVERY_MAGIC, label_len=None, tail=b""):
    data = magic + struct.pack("<BBBB", version, kind, flags, 0) + request_id
    if port is not None:
        data += struct.pack("<H", port) + hint
        data += bytes([len(label) if label_len is None else label_len]) + label
    return data + tail


def announce(kind=2, request_id=bytes(8), flags=1, label="Rok's MacBook Pro".encode(), **kw):
    return discovery(kind, request_id=request_id, flags=flags, port=27184, hint=HOST_PIN[:8],
                     label=label, **kw)


def discovery_fields(kind, request_id=REQUEST_ID, pairing=False, port=None, label=None):
    fields = {"kind": kind, "requestId": request_id.hex(), "pairingOpen": pairing}
    if port is not None:
        fields |= {"tcpPort": port, "hostHint": HOST_PIN[:8].hex(), "label": label}
    return fields


def disc_case(name, data, expect, canonical=False):
    case = {"name": name, "bytes": data.hex(), "expect": expect}
    return case | ({"canonical": True} if canonical else {})


DISCOVERY = [
    disc_case("probe", discovery(1), discovery_fields("probe"), canonical=True),
    disc_case("announce with pairing open", announce(),
              discovery_fields("announce", bytes(8), True, 27184, "Rok's MacBook Pro"),
              canonical=True),
    disc_case("reply to a probe", announce(kind=3, request_id=REQUEST_ID, flags=0),
              discovery_fields("reply", REQUEST_ID, False, 27184, "Rok's MacBook Pro"),
              canonical=True),
    disc_case("Korean label", announce(label="민수의 맥북".encode()),
              discovery_fields("announce", bytes(8), True, 27184, "민수의 맥북"), canonical=True),
    disc_case("unknown flag bits, reserved byte and trailing bytes are ignored",
              announce(flags=0xFF, tail=b"\x00\x01")[:7] + b"\x09"
              + announce(flags=0xFF, tail=b"\x00\x01")[8:],
              discovery_fields("announce", bytes(8), True, 27184, "Rok's MacBook Pro")),
    disc_case("probe trailing bytes are ignored", discovery(1, tail=b"\xff" * 4),
              discovery_fields("probe")),
    disc_case("datagram of exactly 512 bytes is accepted", announce(tail=bytes(512 - len(announce()))),
              discovery_fields("announce", bytes(8), True, 27184, "Rok's MacBook Pro")),
    disc_case("datagram above 512 bytes is ignored", announce(tail=bytes(513 - len(announce()))), None),
    disc_case("empty datagram", b"", None),
    disc_case("label length of 255", announce(label_len=255), None),
    disc_case("wrong magic", discovery(1, magic=b"OTDD"), None),
    disc_case("version 2", discovery(1, version=2), None),
    disc_case("unknown kind", discovery(9), None),
    disc_case("probe shorter than 16 bytes", discovery(1)[:15], None),
    disc_case("announce without its body", discovery(2, request_id=bytes(8)), None),
    disc_case("port 0", discovery(2, bytes(8), port=0, hint=HOST_PIN[:8], label=b"Mac"), None),
    disc_case("empty label", announce(label=b""), None),
    disc_case("label of 65 bytes", announce(label=b"a" * 65), None),
    disc_case("label longer than the datagram", announce(label_len=20, label=b"short"), None),
    disc_case("label with invalid UTF-8", announce(label=b"Mac\xff"), None),
    disc_case("label with a control character", announce(label=b"Mac\x00"), None),
]

# --- Optional control packets (0x12-0x17) ----------------------------------------------------


def packet(kind, body):
    return struct.pack("<IB", len(body) + 1, kind) + body


def ping_body(seq, micros, tail=b""):
    return struct.pack("<IQ", seq, micros) + tail


def report_body(pts, received, decoded, nbytes, backlog, interval, tail=b""):
    return struct.pack("<QIIIHH", pts, received, decoded, nbytes, backlog, interval) + tail


def label_field(text: bytes):
    return bytes([len(text)]) + text


def offer_body(label=b"Galaxy Tab S9", version=1, tail=b""):
    return struct.pack("<H", version) + label_field(label) + tail


ENDPOINTS = [b"192.168.1.123:27184", b"[fd00::1:2]:27184"]


def provision_body(endpoints=ENDPOINTS, label=b"Rok's MacBook Pro", version=1, count=None,
                   tail=b""):
    body = struct.pack("<H", version) + HOST_PIN + PEER_ID + SECRET + label_field(label)
    body += bytes([len(endpoints) if count is None else count])
    return body + b"".join(label_field(e) for e in endpoints) + tail


def result_body(status, version=1, tail=b""):
    return struct.pack("<H", version) + PEER_ID + bytes([status]) + tail


def control_case(name, kind, body, expect, canonical=False):
    case = {"name": name, "type": kind, "body": body.hex(), "expect": expect}
    return case | ({"canonical": True} if canonical else {})


PROVISION = {
    "pin": b64(HOST_PIN),
    "peerId": b64(PEER_ID),
    "secret": b64(SECRET),
    "label": "Rok's MacBook Pro",
    "endpoints": [endpoint_fields(e.decode()) for e in ENDPOINTS],
}
REPORT = {"lastPtsMicros": 123456789, "framesReceived": 600, "framesDecoded": 598,
          "bytesReceived": 4_000_000_000, "decoderBacklog": 2, "intervalMillis": 1000}
CONTROLS = [
    control_case("ping", PING, ping_body(7, 1_234_567_890_123),
                 {"seq": 7, "timeMicros": 1_234_567_890_123}, canonical=True),
    control_case("pong echoes the ping", PONG, ping_body(7, 1_234_567_890_123),
                 {"seq": 7, "timeMicros": 1_234_567_890_123}, canonical=True),
    control_case("ping trailing bytes are ignored", PING, ping_body(1, 2, b"\xff"),
                 {"seq": 1, "timeMicros": 2}),
    control_case("ping of 11 bytes is ignored", PING, ping_body(1, 2)[:11], None),
    control_case("empty ping is ignored", PING, b"", None),
    control_case("ping with the largest values", PING, ping_body(2**32 - 1, 2**53 - 1),
                 {"seq": 2**32 - 1, "timeMicros": 2**53 - 1}, canonical=True),
    control_case("receive report", RECV_REPORT, report_body(123456789, 600, 598, 4_000_000_000, 2, 1000),
                 REPORT, canonical=True),
    control_case("receive report of 23 bytes is ignored", RECV_REPORT,
                 report_body(1, 2, 3, 4, 5, 6)[:23], None),
    control_case("wifi offer", WIFI_OFFER, offer_body(), {"label": "Galaxy Tab S9"}, canonical=True),
    control_case("wifi offer trailing bytes are ignored", WIFI_OFFER, offer_body(tail=b"\x00"),
                 {"label": "Galaxy Tab S9"}),
    control_case("wifi offer version 2 is ignored", WIFI_OFFER, offer_body(version=2), None),
    control_case("wifi offer with empty label is ignored", WIFI_OFFER, offer_body(label=b""), None),
    control_case("wifi offer with invalid UTF-8 is ignored", WIFI_OFFER, offer_body(label=b"Tab\xff"),
                 None),
    control_case("empty wifi offer is ignored", WIFI_OFFER, b"", None),
    control_case("wifi offer label past the body is ignored", WIFI_OFFER,
                 offer_body()[:-1], None),
    control_case("wifi provision", WIFI_PROVISION, provision_body(), PROVISION, canonical=True),
    control_case("wifi provision trailing bytes are ignored", WIFI_PROVISION,
                 provision_body(tail=b"\xff\xff"), PROVISION),
    control_case("wifi provision version 2 is ignored", WIFI_PROVISION, provision_body(version=2),
                 None),
    control_case("wifi provision with no endpoints is ignored", WIFI_PROVISION,
                 provision_body(endpoints=[]), None),
    control_case("wifi provision with nine endpoints is ignored", WIFI_PROVISION,
                 provision_body(endpoints=[b"10.0.0.1:27184"] * 9), None),
    control_case("wifi provision endpoint count past the body is ignored", WIFI_PROVISION,
                 provision_body(count=3), None),
    control_case("wifi provision endpoint count of 255 is ignored", WIFI_PROVISION,
                 provision_body(count=255), None),
    control_case("wifi provision with an empty endpoint is ignored", WIFI_PROVISION,
                 provision_body(endpoints=[b""]), None),
    control_case("empty wifi provision is ignored", WIFI_PROVISION, b"", None),
    control_case("wifi provision with a hostname endpoint is ignored", WIFI_PROVISION,
                 provision_body(endpoints=[b"otter.local:27184"]), None),
    control_case("wifi provision truncated inside the secret is ignored", WIFI_PROVISION,
                 provision_body()[:60], None),
    control_case("wifi provision result stored", WIFI_PROVISION_RESULT, result_body(0),
                 {"peerId": b64(PEER_ID), "status": 0}, canonical=True),
    control_case("wifi provision result declined", WIFI_PROVISION_RESULT, result_body(1),
                 {"peerId": b64(PEER_ID), "status": 1}, canonical=True),
    control_case("wifi provision result storage unavailable", WIFI_PROVISION_RESULT, result_body(2),
                 {"peerId": b64(PEER_ID), "status": 2}, canonical=True),
    control_case("wifi provision result with unknown status is ignored", WIFI_PROVISION_RESULT,
                 result_body(3), None),
    control_case("wifi provision result of 18 bytes is ignored", WIFI_PROVISION_RESULT,
                 result_body(0)[:18], None),
]

# --- Output ----------------------------------------------------------------------------------

vectors = {
    "version": 1,
    "constants": {
        "prefaceMagic": PREFACE_MAGIC.decode(),
        "networkVersion": NETWORK_VERSION,
        "features": {"heartbeat": FEATURE_HEARTBEAT, "recvReport": FEATURE_RECV_REPORT},
        "maxAuthMessage": MAX_AUTH_MESSAGE,
        "proofDomain": PROOF_DOMAIN.hex(),
        "invitationPrefix": INVITATION_PREFIX,
        "maxInvitationJson": MAX_INVITATION_JSON,
        "expirySkewSeconds": EXPIRY_SKEW_SECONDS,
        "preferredTcpPort": PREFERRED_TCP_PORT,
        "discoveryGroup": DISCOVERY_GROUP,
        "discoveryPort": DISCOVERY_PORT,
        "discoveryMagic": DISCOVERY_MAGIC.decode(),
        "maxDiscoveryDatagram": MAX_DISCOVERY_DATAGRAM,
        "controlTypes": {"ping": PING, "pong": PONG, "recvReport": RECV_REPORT,
                         "wifiOffer": WIFI_OFFER, "wifiProvision": WIFI_PROVISION,
                         "wifiProvisionResult": WIFI_PROVISION_RESULT},
        "capsWifiPairing": 0x20,
        "errorCodes": ERROR_CODES,
    },
    # 8 bytes each side sends right after the TLS handshake. "features" in expect is already
    # masked to the bits this version knows. "canonical" entries are exact sender output.
    "preface": PREFACES,
    # Each reader consumes "stream" and must yield "expect" in order, then fail on the next
    # read: "eof" (stream ended or truncated) or "reject" (length outside 1..16384).
    "frames": FRAMES,
    # Authentication message bodies (without the u32 length). expect null = reader rejects with
    # protocol_error. "canonical" entries are exact sender output for the expect object.
    "messages": MESSAGES,
    # HMAC-SHA-256(secret, transcript). All binary fields are canonical base64url.
    "pinProofs": PIN_PROOFS,
    "proofs": PROOFS,
    # Replace one field of proofs[0] with "value"; verification against proofs[0].mac must fail.
    "proofMismatches": PROOF_MISMATCHES,
    # SHA-256 over the leaf certificate's DER SubjectPublicKeyInfo.
    "spkiPin": PINS,
    # otter-pair strings. "now" is the tablet clock (Unix seconds) used for the expiry check.
    "invitations": INVITATIONS,
    # UDP datagrams on 224.0.0.184:27185 (and unicast replies). expect null = ignore datagram.
    "discovery": DISCOVERY,
    # Optional media-session control packet bodies. expect null = receiver ignores the packet.
    "controls": CONTROLS,
}

out = Path(__file__).with_name("wifi_v1.json")
out.write_text(json.dumps(vectors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {out}")
