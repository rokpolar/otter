"""Wi-Fi network contract v1 codecs (docs/WIFI-PROTOCOL.md, protocol/vectors/wifi_v1.json).

Pure functions only: nothing here opens sockets or touches credential storage. The Swift
(`WifiContract.swift`) and Kotlin (`WifiContract.kt`) codecs implement the same rules.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import struct
from dataclasses import dataclass

NETWORK_VERSION = 1
PREFACE_MAGIC = b"OTWF"
PREFACE_SIZE = 8
FEATURE_HEARTBEAT = 0x0001
FEATURE_RECV_REPORT = 0x0002
KNOWN_FEATURES = FEATURE_HEARTBEAT | FEATURE_RECV_REPORT

MAX_AUTH_MESSAGE = 16 * 1024
MAX_SAFE_INTEGER = 2**53 - 1
MAX_LABEL_BYTES = 64
MAX_ENDPOINTS = 8
MAX_ENDPOINT_CHARS = 47
MAX_RETRY_AFTER_MS = 600_000

PROOF_DOMAIN = b"otter-wifi-proof-v1\x00"
INVITATION_PREFIX = "otter-pair:"
MAX_INVITATION_JSON = 1024
EXPIRY_SKEW_SECONDS = 300

PREFERRED_TCP_PORT = 27184
DISCOVERY_GROUP = "224.0.0.184"
DISCOVERY_PORT = 27185
DISCOVERY_MAGIC = b"OTDC"
MAX_DISCOVERY_DATAGRAM = 512
DISCOVERY_PROBE, DISCOVERY_ANNOUNCE, DISCOVERY_REPLY = 1, 2, 3
DISCOVERY_KINDS = {
    DISCOVERY_PROBE: "probe",
    DISCOVERY_ANNOUNCE: "announce",
    DISCOVERY_REPLY: "reply",
}

PING, PONG, RECV_REPORT, WIFI_OFFER, WIFI_PROVISION, WIFI_PROVISION_RESULT = range(0x12, 0x18)

ERROR_CODES = frozenset(
    {
        "busy",
        "incompatible_version",
        "revoked",
        "invalid_token",
        "expired_invitation",
        "invalid_proof",
        "protocol_error",
        "rate_limited",
        "rejected",
    }
)


class ContractError(ValueError):
    """Input that violates the contract. `code` is the wire error code to report, if any."""

    def __init__(self, message: str, code: str = "protocol_error"):
        super().__init__(message)
        self.code = code


# --- Preface -------------------------------------------------------------------------------


def preface(features: int) -> bytes:
    return PREFACE_MAGIC + struct.pack("<HH", NETWORK_VERSION, features & KNOWN_FEATURES)


@dataclass(frozen=True)
class Preface:
    version: int
    features: int


def parse_preface(data: bytes) -> Preface:
    """Raises ContractError("not_otter") for a foreign peer, code incompatible_version otherwise."""
    if len(data) != PREFACE_SIZE or data[:4] != PREFACE_MAGIC:
        raise ContractError("not an Otter peer", code="not_otter")
    version, features = struct.unpack_from("<HH", data, 4)
    if version != NETWORK_VERSION:
        raise ContractError(f"network version {version}", code="incompatible_version")
    return Preface(version, features & KNOWN_FEATURES)


# --- Canonical base64url -------------------------------------------------------------------

_B64URL = re.compile(r"[A-Za-z0-9_-]*")


def b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64decode(text: str, size: int | None = None) -> bytes:
    """Unpadded RFC 4648 section 5; rejects padding, other alphabets and non-zero spare bits."""
    if not isinstance(text, str) or not _B64URL.fullmatch(text) or len(text) % 4 == 1:
        raise ContractError("invalid base64url")
    try:
        data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as error:
        raise ContractError("invalid base64url") from error
    if b64encode(data) != text:
        raise ContractError("non-canonical base64url")
    if size is not None and len(data) != size:
        raise ContractError(f"expected {size} bytes")
    return data


# --- Strict JSON subset ----------------------------------------------------------------------


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ContractError("duplicate key")
        obj[key] = value
    return obj


def _int(text: str) -> int:
    if text.startswith("-"):
        raise ContractError("negative integer")
    if len(text) > len(str(MAX_SAFE_INTEGER)):
        raise ContractError("integer out of range")
    value = int(text)
    if value > MAX_SAFE_INTEGER:
        raise ContractError("integer out of range")
    return value


def _no_float(_text: str):
    raise ContractError("non-integer number")


def _check_string(value: str) -> str:
    try:
        value.encode("utf-8")  # lone surrogates from \\ud800 escapes fail here
    except UnicodeEncodeError as error:
        raise ContractError("lone surrogate") from error
    return value


def parse_json_object(data: bytes) -> dict:
    """Parses the auth JSON subset: one object of string, integer, boolean, or string-array values."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContractError("invalid UTF-8") from error
    if text.startswith("﻿"):
        raise ContractError("byte order mark")
    try:
        obj = json.loads(
            text,
            object_pairs_hook=_pairs,
            parse_int=_int,
            parse_float=_no_float,
            parse_constant=_no_float,
        )
    except json.JSONDecodeError as error:
        raise ContractError("invalid JSON") from error
    except RecursionError as error:
        raise ContractError("nesting too deep") from error
    if not isinstance(obj, dict):
        raise ContractError("not an object")
    for key, value in obj.items():
        _check_string(key)
        if isinstance(value, str):
            _check_string(value)
        elif isinstance(value, list):
            if not all(isinstance(item, str) for item in value):
                raise ContractError("arrays hold strings only")
            for item in value:
                _check_string(item)
        elif not isinstance(value, (bool, int)):
            raise ContractError("unsupported value type")
    return obj


def canonical_json(obj: dict) -> bytes:
    """Sender form: sorted keys, no whitespace, raw UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


# --- Field rules ----------------------------------------------------------------------------

_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")


def check_label(value) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value.encode("utf-8")) <= MAX_LABEL_BYTES
        or _CONTROL.search(value)
    ):
        raise ContractError("invalid label")
    return value


_IPV4_OCTET = r"(?:0|[1-9][0-9]{0,2})"
_IPV4 = re.compile(rf"{_IPV4_OCTET}(?:\.{_IPV4_OCTET}){{3}}")
_PORT = re.compile(r"[1-9][0-9]{0,4}")
_HEX_GROUP = re.compile(r"[0-9A-Fa-f]{1,4}")


def _is_ipv4(text: str) -> bool:
    return bool(_IPV4.fullmatch(text)) and all(int(part) <= 255 for part in text.split("."))


def _is_ipv6(text: str) -> bool:
    """1-8 hex groups with at most one '::'; no zone, no embedded dotted IPv4."""

    def groups(side: str) -> list[str] | None:
        if side == "":
            return []
        parts = side.split(":")
        return parts if all(_HEX_GROUP.fullmatch(p) for p in parts) else None

    if text.count("::") > 1:
        return False
    if "::" in text:
        left, right = text.split("::", 1)
        a, b = groups(left), groups(right)
        return a is not None and b is not None and len(a) + len(b) <= 7
    parts = groups(text)
    return parts is not None and len(parts) == 8


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int

    def __str__(self) -> str:
        return f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"


def parse_endpoint(text) -> Endpoint:
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_ENDPOINT_CHARS:
        raise ContractError("invalid endpoint")
    if text.startswith("["):
        host, sep, port = text[1:].partition("]:")
        ok = sep and _is_ipv6(host)
    else:
        host, sep, port = text.rpartition(":")
        ok = sep and _is_ipv4(host)
    if not ok or not _PORT.fullmatch(port) or int(port) > 65535:
        raise ContractError("invalid endpoint")
    return Endpoint(host, int(port))


# --- Authentication messages ----------------------------------------------------------------

# Field kinds: ("b64", n) exact decoded size, "label", "code", ("uint", max).
SCHEMAS: dict[str, dict[str, object]] = {
    "pin_pair_start": {"peer_id": ("b64", 16)},
    "pin_pair_request": {
        "peer_id": ("b64", 16),
        "secret": ("b64", 32),
        "mac": ("b64", 32),
        "label": "label",
    },
    "pair_request": {
        "invitation_id": ("b64", 16),
        "token": ("b64", 32),
        "peer_id": ("b64", 16),
        "secret": ("b64", 32),
        "label": "label",
    },
    "pair_pending": {},
    "pair_accepted": {},
    "connect_request": {"peer_id": ("b64", 16)},
    "challenge": {"session_id": ("b64", 16), "nonce": ("b64", 32)},
    "proof": {"mac": ("b64", 32)},
    "session_ready": {},
    "error": {"code": "code"},
}
OPTIONAL: dict[str, dict[str, object]] = {"error": {"retry_after_ms": ("uint", MAX_RETRY_AFTER_MS)}}


def _check_field(kind, value):
    if kind == "label":
        check_label(value)
    elif kind == "code":
        if not isinstance(value, str) or value not in ERROR_CODES:
            raise ContractError("unknown error code")
    elif kind[0] == "b64":
        b64decode(value, kind[1])
    elif kind[0] == "uint":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= kind[1]:
            raise ContractError("integer out of range")


def validate_message(obj: dict) -> dict:
    """Checks version, type and exact field set. Binary fields stay base64url strings."""
    version = obj.get("v")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ContractError("missing version")
    if version != NETWORK_VERSION:
        raise ContractError(f"message version {version}", code="incompatible_version")
    kind = obj.get("type")
    if not isinstance(kind, str) or kind not in SCHEMAS:
        raise ContractError("unknown message type")
    required, optional = SCHEMAS[kind], OPTIONAL.get(kind, {})
    keys = set(obj) - {"v", "type"}
    if not set(required) <= keys or not keys <= set(required) | set(optional):
        raise ContractError("unexpected field set")
    for name in keys:
        _check_field(required.get(name) or optional[name], obj[name])
    return obj


def parse_message(body: bytes) -> dict:
    if not 1 <= len(body) <= MAX_AUTH_MESSAGE:
        raise ContractError("message size")
    return validate_message(parse_json_object(body))


def encode_message(obj: dict) -> bytes:
    """Validates and frames one message: u32 little-endian length + canonical JSON."""
    body = canonical_json(validate_message(obj))
    if len(body) > MAX_AUTH_MESSAGE:
        raise ContractError("message size")
    return struct.pack("<I", len(body)) + body


def message(kind: str, **fields) -> dict:
    return {"v": NETWORK_VERSION, "type": kind} | fields


def check_frame_length(length: int) -> int:
    if not 1 <= length <= MAX_AUTH_MESSAGE:
        raise ContractError("auth frame length")
    return length


# --- Reconnection proof ---------------------------------------------------------------------


def proof_transcript(pin: bytes, peer_id: bytes, session_id: bytes, nonce: bytes) -> bytes:
    sizes = ((pin, 32), (peer_id, 16), (session_id, 16), (nonce, 32))
    if any(len(value) != size for value, size in sizes):
        raise ContractError("proof input size")
    return PROOF_DOMAIN + struct.pack("<H", NETWORK_VERSION) + pin + peer_id + session_id + nonce


def pin_mac(code: str, pin: bytes, peer_id: bytes, session_id: bytes, nonce: bytes) -> bytes:
    if not re.fullmatch("[0-9]{6}", code):
        raise ContractError("invalid PIN format")
    fields = proof_transcript(pin, peer_id, session_id, nonce)[len(PROOF_DOMAIN) :]
    return hashlib.pbkdf2_hmac(
        "sha256", code.encode("ascii"), b"otter-wifi-pin-v1\0" + fields, 100_000, dklen=32
    )


def proof_mac(secret: bytes, pin: bytes, peer_id: bytes, session_id: bytes, nonce: bytes) -> bytes:
    if len(secret) != 32:
        raise ContractError("secret size")
    return hmac.new(
        secret, proof_transcript(pin, peer_id, session_id, nonce), hashlib.sha256
    ).digest()


def verify_proof(secret, pin, peer_id, session_id, nonce, mac: bytes) -> bool:
    return hmac.compare_digest(proof_mac(secret, pin, peer_id, session_id, nonce), mac)


# --- SPKI pin -------------------------------------------------------------------------------


def _der_elements(data: bytes, start: int = 0, end: int | None = None):
    """Yields (tag, start, header_size, content_size) for DER elements in data[start:end]."""
    end = len(data) if end is None else end
    i = start
    while i < end:
        if i + 2 > end:
            raise ContractError("truncated DER")
        tag, first = data[i], data[i + 1]
        if first < 0x80:
            length, header = first, 2
        else:
            count = first & 0x7F
            if not 1 <= count <= 3 or i + 2 + count > end:
                raise ContractError("bad DER length")
            length, header = int.from_bytes(data[i + 2 : i + 2 + count], "big"), 2 + count
        if i + header + length > end:
            raise ContractError("truncated DER")
        yield tag, i, header, length
        i += header + length


def certificate_spki(der: bytes) -> bytes:
    """DER SubjectPublicKeyInfo of an X.509 certificate."""
    elements = list(_der_elements(der))
    if len(elements) != 1 or elements[0][0] != 0x30:
        raise ContractError("not a certificate")
    _, start, header, _ = elements[0]
    tag, tbs_start, tbs_header, tbs_length = next(_der_elements(der, start + header, len(der)))
    if tag != 0x30:
        raise ContractError("not a certificate")
    fields = list(_der_elements(der, tbs_start + tbs_header, tbs_start + tbs_header + tbs_length))
    index = 6 if fields and fields[0][0] == 0xA0 else 5
    if len(fields) <= index or fields[index][0] != 0x30:
        raise ContractError("no SubjectPublicKeyInfo")
    _, s, h, n = fields[index]
    return der[s : s + h + n]


def spki_pin(der_certificate: bytes) -> bytes:
    return hashlib.sha256(certificate_spki(der_certificate)).digest()


# --- Invitations ----------------------------------------------------------------------------

INVITATION_SCHEMA = {
    "id": ("b64", 16),
    "token": ("b64", 32),
    "pin": ("b64", 32),
    "label": "label",
    "exp": ("uint", MAX_SAFE_INTEGER),
}


@dataclass(frozen=True)
class Invitation:
    id: bytes
    token: bytes
    pin: bytes
    endpoints: tuple[Endpoint, ...]
    expires: int
    label: str


def encode_invitation(invitation: Invitation) -> str:
    obj = {
        "v": NETWORK_VERSION,
        "type": "invitation",
        "id": b64encode(invitation.id),
        "token": b64encode(invitation.token),
        "pin": b64encode(invitation.pin),
        "endpoints": [str(e) for e in invitation.endpoints],
        "exp": invitation.expires,
        "label": invitation.label,
    }
    payload = canonical_json(obj)
    parse_invitation(INVITATION_PREFIX + b64encode(payload), invitation.expires)  # self-check
    return INVITATION_PREFIX + b64encode(payload)


def parse_invitation(text: str, now: int) -> Invitation:
    """Tablet-side parsing. The host stays authoritative for expiry and single use."""
    text = text.strip(" \t\r\n")
    if not text.startswith(INVITATION_PREFIX):
        raise ContractError("not an otter-pair string")
    encoded = text[len(INVITATION_PREFIX) :]
    if not encoded or len(encoded) > (MAX_INVITATION_JSON * 4 + 2) // 3:
        raise ContractError("invitation size")
    obj = parse_json_object(b64decode(encoded))
    if obj.get("v") != NETWORK_VERSION or isinstance(obj.get("v"), bool):
        raise ContractError("invitation version")
    if obj.get("type") != "invitation":
        raise ContractError("not an invitation")
    if set(obj) != set(INVITATION_SCHEMA) | {"v", "type", "endpoints"}:
        raise ContractError("unexpected field set")
    for name, kind in INVITATION_SCHEMA.items():
        _check_field(kind, obj[name])
    endpoints = obj["endpoints"]
    if not isinstance(endpoints, list) or not 1 <= len(endpoints) <= MAX_ENDPOINTS:
        raise ContractError("endpoint count")
    invitation = Invitation(
        b64decode(obj["id"]),
        b64decode(obj["token"]),
        b64decode(obj["pin"]),
        tuple(parse_endpoint(e) for e in endpoints),
        obj["exp"],
        obj["label"],
    )
    if now > invitation.expires + EXPIRY_SKEW_SECONDS:
        raise ContractError("invitation expired", code="expired_invitation")
    return invitation


# --- UDP discovery --------------------------------------------------------------------------


@dataclass(frozen=True)
class Discovery:
    kind: str
    request_id: bytes
    pairing_open: bool = False
    tcp_port: int | None = None
    host_hint: bytes | None = None
    label: str | None = None


def encode_discovery(d: Discovery) -> bytes:
    kind = {name: code for code, name in DISCOVERY_KINDS.items()}[d.kind]
    flags = 1 if d.pairing_open and kind != DISCOVERY_PROBE else 0
    data = DISCOVERY_MAGIC + struct.pack("<BBBB", NETWORK_VERSION, kind, flags, 0) + d.request_id
    if kind != DISCOVERY_PROBE:
        label = check_label(d.label).encode()
        data += struct.pack("<H", d.tcp_port) + d.host_hint + bytes([len(label)]) + label
    return data


def parse_discovery(data: bytes) -> Discovery | None:
    """Returns None for anything a receiver must silently ignore."""
    if not 16 <= len(data) <= MAX_DISCOVERY_DATAGRAM or data[:4] != DISCOVERY_MAGIC:
        return None
    version, kind, flags, _reserved = data[4:8]
    if version != NETWORK_VERSION or kind not in DISCOVERY_KINDS:
        return None
    request_id = bytes(data[8:16])
    if kind == DISCOVERY_PROBE:
        return Discovery("probe", request_id)
    if len(data) < 27:
        return None
    (port,) = struct.unpack_from("<H", data, 16)
    hint, size = bytes(data[18:26]), data[26]
    if port == 0 or 27 + size > len(data):
        return None
    try:
        label = check_label(bytes(data[27 : 27 + size]).decode("utf-8"))
    except (UnicodeDecodeError, ContractError):
        return None
    return Discovery(DISCOVERY_KINDS[kind], request_id, bool(flags & 1), port, hint, label)


# --- Optional control packets ---------------------------------------------------------------


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, size: int) -> bytes:
        if self.pos + size > len(self.data):
            raise ContractError("truncated")
        chunk = bytes(self.data[self.pos : self.pos + size])
        self.pos += size
        return chunk

    def u8(self) -> int:
        return self.take(1)[0]

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def label(self) -> str:
        try:
            return check_label(self.take(self.u8()).decode("utf-8"))
        except UnicodeDecodeError as error:
            raise ContractError("invalid label") from error


def _versioned(reader: _Reader):
    if reader.unpack("<H")[0] != 1:
        raise ContractError("control version")


def parse_control(kind: int, body: bytes) -> dict | None:
    """Parses one optional control body; None means the receiver ignores the packet."""
    reader = _Reader(body)
    try:
        if kind in (PING, PONG):
            seq, micros = reader.unpack("<IQ")
            return {"seq": seq, "timeMicros": micros}
        if kind == RECV_REPORT:
            keys = (
                "lastPtsMicros",
                "framesReceived",
                "framesDecoded",
                "bytesReceived",
                "decoderBacklog",
                "intervalMillis",
            )
            return dict(zip(keys, reader.unpack("<QIIIHH")))
        if kind == WIFI_OFFER:
            _versioned(reader)
            return {"label": reader.label()}
        if kind == WIFI_PROVISION:
            _versioned(reader)
            pin, peer, secret = reader.take(32), reader.take(16), reader.take(32)
            label = reader.label()
            count = reader.u8()
            if not 1 <= count <= MAX_ENDPOINTS:
                return None
            endpoints = []
            for _ in range(count):
                raw = reader.take(reader.u8())
                endpoints.append(parse_endpoint(raw.decode("ascii")))
            return {
                "pin": b64encode(pin),
                "peerId": b64encode(peer),
                "secret": b64encode(secret),
                "label": label,
                "endpoints": [{"host": e.host, "port": e.port} for e in endpoints],
            }
        if kind == WIFI_PROVISION_RESULT:
            _versioned(reader)
            peer, status = reader.take(16), reader.u8()
            return {"peerId": b64encode(peer), "status": status} if status <= 2 else None
    except (ContractError, UnicodeDecodeError):
        return None
    return None


def ping(seq: int, micros: int) -> bytes:
    return struct.pack("<IQ", seq, micros)


def recv_report(last_pts, received, decoded, nbytes, backlog, interval_ms) -> bytes:
    return struct.pack(
        "<QIIIHH",
        last_pts,
        received & 0xFFFFFFFF,
        decoded & 0xFFFFFFFF,
        nbytes & 0xFFFFFFFF,
        min(backlog, 0xFFFF),
        min(interval_ms, 0xFFFF),
    )


def _label_field(label: str) -> bytes:
    raw = check_label(label).encode()
    return bytes([len(raw)]) + raw


def wifi_offer(label: str) -> bytes:
    return struct.pack("<H", 1) + _label_field(label)


def wifi_provision(pin: bytes, peer_id: bytes, secret: bytes, label: str, endpoints) -> bytes:
    if (len(pin), len(peer_id), len(secret)) != (32, 16, 32):
        raise ContractError("provision field size")
    if not 1 <= len(endpoints) <= MAX_ENDPOINTS:
        raise ContractError("endpoint count")
    body = struct.pack("<H", 1) + pin + peer_id + secret + _label_field(label)
    body += bytes([len(endpoints)])
    for endpoint in endpoints:
        text = str(parse_endpoint(str(endpoint))).encode("ascii")
        body += bytes([len(text)]) + text
    return body


def wifi_provision_result(peer_id: bytes, status: int) -> bytes:
    if len(peer_id) != 16 or status not in (0, 1, 2):
        raise ContractError("provision result")
    return struct.pack("<H", 1) + peer_id + bytes([status])
