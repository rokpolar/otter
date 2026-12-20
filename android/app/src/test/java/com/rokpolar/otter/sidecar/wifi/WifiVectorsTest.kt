package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.wifi.WifiContract.Json
import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.security.cert.CertificateException
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** Shared Wi-Fi contract vectors (protocol/vectors/wifi_v1.json), also run by Swift and Python. */
class WifiVectorsTest {
    private val vectors = JSONObject(java.io.File(System.getProperty("otter.wifiVectors")!!).readText())

    private fun cases(kind: String): List<JSONObject> =
        vectors.getJSONArray(kind).let { array -> List(array.length()) { array.getJSONObject(it) } }

    private fun hex(value: String): ByteArray =
        ByteArray(value.length / 2) { value.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    private fun b64(value: String) = WifiContract.decodeBase64url(value)

    /** Mirrors an org.json object into the contract's value type. */
    private fun message(obj: JSONObject): Map<String, Json> =
        // keys(), not keySet(): Android's own org.json (android.jar) has only keys().
        obj.keys().asSequence().toList().associateWith { key ->
            when (val value = obj.get(key)) {
                is String -> Json.Str(value)
                is Boolean -> Json.Bool(value)
                is Number -> Json.Num(value.toLong())
                is JSONArray -> Json.Strings(List(value.length()) { value.getString(it) })
                else -> error("unexpected $value")
            }
        }

    @Test
    fun constants() {
        val k = vectors.getJSONObject("constants")
        assertEquals(k.getString("prefaceMagic"), String(WifiContract.PREFACE_MAGIC))
        assertEquals(k.getInt("networkVersion"), WifiContract.NETWORK_VERSION)
        val features = k.getJSONObject("features")
        assertEquals(features.getInt("heartbeat"), WifiContract.FEATURE_HEARTBEAT)
        assertEquals(features.getInt("recvReport"), WifiContract.FEATURE_RECV_REPORT)
        assertEquals(k.getInt("maxAuthMessage"), WifiContract.MAX_AUTH_MESSAGE)
        assertArrayEquals(hex(k.getString("proofDomain")), WifiContract.PROOF_DOMAIN)
        assertEquals(k.getString("invitationPrefix"), WifiContract.INVITATION_PREFIX)
        assertEquals(k.getInt("maxInvitationJson"), WifiContract.MAX_INVITATION_JSON)
        assertEquals(k.getLong("expirySkewSeconds"), WifiContract.EXPIRY_SKEW_SECONDS)
        assertEquals(k.getInt("preferredTcpPort"), WifiContract.PREFERRED_TCP_PORT)
        assertEquals(k.getString("discoveryGroup"), WifiContract.DISCOVERY_GROUP)
        assertEquals(k.getInt("discoveryPort"), WifiContract.DISCOVERY_PORT)
        assertEquals(k.getString("discoveryMagic"), String(WifiContract.DISCOVERY_MAGIC))
        assertEquals(k.getInt("maxDiscoveryDatagram"), WifiContract.MAX_DISCOVERY_DATAGRAM)
        val codes = k.getJSONArray("errorCodes")
        assertEquals(List(codes.length()) { codes.getString(it) }.toSet(), WifiContract.ERROR_CODES)
        val types = k.getJSONObject("controlTypes")
        assertEquals(types.getInt("ping"), WifiContract.PING)
        assertEquals(types.getInt("pong"), WifiContract.PONG)
        assertEquals(types.getInt("recvReport"), WifiContract.RECV_REPORT)
        assertEquals(types.getInt("wifiOffer"), WifiContract.WIFI_OFFER)
        assertEquals(types.getInt("wifiProvision"), WifiContract.WIFI_PROVISION)
        assertEquals(types.getInt("wifiProvisionResult"), WifiContract.WIFI_PROVISION_RESULT)
        assertEquals(0x20, k.getInt("capsWifiPairing"))
    }

    @Test
    fun preface() {
        for (case in cases("preface")) {
            val name = case.getString("name")
            val bytes = hex(case.getString("bytes"))
            val want = case.getJSONObject("expect")
            if (want.getString("result") == "ok") {
                val features = want.getInt("features")
                assertEquals(
                    name,
                    WifiContract.Preface(want.getInt("version"), features),
                    WifiContract.parsePreface(bytes),
                )
                if (case.optBoolean("canonical")) {
                    assertArrayEquals(name, bytes, WifiContract.preface(features))
                }
            } else {
                val error =
                    assertThrows(name, WifiContract.ContractException::class.java) {
                        WifiContract.parsePreface(bytes)
                    }
                assertEquals(name, want.getString("result"), error.code)
            }
        }
    }

    @Test
    fun frames() {
        for (case in cases("frames")) {
            val name = case.getString("name")
            val input = DataInputStream(ByteArrayInputStream(hex(case.getString("stream"))))
            fun frame(): ByteArray? {
                val header = ByteArray(4)
                try {
                    input.readFully(header)
                } catch (e: EOFException) {
                    return null
                }
                val length =
                    (header[0].toLong() and 0xFF) or
                        ((header[1].toLong() and 0xFF) shl 8) or
                        ((header[2].toLong() and 0xFF) shl 16) or
                        ((header[3].toLong() and 0xFF) shl 24)
                val body = ByteArray(WifiContract.checkFrameLength(length))
                return try {
                    input.readFully(body)
                    body
                } catch (e: EOFException) {
                    null
                }
            }
            val expect = case.getJSONArray("expect")
            for (i in 0 until expect.length()) {
                assertEquals(name, expect.getJSONObject(i).getInt("bodyLength"), frame()?.size)
            }
            if (case.getString("end") == "reject") {
                assertThrows(name, WifiContract.ContractException::class.java) { frame() }
            } else {
                assertNull(name, frame())
            }
        }
    }

    @Test
    fun messages() {
        for (case in cases("messages")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            if (case.isNull("expect")) {
                assertThrows(name, WifiContract.ContractException::class.java) {
                    WifiContract.parseMessage(body)
                }
                continue
            }
            val want = message(case.getJSONObject("expect"))
            assertEquals(name, want, WifiContract.parseMessage(body))
            if (case.optBoolean("canonical")) {
                val length = byteArrayOf(body.size.toByte(), (body.size shr 8).toByte(), 0, 0)
                assertArrayEquals(name, length + body, WifiContract.encodeMessage(want))
            }
        }
    }

    @Test
    fun pinProofs() {
        for (item in cases("pinProofs")) {
            fun field(key: String) = b64(item.getString(key))
            assertArrayEquals(field("mac"), WifiContract.pinMac(item.getString("code"), field("pin"),
                field("peerId"), field("sessionId"), field("nonce")))
        }
    }

    @Test
    fun proofs() {
        fun verify(case: Map<String, String>, mac: ByteArray) =
            WifiContract.verifyProof(
                b64(case.getValue("secret")),
                b64(case.getValue("pin")),
                b64(case.getValue("peerId")),
                b64(case.getValue("sessionId")),
                b64(case.getValue("nonce")),
                mac,
            )
        val keys = listOf("secret", "pin", "peerId", "sessionId", "nonce", "mac")
        for (case in cases("proofs")) {
            val name = case.getString("name")
            val fields = keys.associateWith { case.getString(it) }
            val transcript =
                WifiContract.proofTranscript(
                    b64(fields.getValue("pin")),
                    b64(fields.getValue("peerId")),
                    b64(fields.getValue("sessionId")),
                    b64(fields.getValue("nonce")),
                )
            assertArrayEquals(name, hex(case.getString("transcript")), transcript)
            val mac =
                WifiContract.proofMac(
                    b64(fields.getValue("secret")),
                    b64(fields.getValue("pin")),
                    b64(fields.getValue("peerId")),
                    b64(fields.getValue("sessionId")),
                    b64(fields.getValue("nonce")),
                )
            assertEquals(name, case.getString("mac"), WifiContract.base64url(mac))
            assertTrue(name, verify(fields, mac))
        }
        val base = cases("proofs")[0].let { c -> keys.associateWith { c.getString(it) } }
        for (case in cases("proofMismatches")) {
            val changed = base + (case.getString("field") to case.getString("value"))
            assertFalse(case.getString("name"), verify(changed, b64(changed.getValue("mac"))))
        }
    }

    @Test
    fun spkiPin() {
        val v = vectors.getJSONObject("spkiPin")
        val der = hex(v.getString("certificate"))
        assertArrayEquals(hex(v.getString("spki")), WifiContract.certificateSpki(der))
        assertEquals(v.getString("pin"), WifiContract.base64url(WifiContract.spkiPin(der)))
        assertThrows(WifiContract.ContractException::class.java) {
            WifiContract.spkiPin(der.copyOf(der.size - 1))
        }
        // The platform parser agrees with the DER walk.
        val cert =
            CertificateFactory.getInstance("X.509").generateCertificate(ByteArrayInputStream(der))
                as X509Certificate
        assertArrayEquals(hex(v.getString("spki")), cert.publicKey.encoded)
        val manager = SpkiPinTrustManager(hex(v.getString("pinHex")))
        manager.checkServerTrusted(arrayOf(cert), "ECDHE_ECDSA")
        val other = hex(v.getString("pinHex")).also { it[0] = (it[0].toInt() xor 1).toByte() }
        assertThrows(CertificateException::class.java) {
            SpkiPinTrustManager(other).checkServerTrusted(arrayOf(cert), "ECDHE_ECDSA")
        }
        assertThrows(CertificateException::class.java) {
            manager.checkServerTrusted(arrayOf(), "ECDHE_ECDSA")
        }
        assertThrows(CertificateException::class.java) {
            manager.checkClientTrusted(arrayOf(cert), "ECDHE_ECDSA")
        }
    }

    @Test
    fun invitations() {
        for (case in cases("invitations")) {
            val name = case.getString("name")
            val text = case.getString("text")
            val now = case.getLong("now")
            val want = case.getJSONObject("expect")
            if (want.has("error")) {
                val error =
                    assertThrows(name, WifiContract.ContractException::class.java) {
                        WifiContract.parseInvitation(text, now)
                    }
                if (want.getString("error") != "invalid") {
                    assertEquals(name, want.getString("error"), error.code)
                }
                continue
            }
            val got = WifiContract.parseInvitation(text, now)
            assertEquals(name, want.getString("id"), WifiContract.base64url(got.id))
            assertEquals(name, want.getString("token"), WifiContract.base64url(got.token))
            assertEquals(name, want.getString("pin"), WifiContract.base64url(got.pin))
            val endpoints = want.getJSONArray("endpoints")
            val expected =
                List(endpoints.length()) {
                    val e = endpoints.getJSONObject(it)
                    WifiContract.Endpoint(e.getString("host"), e.getInt("port"))
                }
            assertEquals(name, expected, got.endpoints)
            assertEquals(name, want.getLong("exp"), got.expires)
            assertEquals(name, want.getString("label"), got.label)
            if (case.optBoolean("canonical")) {
                assertEquals(name, text, WifiContract.encodeInvitation(got))
            }
        }
    }

    @Test
    fun discovery() {
        for (case in cases("discovery")) {
            val name = case.getString("name")
            val bytes = hex(case.getString("bytes"))
            val got = WifiContract.Discovery.parse(bytes)
            if (case.isNull("expect")) {
                assertNull(name, got)
                continue
            }
            val want = case.getJSONObject("expect")
            requireNotNull(got) { name }
            assertEquals(name, want.getString("kind").uppercase(), got.kind.name)
            assertArrayEquals(name, hex(want.getString("requestId")), got.requestId)
            assertEquals(name, want.getBoolean("pairingOpen"), got.pairingOpen)
            if (got.kind != WifiContract.DiscoveryKind.PROBE) {
                assertEquals(name, want.getInt("tcpPort"), got.tcpPort)
                assertArrayEquals(name, hex(want.getString("hostHint")), got.hostHint)
                assertEquals(name, want.getString("label"), got.label)
            }
            if (case.optBoolean("canonical")) assertArrayEquals(name, bytes, got.serialize())
        }
    }

    @Test
    fun controls() {
        for (case in cases("controls")) {
            val name = case.getString("name")
            val body = hex(case.getString("body"))
            val want = if (case.isNull("expect")) null else case.getJSONObject("expect")
            val canonical = case.optBoolean("canonical")
            when (case.getInt("type")) {
                WifiContract.PING,
                WifiContract.PONG -> {
                    val got = WifiContract.Ping.parse(body)
                    assertEquals(
                        name,
                        want?.let { WifiContract.Ping(it.getLong("seq"), it.getLong("timeMicros")) },
                        got,
                    )
                    if (canonical) assertArrayEquals(name, body, got!!.serialize())
                }
                WifiContract.RECV_REPORT -> {
                    val got = WifiContract.RecvReport.parse(body)
                    val expected =
                        want?.let {
                            WifiContract.RecvReport(
                                it.getLong("lastPtsMicros"),
                                it.getLong("framesReceived"),
                                it.getLong("framesDecoded"),
                                it.getLong("bytesReceived"),
                                it.getInt("decoderBacklog"),
                                it.getInt("intervalMillis"),
                            )
                        }
                    assertEquals(name, expected, got)
                    if (canonical) assertArrayEquals(name, body, got!!.serialize())
                }
                WifiContract.WIFI_OFFER -> {
                    val got = WifiContract.parseWifiOffer(body)
                    assertEquals(name, want?.getString("label"), got)
                    if (canonical) assertArrayEquals(name, body, WifiContract.serializeWifiOffer(got!!))
                }
                WifiContract.WIFI_PROVISION -> {
                    val got = WifiContract.parseWifiProvision(body)
                    if (want == null) {
                        assertNull(name, got)
                        continue
                    }
                    requireNotNull(got) { name }
                    assertEquals(name, want.getString("pin"), WifiContract.base64url(got.pin))
                    assertEquals(name, want.getString("peerId"), WifiContract.base64url(got.peerId))
                    assertEquals(name, want.getString("secret"), WifiContract.base64url(got.secret))
                    assertEquals(name, want.getString("label"), got.label)
                    val endpoints = want.getJSONArray("endpoints")
                    val expected =
                        List(endpoints.length()) {
                            val e = endpoints.getJSONObject(it)
                            WifiContract.Endpoint(e.getString("host"), e.getInt("port"))
                        }
                    assertEquals(name, expected, got.endpoints)
                    if (canonical) assertArrayEquals(name, body, WifiContract.serialize(got))
                }
                WifiContract.WIFI_PROVISION_RESULT -> {
                    val got = WifiContract.parseWifiProvisionResult(body)
                    val expected =
                        want?.let {
                            WifiContract.ProvisionResult(b64(it.getString("peerId")), it.getInt("status"))
                        }
                    assertEquals(name, expected, got)
                    if (canonical) assertArrayEquals(name, body, WifiContract.serialize(got!!))
                }
                else -> fail("$name: unknown control type")
            }
        }
    }
}
