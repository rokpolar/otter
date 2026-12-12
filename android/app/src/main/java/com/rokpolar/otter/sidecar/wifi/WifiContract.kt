package com.rokpolar.otter.sidecar.wifi

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.Base64
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Wi-Fi network contract v1 codecs (docs/WIFI-PROTOCOL.md, protocol/vectors/wifi_v1.json).
 *
 * Pure JVM code: nothing here opens sockets or touches the Keystore. The Python
 * (`otter_sidecar/network/contract.py`) and Swift (`WifiContract.swift`) codecs follow the same
 * rules. Not wired into any session yet (W0b).
 */
object WifiContract {
    const val NETWORK_VERSION = 1
    val PREFACE_MAGIC = "OTWF".toByteArray(Charsets.US_ASCII)
    const val PREFACE_SIZE = 8
    const val FEATURE_HEARTBEAT = 0x0001
    const val FEATURE_RECV_REPORT = 0x0002
    const val KNOWN_FEATURES = FEATURE_HEARTBEAT or FEATURE_RECV_REPORT

    const val MAX_AUTH_MESSAGE = 16 * 1024
    const val MAX_SAFE_INTEGER = (1L shl 53) - 1
    const val MAX_LABEL_BYTES = 64
    const val MAX_ENDPOINTS = 8
    const val MAX_ENDPOINT_CHARS = 47
    const val MAX_RETRY_AFTER_MS = 600_000L

    val PROOF_DOMAIN = "otter-wifi-proof-v1\u0000".toByteArray(Charsets.US_ASCII)
    const val INVITATION_PREFIX = "otter-pair:"
    const val MAX_INVITATION_JSON = 1024
    const val EXPIRY_SKEW_SECONDS = 300L

    const val PREFERRED_TCP_PORT = 27184
    const val DISCOVERY_GROUP = "224.0.0.184"
    const val DISCOVERY_PORT = 27185
    val DISCOVERY_MAGIC = "OTDC".toByteArray(Charsets.US_ASCII)
    const val MAX_DISCOVERY_DATAGRAM = 512

    const val PING = 0x12
    const val PONG = 0x13
    const val RECV_REPORT = 0x14
    const val WIFI_OFFER = 0x15
    const val WIFI_PROVISION = 0x16
    const val WIFI_PROVISION_RESULT = 0x17

    val ERROR_CODES =
        setOf(
            "busy",
            "incompatible_version",
            "revoked",
            "invalid_token",
            "expired_invitation",
            "invalid_proof",
            "protocol_error",
            "rate_limited",
            "rejected",
        )

    /** Contract violation; [code] is the wire error code, or "not_otter" for a foreign preface. */
    class ContractException(message: String, val code: String = "protocol_error") :
        Exception(message)

    private fun fail(message: String, code: String = "protocol_error"): Nothing =
        throw ContractException(message, code)

    // ---- Preface ----

    data class Preface(val version: Int, val features: Int)

    fun preface(features: Int): ByteArray =
        ByteBuffer.allocate(PREFACE_SIZE)
            .order(ByteOrder.LITTLE_ENDIAN)
            .put(PREFACE_MAGIC)
            .putShort(NETWORK_VERSION.toShort())
            .putShort((features and KNOWN_FEATURES).toShort())
            .array()

    fun parsePreface(data: ByteArray): Preface {
        if (data.size != PREFACE_SIZE || !data.copyOfRange(0, 4).contentEquals(PREFACE_MAGIC)) {
            fail("not an Otter peer", "not_otter")
        }
        val buf = ByteBuffer.wrap(data, 4, 4).order(ByteOrder.LITTLE_ENDIAN)
        val version = buf.short.toInt() and 0xFFFF
        val features = buf.short.toInt() and 0xFFFF
        if (version != NETWORK_VERSION) fail("network version $version", "incompatible_version")
        return Preface(version, features and KNOWN_FEATURES)
    }

    // ---- Canonical base64url ----

    private val BASE64URL = Regex("[A-Za-z0-9_-]*")

    fun base64url(data: ByteArray): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(data)

    /** Unpadded RFC 4648 section 5; rejects padding, other alphabets and non-zero spare bits. */
    fun decodeBase64url(text: String, size: Int? = null): ByteArray {
        if (!BASE64URL.matches(text) || text.length % 4 == 1) fail("invalid base64url")
        val data =
            try {
                Base64.getUrlDecoder().decode(text)
            } catch (e: IllegalArgumentException) {
                fail("invalid base64url")
            }
        if (base64url(data) != text) fail("non-canonical base64url")
        if (size != null && data.size != size) fail("expected $size bytes")
        return data
    }

    // ---- Strict JSON subset ----

    /** A value allowed in the auth JSON subset. */
    sealed interface Json {
        data class Str(val value: String) : Json

        data class Num(val value: Long) : Json

        data class Bool(val value: Boolean) : Json

        data class Strings(val values: List<String>) : Json
    }

    /**
     * One object of string, non-negative integer, boolean or string-array values; valid UTF-8
     * without BOM; no duplicate keys; no floats, null, nesting, or trailing bytes.
     */
    fun parseObject(data: ByteArray): Map<String, Json> = StrictJsonParser(data).document()

    /** Sender form: sorted keys, no whitespace, raw UTF-8. */
    fun canonicalJson(obj: Map<String, Json>): ByteArray {
        fun quote(text: String): String {
            val out = StringBuilder("\"")
            for (ch in text) {
                when {
                    ch == '"' -> out.append("\\\"")
                    ch == '\\' -> out.append("\\\\")
                    ch == '\b' -> out.append("\\b")
                    ch == '\u000C' -> out.append("\\f")
                    ch == '\n' -> out.append("\\n")
                    ch == '\r' -> out.append("\\r")
                    ch == '\t' -> out.append("\\t")
                    ch < ' ' -> out.append("\\u").append(ch.code.toString(16).padStart(4, '0'))
                    else -> out.append(ch)
                }
            }
            return out.append('"').toString()
        }
        val members =
            obj.keys.sorted().joinToString(",") { key ->
                val value =
                    when (val v = obj.getValue(key)) {
                        is Json.Str -> quote(v.value)
                        is Json.Num -> v.value.toString()
                        is Json.Bool -> v.value.toString()
                        is Json.Strings -> v.values.joinToString(",", "[", "]") { quote(it) }
                    }
                quote(key) + ":" + value
            }
        return "{$members}".toByteArray(Charsets.UTF_8)
    }

    // ---- Field rules ----

    fun checkLabel(text: String): String {
        val size = text.toByteArray(Charsets.UTF_8).size
        val control = text.any { it.code < 0x20 || it.code in 0x7F..0x9F }
        if (size !in 1..MAX_LABEL_BYTES || control) fail("invalid label")
        return text
    }

    data class Endpoint(val host: String, val port: Int) {
        override fun toString(): String = if (':' in host) "[$host]:$port" else "$host:$port"
    }

    private val DECIMAL_OCTET = Regex("0|[1-9][0-9]{0,2}")
    private val PORT = Regex("[1-9][0-9]{0,4}")
    private val HEX_GROUP = Regex("[0-9A-Fa-f]{1,4}")

    private fun isIpv4(text: String): Boolean {
        val parts = text.split('.')
        return parts.size == 4 && parts.all { DECIMAL_OCTET.matches(it) && it.toInt() <= 255 }
    }

    /** 1-8 hex groups with at most one "::"; no zone, no embedded dotted IPv4. */
    private fun isIpv6(text: String): Boolean {
        fun groups(side: String): Int? {
            if (side.isEmpty()) return 0
            val parts = side.split(':')
            return if (parts.all { HEX_GROUP.matches(it) }) parts.size else null
        }
        val pieces = text.split("::")
        return when (pieces.size) {
            1 -> groups(text) == 8
            2 -> {
                val left = groups(pieces[0]) ?: return false
                val right = groups(pieces[1]) ?: return false
                left + right <= 7
            }
            else -> false
        }
    }

    fun parseEndpoint(text: String): Endpoint {
        if (text.length !in 1..MAX_ENDPOINT_CHARS || text.any { it.code > 0x7F }) {
            fail("invalid endpoint")
        }
        val host: String
        val port: String
        if (text.startsWith("[")) {
            val close = text.indexOf("]:")
            if (close < 0) fail("invalid endpoint")
            host = text.substring(1, close)
            port = text.substring(close + 2)
            if (!isIpv6(host)) fail("invalid endpoint")
        } else {
            val colon = text.lastIndexOf(':')
            if (colon < 0) fail("invalid endpoint")
            host = text.substring(0, colon)
            port = text.substring(colon + 1)
            if (!isIpv4(host)) fail("invalid endpoint")
        }
        if (!PORT.matches(port) || port.toInt() > 65535) fail("invalid endpoint")
        return Endpoint(host, port.toInt())
    }

    // ---- Authentication messages ----

    sealed interface Field {
        data class Bytes(val size: Int) : Field

        data object Label : Field

        data object Code : Field

        data class Integer(val max: Long) : Field
    }

    val SCHEMAS: Map<String, Map<String, Field>> =
        mapOf(
            "pin_pair_start" to mapOf("peer_id" to Field.Bytes(16)),
            "pin_pair_request" to mapOf(
                "peer_id" to Field.Bytes(16), "secret" to Field.Bytes(32),
                "mac" to Field.Bytes(32), "label" to Field.Label,
            ),
            "pair_request" to
                mapOf(
                    "invitation_id" to Field.Bytes(16),
                    "token" to Field.Bytes(32),
                    "peer_id" to Field.Bytes(16),
                    "secret" to Field.Bytes(32),
                    "label" to Field.Label,
                ),
            "pair_pending" to emptyMap(),
            "pair_accepted" to emptyMap(),
            "connect_request" to mapOf("peer_id" to Field.Bytes(16)),
            "challenge" to mapOf("session_id" to Field.Bytes(16), "nonce" to Field.Bytes(32)),
            "proof" to mapOf("mac" to Field.Bytes(32)),
            "session_ready" to emptyMap(),
            "error" to mapOf("code" to Field.Code),
        )
    private val OPTIONAL: Map<String, Map<String, Field>> =
        mapOf("error" to mapOf("retry_after_ms" to Field.Integer(MAX_RETRY_AFTER_MS)))

    private fun checkField(kind: Field, value: Json) {
        when (kind) {
            Field.Label -> checkLabel((value as? Json.Str)?.value ?: fail("invalid label"))
            Field.Code ->
                if ((value as? Json.Str)?.value !in ERROR_CODES) fail("unknown error code")
            is Field.Bytes ->
                decodeBase64url((value as? Json.Str)?.value ?: fail("invalid base64url"), kind.size)
            is Field.Integer -> {
                val number = (value as? Json.Num)?.value ?: fail("integer out of range")
                if (number > kind.max) fail("integer out of range")
            }
        }
    }

    /** Checks version, type and the exact field set. Binary fields stay base64url strings. */
    fun validateMessage(obj: Map<String, Json>): Map<String, Json> {
        val version = (obj["v"] as? Json.Num)?.value ?: fail("missing version")
        if (version != NETWORK_VERSION.toLong()) {
            fail("message version $version", "incompatible_version")
        }
        val type = (obj["type"] as? Json.Str)?.value ?: fail("unknown message type")
        val required = SCHEMAS[type] ?: fail("unknown message type")
        val optional = OPTIONAL[type] ?: emptyMap()
        val keys = obj.keys - setOf("v", "type")
        if (!keys.containsAll(required.keys) || !(required.keys + optional.keys).containsAll(keys)) {
            fail("unexpected field set")
        }
        for (key in keys) checkField(required[key] ?: optional.getValue(key), obj.getValue(key))
        return obj
    }

    fun parseMessage(body: ByteArray): Map<String, Json> {
        if (body.size !in 1..MAX_AUTH_MESSAGE) fail("message size")
        return validateMessage(parseObject(body))
    }

    /** Validates and frames one message: u32 little-endian length + canonical JSON. */
    fun encodeMessage(obj: Map<String, Json>): ByteArray {
        val body = canonicalJson(validateMessage(obj))
        if (body.size > MAX_AUTH_MESSAGE) fail("message size")
        return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(body.size).array() + body
    }

    fun message(type: String, vararg fields: Pair<String, Json>): Map<String, Json> =
        mapOf("v" to Json.Num(NETWORK_VERSION.toLong()), "type" to Json.Str(type)) + fields

    fun checkFrameLength(length: Long): Int {
        if (length !in 1..MAX_AUTH_MESSAGE.toLong()) fail("auth frame length")
        return length.toInt()
    }

    // ---- Reconnection proof ----

    fun proofTranscript(
        pin: ByteArray,
        peerId: ByteArray,
        sessionId: ByteArray,
        nonce: ByteArray,
    ): ByteArray {
        if (pin.size != 32 || peerId.size != 16 || sessionId.size != 16 || nonce.size != 32) {
            fail("proof input size")
        }
        val version = byteArrayOf(NETWORK_VERSION.toByte(), (NETWORK_VERSION shr 8).toByte())
        return PROOF_DOMAIN + version + pin + peerId + sessionId + nonce
    }

    fun pinMac(code: String, pin: ByteArray, peerId: ByteArray, sessionId: ByteArray, nonce: ByteArray): ByteArray {
        if (code.length != 6 || code.any { it !in '0'..'9' }) fail("invalid PIN format")
        val fields = proofTranscript(pin, peerId, sessionId, nonce)
        val salt = "otter-wifi-pin-v1\u0000".toByteArray() + fields.copyOfRange(PROOF_DOMAIN.size, fields.size)
        val spec = javax.crypto.spec.PBEKeySpec(code.toCharArray(), salt, 100_000, 256)
        return try {
            javax.crypto.SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    fun proofMac(
        secret: ByteArray,
        pin: ByteArray,
        peerId: ByteArray,
        sessionId: ByteArray,
        nonce: ByteArray,
    ): ByteArray {
        if (secret.size != 32) fail("secret size")
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret, "HmacSHA256"))
        return mac.doFinal(proofTranscript(pin, peerId, sessionId, nonce))
    }

    /** Constant-time comparison. */
    fun verifyProof(
        secret: ByteArray,
        pin: ByteArray,
        peerId: ByteArray,
        sessionId: ByteArray,
        nonce: ByteArray,
        mac: ByteArray,
    ): Boolean = MessageDigest.isEqual(proofMac(secret, pin, peerId, sessionId, nonce), mac)

    // ---- SPKI pin ----

    private class DerElement(val tag: Int, val start: Int, val contentStart: Int, val end: Int)

    private fun derElements(b: ByteArray, start: Int, end: Int): List<DerElement> {
        val out = ArrayList<DerElement>()
        var i = start
        while (i < end) {
            if (i + 2 > end) fail("truncated DER")
            var length = b[i + 1].toInt() and 0xFF
            var header = 2
            if (length >= 0x80) {
                val count = length and 0x7F
                if (count !in 1..3 || i + 2 + count > end) fail("bad DER length")
                length = 0
                for (k in 0 until count) length = length shl 8 or (b[i + 2 + k].toInt() and 0xFF)
                header += count
            }
            if (i + header + length > end) fail("truncated DER")
            out += DerElement(b[i].toInt() and 0xFF, i, i + header, i + header + length)
            i += header + length
        }
        return out
    }

    /** DER SubjectPublicKeyInfo of an X.509 certificate (exact bytes, any key algorithm). */
    fun certificateSpki(der: ByteArray): ByteArray {
        val cert = derElements(der, 0, der.size)
        if (cert.size != 1 || cert[0].tag != 0x30) fail("not a certificate")
        val tbs = derElements(der, cert[0].contentStart, cert[0].end).firstOrNull()
        if (tbs == null || tbs.tag != 0x30) fail("not a certificate")
        val fields = derElements(der, tbs.contentStart, tbs.end)
        val index = if (fields.firstOrNull()?.tag == 0xA0) 6 else 5
        if (fields.size <= index || fields[index].tag != 0x30) fail("no SubjectPublicKeyInfo")
        return der.copyOfRange(fields[index].start, fields[index].end)
    }

    fun spkiPin(certificateDer: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").digest(certificateSpki(certificateDer))

    // ---- Invitations ----

    class Invitation(
        val id: ByteArray,
        val token: ByteArray,
        val pin: ByteArray,
        val endpoints: List<Endpoint>,
        val expires: Long,
        val label: String,
    )

    fun encodeInvitation(invitation: Invitation): String {
        val obj =
            mapOf(
                "v" to Json.Num(NETWORK_VERSION.toLong()),
                "type" to Json.Str("invitation"),
                "id" to Json.Str(base64url(invitation.id)),
                "token" to Json.Str(base64url(invitation.token)),
                "pin" to Json.Str(base64url(invitation.pin)),
                "endpoints" to Json.Strings(invitation.endpoints.map { it.toString() }),
                "exp" to Json.Num(invitation.expires),
                "label" to Json.Str(invitation.label),
            )
        val text = INVITATION_PREFIX + base64url(canonicalJson(obj))
        parseInvitation(text, invitation.expires) // self-check
        return text
    }

    /** Parses a scanned or pasted otter-pair string. The host stays authoritative for expiry. */
    fun parseInvitation(raw: String, nowSeconds: Long): Invitation {
        val text = raw.trim(' ', '\t', '\r', '\n')
        if (!text.startsWith(INVITATION_PREFIX)) fail("not an otter-pair string")
        val encoded = text.substring(INVITATION_PREFIX.length)
        if (encoded.isEmpty() || encoded.length > (MAX_INVITATION_JSON * 4 + 2) / 3) {
            fail("invitation size")
        }
        val obj = parseObject(decodeBase64url(encoded))
        if (obj["v"] != Json.Num(NETWORK_VERSION.toLong())) fail("invitation version")
        if (obj["type"] != Json.Str("invitation")) fail("not an invitation")
        val expected = setOf("v", "type", "id", "token", "pin", "endpoints", "exp", "label")
        if (obj.keys != expected) fail("unexpected field set")
        fun bytes(key: String, size: Int) =
            decodeBase64url((obj[key] as? Json.Str)?.value ?: fail("invalid base64url"), size)
        val endpoints = (obj["endpoints"] as? Json.Strings)?.values ?: fail("endpoint count")
        if (endpoints.size !in 1..MAX_ENDPOINTS) fail("endpoint count")
        val expires = (obj["exp"] as? Json.Num)?.value ?: fail("integer out of range")
        val invitation =
            Invitation(
                bytes("id", 16),
                bytes("token", 32),
                bytes("pin", 32),
                endpoints.map(::parseEndpoint),
                expires,
                checkLabel((obj["label"] as? Json.Str)?.value ?: fail("invalid label")),
            )
        if (nowSeconds > expires + EXPIRY_SKEW_SECONDS) {
            fail("invitation expired", "expired_invitation")
        }
        return invitation
    }

    // ---- UDP discovery ----

    enum class DiscoveryKind(val code: Int) {
        PROBE(1),
        ANNOUNCE(2),
        REPLY(3),
    }

    data class Discovery(
        val kind: DiscoveryKind,
        val requestId: ByteArray,
        val pairingOpen: Boolean = false,
        val tcpPort: Int = 0,
        val hostHint: ByteArray = ByteArray(0),
        val label: String = "",
    ) {
        fun serialize(): ByteArray {
            val flags = if (kind != DiscoveryKind.PROBE && pairingOpen) 1 else 0
            val head =
                DISCOVERY_MAGIC +
                    byteArrayOf(NETWORK_VERSION.toByte(), kind.code.toByte(), flags.toByte(), 0) +
                    requestId
            if (kind == DiscoveryKind.PROBE) return head
            val name = checkLabel(label).toByteArray(Charsets.UTF_8)
            return head +
                byteArrayOf(tcpPort.toByte(), (tcpPort shr 8).toByte()) +
                hostHint +
                byteArrayOf(name.size.toByte()) +
                name
        }

        override fun equals(other: Any?): Boolean =
            other is Discovery &&
                kind == other.kind &&
                requestId.contentEquals(other.requestId) &&
                pairingOpen == other.pairingOpen &&
                tcpPort == other.tcpPort &&
                hostHint.contentEquals(other.hostHint) &&
                label == other.label

        override fun hashCode(): Int = requestId.contentHashCode()

        companion object {
            /** Returns null for anything a receiver must silently ignore. */
            fun parse(b: ByteArray): Discovery? {
                if (b.size !in 16..MAX_DISCOVERY_DATAGRAM) return null
                if (!b.copyOfRange(0, 4).contentEquals(DISCOVERY_MAGIC)) return null
                if (b[4].toInt() != NETWORK_VERSION) return null
                val kind = DiscoveryKind.entries.firstOrNull { it.code == b[5].toInt() } ?: return null
                val requestId = b.copyOfRange(8, 16)
                if (kind == DiscoveryKind.PROBE) return Discovery(kind, requestId)
                if (b.size < 27) return null
                val port = (b[16].toInt() and 0xFF) or ((b[17].toInt() and 0xFF) shl 8)
                val size = b[26].toInt() and 0xFF
                if (port == 0 || 27 + size > b.size) return null
                val label = strictUtf8(b.copyOfRange(27, 27 + size)) ?: return null
                if (runCatching { checkLabel(label) }.isFailure) return null
                return Discovery(
                    kind,
                    requestId,
                    b[6].toInt() and 1 != 0,
                    port,
                    b.copyOfRange(18, 26),
                    label,
                )
            }
        }
    }

    // ---- Optional control packets ----

    data class Ping(val seq: Long, val timeMicros: Long) {
        /** PING and PONG share this body; PONG echoes the PING's first 12 bytes. */
        fun serialize(): ByteArray =
            ByteBuffer.allocate(12)
                .order(ByteOrder.LITTLE_ENDIAN)
                .putInt(seq.toInt())
                .putLong(timeMicros)
                .array()

        companion object {
            fun parse(body: ByteArray): Ping? {
                if (body.size < 12) return null
                val buf = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
                return Ping(buf.int.toLong() and 0xFFFFFFFFL, buf.long)
            }
        }
    }

    data class RecvReport(
        val lastPtsMicros: Long,
        val framesReceived: Long,
        val framesDecoded: Long,
        val bytesReceived: Long,
        val decoderBacklog: Int,
        val intervalMillis: Int,
    ) {
        /** Counters are cumulative and wrap modulo 2^32; backlog and interval saturate. */
        fun serialize(): ByteArray =
            ByteBuffer.allocate(24)
                .order(ByteOrder.LITTLE_ENDIAN)
                .putLong(lastPtsMicros)
                .putInt(framesReceived.toInt())
                .putInt(framesDecoded.toInt())
                .putInt(bytesReceived.toInt())
                .putShort(decoderBacklog.coerceIn(0, 0xFFFF).toShort())
                .putShort(intervalMillis.coerceIn(0, 0xFFFF).toShort())
                .array()

        companion object {
            fun parse(body: ByteArray): RecvReport? {
                if (body.size < 24) return null
                val buf = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
                return RecvReport(
                    buf.long,
                    buf.int.toLong() and 0xFFFFFFFFL,
                    buf.int.toLong() and 0xFFFFFFFFL,
                    buf.int.toLong() and 0xFFFFFFFFL,
                    buf.short.toInt() and 0xFFFF,
                    buf.short.toInt() and 0xFFFF,
                )
            }
        }
    }

    class Provision(
        val pin: ByteArray,
        val peerId: ByteArray,
        val secret: ByteArray,
        val label: String,
        val endpoints: List<Endpoint>,
    )

    /** WIFI_PROVISION_RESULT status: 0 stored, 1 declined, 2 storage unavailable. */
    data class ProvisionResult(val peerId: ByteArray, val status: Int) {
        override fun equals(other: Any?): Boolean =
            other is ProvisionResult && peerId.contentEquals(other.peerId) && status == other.status

        override fun hashCode(): Int = peerId.contentHashCode() * 31 + status
    }

    private class Reader(private val b: ByteArray) {
        private var pos = 0

        fun take(count: Int): ByteArray {
            if (count < 0 || pos + count > b.size) fail("truncated")
            return b.copyOfRange(pos, pos + count).also { pos += count }
        }

        fun u8(): Int = take(1)[0].toInt() and 0xFF

        fun u16(): Int = take(2).let { (it[0].toInt() and 0xFF) or ((it[1].toInt() and 0xFF) shl 8) }

        fun label(): String = checkLabel(strictUtf8(take(u8())) ?: fail("invalid label"))
    }

    private fun labelField(label: String): ByteArray {
        val raw = checkLabel(label).toByteArray(Charsets.UTF_8)
        return byteArrayOf(raw.size.toByte()) + raw
    }

    private val VERSION_1 = byteArrayOf(1, 0)

    fun parseWifiOffer(body: ByteArray): String? =
        runCatching {
                val r = Reader(body)
                if (r.u16() != 1) fail("control version")
                r.label()
            }
            .getOrNull()

    fun serializeWifiOffer(label: String): ByteArray = VERSION_1 + labelField(label)

    fun parseWifiProvision(body: ByteArray): Provision? =
        runCatching {
                val r = Reader(body)
                if (r.u16() != 1) fail("control version")
                val pin = r.take(32)
                val peer = r.take(16)
                val secret = r.take(32)
                val label = r.label()
                val count = r.u8()
                if (count !in 1..MAX_ENDPOINTS) fail("endpoint count")
                val endpoints =
                    List(count) {
                        val raw = r.take(r.u8())
                        if (raw.any { it < 0 }) fail("invalid endpoint")
                        parseEndpoint(String(raw, Charsets.US_ASCII))
                    }
                Provision(pin, peer, secret, label, endpoints)
            }
            .getOrNull()

    fun serialize(provision: Provision): ByteArray {
        if (provision.pin.size != 32 || provision.peerId.size != 16 || provision.secret.size != 32) {
            fail("provision fields")
        }
        if (provision.endpoints.size !in 1..MAX_ENDPOINTS) fail("endpoint count")
        var out =
            VERSION_1 + provision.pin + provision.peerId + provision.secret + labelField(provision.label)
        out += byteArrayOf(provision.endpoints.size.toByte())
        for (endpoint in provision.endpoints) {
            val text = parseEndpoint(endpoint.toString()).toString().toByteArray(Charsets.US_ASCII)
            out += byteArrayOf(text.size.toByte()) + text
        }
        return out
    }

    fun parseWifiProvisionResult(body: ByteArray): ProvisionResult? =
        runCatching {
                val r = Reader(body)
                if (r.u16() != 1) fail("control version")
                val peer = r.take(16)
                val status = r.u8()
                if (status > 2) fail("unknown status")
                ProvisionResult(peer, status)
            }
            .getOrNull()

    fun serialize(result: ProvisionResult): ByteArray =
        VERSION_1 + result.peerId + byteArrayOf(result.status.toByte())

    // ---- UTF-8 ----

    /** Strict UTF-8 (no overlong forms, surrogates, or values above U+10FFFF), or null. */
    fun strictUtf8(b: ByteArray): String? {
        var k = 0
        while (k < b.size) {
            val b0 = b[k].toInt() and 0xFF
            val (count, lower, upper) =
                when (b0) {
                    in 0x00..0x7F -> {
                        k++
                        continue
                    }
                    in 0xC2..0xDF -> Triple(1, 0x80, 0xBF)
                    0xE0 -> Triple(2, 0xA0, 0xBF)
                    in 0xE1..0xEC, 0xEE, 0xEF -> Triple(2, 0x80, 0xBF)
                    0xED -> Triple(2, 0x80, 0x9F)
                    0xF0 -> Triple(3, 0x90, 0xBF)
                    in 0xF1..0xF3 -> Triple(3, 0x80, 0xBF)
                    0xF4 -> Triple(3, 0x80, 0x8F)
                    else -> return null
                }
            if (k + count >= b.size) return null
            if ((b[k + 1].toInt() and 0xFF) !in lower..upper) return null
            for (j in 2..count) if ((b[k + j].toInt() and 0xFF) !in 0x80..0xBF) return null
            k += count + 1
        }
        return String(b, Charsets.UTF_8)
    }

    private class StrictJsonParser(bytes: ByteArray) {
        private val s: String =
            strictUtf8(bytes) ?: throw ContractException("invalid UTF-8")
        private var i = 0

        fun document(): Map<String, Json> {
            if (s.startsWith('\uFEFF')) fail("byte order mark")
            space()
            if (next() != '{') fail("not an object")
            val obj = LinkedHashMap<String, Json>()
            space()
            if (peek() == '}') {
                i++
            } else {
                while (true) {
                    space()
                    if (peek() != '"') fail("expected key")
                    val key = string()
                    space()
                    if (next() != ':') fail("expected colon")
                    space()
                    if (obj.put(key, value()) != null) fail("duplicate key")
                    space()
                    when (next()) {
                        ',' -> continue
                        '}' -> break
                        else -> fail("expected comma")
                    }
                }
            }
            space()
            if (i != s.length) fail("trailing bytes")
            return obj
        }

        private fun peek(): Char? = if (i < s.length) s[i] else null

        private fun next(): Char? = peek().also { i++ }

        private fun space() {
            while (peek().let { it == ' ' || it == '\t' || it == '\n' || it == '\r' }) i++
        }

        private fun value(): Json =
            when (val c = peek()) {
                '"' -> Json.Str(string())
                '[' -> {
                    i++
                    val items = ArrayList<String>()
                    space()
                    if (peek() == ']') {
                        i++
                    } else {
                        while (true) {
                            space()
                            if (peek() != '"') fail("arrays hold strings only")
                            items += string()
                            space()
                            when (next()) {
                                ',' -> continue
                                ']' -> break
                                else -> fail("expected comma")
                            }
                        }
                    }
                    Json.Strings(items)
                }
                't' -> literal("true", Json.Bool(true))
                'f' -> literal("false", Json.Bool(false))
                else ->
                    if (c != null && c in '0'..'9') Json.Num(integer())
                    else fail("unsupported value type")
            }

        private fun literal(word: String, value: Json): Json {
            if (!s.startsWith(word, i)) fail("invalid literal")
            i += word.length
            return value
        }

        private fun integer(): Long {
            val start = i
            var value = 0L
            while (peek()?.let { it in '0'..'9' } == true) {
                value = value * 10 + (s[i] - '0')
                if (value > MAX_SAFE_INTEGER) fail("integer out of range")
                i++
            }
            if (s[start] == '0' && i - start > 1) fail("leading zero")
            if (peek() == '.' || peek() == 'e' || peek() == 'E') fail("non-integer number")
            return value
        }

        private fun hex4(): Int {
            if (i + 4 > s.length) fail("bad escape")
            val text = s.substring(i, i + 4)
            if (!text.all { it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' }) fail("bad escape")
            i += 4
            return text.toInt(16)
        }

        private fun string(): String {
            i++ // opening quote
            val out = StringBuilder()
            while (true) {
                val c = next() ?: fail("unterminated string")
                when {
                    c == '"' -> return out.toString()
                    c < ' ' -> fail("control character in string")
                    c == '\\' ->
                        when (next()) {
                            '"' -> out.append('"')
                            '\\' -> out.append('\\')
                            '/' -> out.append('/')
                            'b' -> out.append('\b')
                            'f' -> out.append('\u000C')
                            'n' -> out.append('\n')
                            'r' -> out.append('\r')
                            't' -> out.append('\t')
                            'u' -> {
                                val code = hex4()
                                if (code in 0xD800..0xDBFF) {
                                    if (next() != '\\' || next() != 'u') fail("lone surrogate")
                                    val low = hex4()
                                    if (low !in 0xDC00..0xDFFF) fail("lone surrogate")
                                    out.append(code.toChar()).append(low.toChar())
                                } else if (code in 0xDC00..0xDFFF) {
                                    fail("lone surrogate")
                                } else {
                                    out.append(code.toChar())
                                }
                            }
                            else -> fail("bad escape")
                        }
                    else -> out.append(c)
                }
            }
        }
    }
}
