package com.rokpolar.otter.sidecar.wifi

import com.rokpolar.otter.sidecar.wifi.WifiContract.Json
import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.File
import java.io.IOException
import java.net.InetAddress
import java.net.SocketException
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.SecureRandom
import java.security.Signature
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLException
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket
import kotlin.concurrent.thread
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * W0b spike (docs/WIFI-PROTOCOL.md): JVM TLS 1.3 on loopback with an ephemeral self-signed host
 * certificate, [SpkiPinTrustManager] as the only trust, and the connect challenge/HMAC proof.
 * The host side is throwaway test code. Android's own TLS stack (Conscrypt) still needs the
 * on-device check in W2; this proves the contract and the trust manager on the JVM.
 */
class WifiPinningTest {
    companion object {
        private val random = SecureRandom()
        private val identity by lazy { TestIdentity() }

        fun bytes(count: Int) = ByteArray(count).also(random::nextBytes)
    }

    @Test
    fun handBuiltCertificateCarriesTheKeysSpki() {
        assertArrayEquals(
            identity.keyPair.public.encoded,
            WifiContract.certificateSpki(identity.certificate.encoded),
        )
    }

    @Test
    fun pinnedConnectAndProofReachSessionReady() {
        val peerId = bytes(16)
        val secret = bytes(32)
        SpikeHost(identity, mapOf(peerId.toList() to secret)).use { host ->
            Tablet.connect(host.port, identity.pin).use { tablet ->
                assertEquals("TLSv1.3", tablet.socket.session.protocol)
                tablet.write(WifiContract.preface(WifiContract.KNOWN_FEATURES))
                val preface = WifiContract.parsePreface(tablet.read(8))
                assertEquals(WifiContract.FEATURE_HEARTBEAT, preface.features)
                val reply = tablet.authenticate(peerId, secret, identity.pin)
                assertEquals(WifiContract.message("session_ready"), reply)
                tablet.write(SpikeHost.HELLO)
            }
            assertEquals("streaming:1:18", host.outcome())
        }
    }

    @Test
    fun freshNonceMakesEveryProofDifferent() {
        val peerId = bytes(16)
        val secret = bytes(32)
        SpikeHost(identity, mapOf(peerId.toList() to secret)).use { host ->
            val macs =
                List(2) {
                    Tablet.connect(host.port, identity.pin).use { tablet ->
                        tablet.write(WifiContract.preface(0))
                        tablet.read(8)
                        tablet.authenticate(peerId, secret, identity.pin)
                        tablet.lastMac!!
                    }
                }
            assertNotEquals(macs[0].toList(), macs[1].toList())
        }
    }

    @Test
    fun mismatchedPinFailsTheHandshakeBeforeAnyApplicationByte() {
        SpikeHost(identity, emptyMap()).use { host ->
            val wrong = identity.pin.copyOf().also { it[31] = (it[31].toInt() xor 1).toByte() }
            assertThrows(SSLException::class.java) { Tablet.connect(host.port, wrong) }
            assertTrue(host.outcome().startsWith("closed"))
            assertFalse(host.receivedApplicationData.get())
        }
    }

    @Test
    fun wrongSecretGetsInvalidProof() {
        val peerId = bytes(16)
        SpikeHost(identity, mapOf(peerId.toList() to bytes(32))).use { host ->
            Tablet.connect(host.port, identity.pin).use { tablet ->
                tablet.write(WifiContract.preface(0))
                tablet.read(8)
                val reply = tablet.authenticate(peerId, bytes(32), identity.pin)
                assertEquals(
                    WifiContract.message("error", "code" to Json.Str("invalid_proof")),
                    reply,
                )
            }
            assertEquals("invalid_proof", host.outcome())
        }
    }

    @Test
    fun closingTheSocketUnblocksAPendingRead() {
        SpikeHost(identity, emptyMap()).use { host ->
            val tablet = Tablet.connect(host.port, identity.pin)
            tablet.read(8) // host preface; the host now waits for ours
            val failure = LinkedBlockingQueue<Throwable>()
            val reader = thread {
                try {
                    tablet.read(4)
                } catch (e: IOException) {
                    failure.put(e)
                }
            }
            Thread.sleep(200)
            val started = System.nanoTime()
            tablet.close()
            val error = failure.poll(2, TimeUnit.SECONDS)
            reader.join(2000)
            assertTrue(
                "read was not unblocked: $error",
                error is SocketException || error is SSLException || error is EOFException,
            )
            assertTrue(System.nanoTime() - started < 1_000_000_000L)
        }
    }

    /** JVM tablet role against the Python host spike. Opt-in: OTTER_WIFI_INTEROP=1. */
    @Test
    fun interopWithPythonHost() {
        assumeTrue(System.getenv("OTTER_WIFI_INTEROP") == "1")
        val vectors = File(System.getProperty("otter.wifiVectors")!!)
        val root = vectors.canonicalFile.parentFile?.parentFile?.parentFile ?: error("no repo root")
        val sidecar = File(root, "sidecar_host")
        val peerId = ByteArray(16) { 0x33 }
        val secret = ByteArray(32) { 0x44 }
        val process =
            ProcessBuilder(
                    "python3",
                    "tests/wifi_interop_host.py",
                    WifiContract.base64url(peerId),
                    WifiContract.base64url(secret),
                )
                .directory(sidecar)
                .redirectErrorStream(true)
                .start()
        try {
            val lines = process.inputStream.bufferedReader()
            val ready = org.json.JSONObject(lines.readLine())
            val pin = WifiContract.decodeBase64url(ready.getString("pin"), 32)
            val port = ready.getInt("port")
            val wrong = pin.copyOf().also { it[0] = (it[0].toInt() xor 1).toByte() }
            assertThrows(SSLException::class.java) { Tablet.connect(port, wrong) }
            assertTrue(lines.readLine().startsWith("outcome closed:"))
            Tablet.connect(port, pin).use { tablet ->
                assertEquals("TLSv1.3", tablet.socket.session.protocol)
                tablet.write(WifiContract.preface(WifiContract.FEATURE_HEARTBEAT))
                assertEquals(
                    WifiContract.FEATURE_HEARTBEAT,
                    WifiContract.parsePreface(tablet.read(8)).features,
                )
                val reply = tablet.authenticate(peerId, secret, pin)
                assertEquals(WifiContract.message("session_ready"), reply)
                tablet.write(SpikeHost.HELLO)
            }
            assertEquals("outcome streaming:1:18:1", lines.readLine())
        } finally {
            process.destroy()
        }
    }

    // ---- Throwaway test plumbing ----

    /** Ephemeral P-256 key and a hand-built self-signed X.509 v3 certificate. */
    class TestIdentity {
        val keyPair: KeyPair =
            KeyPairGenerator.getInstance("EC")
                .apply { initialize(ECGenParameterSpec("secp256r1")) }
                .generateKeyPair()
        val certificate: X509Certificate = selfSigned(keyPair)
        val pin: ByteArray = WifiContract.spkiPin(certificate.encoded)

        fun serverContext(): SSLContext {
            val password = CharArray(0)
            val store =
                KeyStore.getInstance("PKCS12").apply {
                    load(null, null)
                    setKeyEntry("host", keyPair.private, password, arrayOf(certificate))
                }
            val keys =
                KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply {
                    init(store, password)
                }
            return SSLContext.getInstance("TLSv1.3").apply { init(keys.keyManagers, null, null) }
        }

        private companion object {
            fun der(tag: Int, content: ByteArray): ByteArray {
                val length =
                    if (content.size < 0x80) {
                        byteArrayOf(content.size.toByte())
                    } else {
                        val raw =
                            byteArrayOf(
                                    (content.size shr 16).toByte(),
                                    (content.size shr 8).toByte(),
                                    content.size.toByte(),
                                )
                                .dropWhile { it == 0.toByte() }
                        byteArrayOf((0x80 or raw.size).toByte()) + raw
                    }
                return byteArrayOf(tag.toByte()) + length + content
            }

            fun bytes(vararg values: Int) = ByteArray(values.size) { values[it].toByte() }

            fun selfSigned(keys: KeyPair): X509Certificate {
                val ecdsaSha256 = bytes(0x06, 0x08, 0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x04, 0x03, 0x02)
                val commonName = bytes(0x06, 0x03, 0x55, 0x04, 0x03)
                val name =
                    der(0x30, der(0x31, der(0x30, commonName + der(0x0C, "Otter Host".toByteArray()))))
                val format =
                    SimpleDateFormat("yyMMddHHmmss'Z'", Locale.US).apply {
                        timeZone = TimeZone.getTimeZone("UTC")
                    }
                val now = System.currentTimeMillis()
                val validity =
                    der(
                        0x30,
                        der(0x17, format.format(Date(now - 86_400_000L)).toByteArray()) +
                            der(0x17, format.format(Date(now + 3650L * 86_400_000L)).toByteArray()),
                    )
                val serial = WifiPinningTest.bytes(16).also { it[0] = (it[0].toInt() and 0x7F or 1).toByte() }
                val tbs =
                    der(
                        0x30,
                        der(0xA0, der(0x02, bytes(2))) +
                            der(0x02, serial) +
                            der(0x30, ecdsaSha256) +
                            name +
                            validity +
                            name +
                            keys.public.encoded,
                    )
                val signature =
                    Signature.getInstance("SHA256withECDSA").run {
                        initSign(keys.private)
                        update(tbs)
                        sign()
                    }
                val cert = der(0x30, tbs + der(0x30, ecdsaSha256) + der(0x03, bytes(0) + signature))
                return CertificateFactory.getInstance("X.509")
                    .generateCertificate(ByteArrayInputStream(cert)) as X509Certificate
            }
        }
    }

    class Tablet(val socket: SSLSocket) : AutoCloseable {
        private val input = DataInputStream(socket.inputStream)
        var lastMac: ByteArray? = null

        fun write(data: ByteArray) = socket.outputStream.run {
            write(data)
            flush()
        }

        fun read(count: Int): ByteArray = ByteArray(count).also { input.readFully(it) }

        fun send(message: Map<String, Json>) = write(WifiContract.encodeMessage(message))

        fun receive(): Map<String, Json> {
            val h = read(4)
            val length =
                (h[0].toLong() and 0xFF) or
                    ((h[1].toLong() and 0xFF) shl 8) or
                    ((h[2].toLong() and 0xFF) shl 16) or
                    ((h[3].toLong() and 0xFF) shl 24)
            return WifiContract.parseMessage(read(WifiContract.checkFrameLength(length)))
        }

        /** connect_request → challenge → proof; returns the host's final reply. */
        fun authenticate(peerId: ByteArray, secret: ByteArray, pin: ByteArray): Map<String, Json> {
            send(WifiContract.message("connect_request", "peer_id" to Json.Str(WifiContract.base64url(peerId))))
            val challenge = receive()
            if (challenge["type"] != Json.Str("challenge")) return challenge
            val session = WifiContract.decodeBase64url((challenge["session_id"] as Json.Str).value)
            val nonce = WifiContract.decodeBase64url((challenge["nonce"] as Json.Str).value)
            val mac = WifiContract.proofMac(secret, pin, peerId, session, nonce)
            lastMac = mac
            send(WifiContract.message("proof", "mac" to Json.Str(WifiContract.base64url(mac))))
            return receive()
        }

        override fun close() = socket.close()

        companion object {
            /** The tablet role: TLS 1.3 only, trusting exactly [pin]. */
            fun connect(port: Int, pin: ByteArray): Tablet {
                val socket =
                    SpkiPinTrustManager.context(pin)
                        .socketFactory
                        .createSocket(InetAddress.getLoopbackAddress(), port) as SSLSocket
                try {
                    SpkiPinTrustManager.restrict(socket).soTimeout = 5000
                    socket.startHandshake()
                } catch (e: IOException) {
                    socket.close()
                    throw e
                }
                return Tablet(socket)
            }
        }
    }

    class SpikeHost(identity: TestIdentity, private val peers: Map<List<Byte>, ByteArray>) :
        AutoCloseable {
        private val pin = identity.pin
        private val server =
            (identity.serverContext()
                    .serverSocketFactory
                    .createServerSocket(0, 8, InetAddress.getLoopbackAddress()) as SSLServerSocket)
                .apply { enabledProtocols = arrayOf("TLSv1.3") }
        private val outcomes = LinkedBlockingQueue<String>()
        val receivedApplicationData = AtomicBoolean(false)
        val port = server.localPort
        private val acceptor = thread(isDaemon = true) { acceptLoop() }

        fun outcome(): String = outcomes.poll(5, TimeUnit.SECONDS) ?: "timeout"

        override fun close() {
            server.close()
            acceptor.join(2000)
        }

        private fun acceptLoop() {
            while (!server.isClosed) {
                val socket =
                    try {
                        server.accept() as SSLSocket
                    } catch (e: IOException) {
                        return
                    }
                thread(isDaemon = true) {
                    socket.use {
                        outcomes.put(
                            try {
                                it.soTimeout = 5000
                                it.startHandshake()
                                session(Tablet(it))
                            } catch (e: Exception) {
                                "closed:${e.javaClass.simpleName}"
                            }
                        )
                    }
                }
            }
        }

        private fun session(peer: Tablet): String {
            peer.write(WifiContract.preface(WifiContract.FEATURE_HEARTBEAT))
            WifiContract.parsePreface(peer.read(8))
            val request = peer.receive()
            receivedApplicationData.set(true)
            val peerId =
                WifiContract.decodeBase64url((request["peer_id"] as? Json.Str)?.value ?: "", 16)
            val secret = peers[peerId.toList()]
            if (secret == null) {
                peer.send(WifiContract.message("error", "code" to Json.Str("revoked")))
                return "revoked"
            }
            val session = bytes(16)
            val nonce = bytes(32)
            peer.send(
                WifiContract.message(
                    "challenge",
                    "session_id" to Json.Str(WifiContract.base64url(session)),
                    "nonce" to Json.Str(WifiContract.base64url(nonce)),
                )
            )
            val proof = peer.receive()
            val mac = WifiContract.decodeBase64url((proof["mac"] as? Json.Str)?.value ?: "", 32)
            if (!WifiContract.verifyProof(secret, pin, peerId, session, nonce, mac)) {
                peer.send(WifiContract.message("error", "code" to Json.Str("invalid_proof")))
                return "invalid_proof"
            }
            peer.send(WifiContract.message("session_ready"))
            val header = peer.read(5)
            val body = peer.read((header[0].toInt() and 0xFF) - 1)
            return "streaming:${header[4]}:${body.size}"
        }

        companion object {
            val HELLO: ByteArray =
                java.nio.ByteBuffer.allocate(23)
                    .order(java.nio.ByteOrder.LITTLE_ENDIAN)
                    .putInt(19)
                    .put(1)
                    .putShort(1)
                    .putInt(1920)
                    .putInt(1200)
                    .putInt(320)
                    .putShort(30)
                    .putShort(18)
                    .array()
        }
    }
}
