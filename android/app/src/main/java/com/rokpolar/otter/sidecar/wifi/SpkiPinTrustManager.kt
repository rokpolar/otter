package com.rokpolar.otter.sidecar.wifi

import java.net.Socket
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLEngine
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509ExtendedTrustManager

/**
 * Trusts exactly one desktop identity: the SHA-256 of the leaf certificate's DER
 * SubjectPublicKeyInfo must equal [pin] (docs/WIFI-PROTOCOL.md). Chain, issuer, host name and
 * validity dates are deliberately ignored; the host certificate is self-signed and the pin from
 * the invitation (or USB provisioning) is the only trust anchor. A mismatch fails the TLS
 * handshake, so no invitation token or credential is ever sent to the wrong host.
 *
 * Extends [X509ExtendedTrustManager] so the platform does not wrap it with its own endpoint
 * identification. [WifiClient] uses it for every connection.
 */
class SpkiPinTrustManager private constructor(
    private val pin: ByteArray?,
    private val hint: ByteArray?,
) : X509ExtendedTrustManager() {
    constructor(pin: ByteArray) : this(pin.copyOf().also { require(it.size == 32) }, null)

    @Volatile internal var observedPin: ByteArray? = null
        private set

    internal fun context(): SSLContext =
        SSLContext.getInstance("TLSv1.3").apply { init(null, arrayOf(this@SpkiPinTrustManager), null) }

    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        val leaf = chain?.firstOrNull() ?: throw CertificateException("empty certificate chain")
        val actual =
            try {
                WifiContract.spkiPin(leaf.encoded)
            } catch (e: WifiContract.ContractException) {
                throw CertificateException("unreadable certificate", e)
            }
        if (pin != null && !MessageDigest.isEqual(actual, pin)) throw PinMismatchException()
        if (hint != null && !MessageDigest.isEqual(actual.copyOf(8), hint)) throw PinMismatchException()
        observedPin = actual
    }

    override fun checkServerTrusted(
        chain: Array<out X509Certificate>?,
        authType: String?,
        socket: Socket?,
    ) = checkServerTrusted(chain, authType)

    override fun checkServerTrusted(
        chain: Array<out X509Certificate>?,
        authType: String?,
        engine: SSLEngine?,
    ) = checkServerTrusted(chain, authType)

    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?): Unit =
        throw CertificateException("Otter tablets do not accept client connections")

    override fun checkClientTrusted(
        chain: Array<out X509Certificate>?,
        authType: String?,
        socket: Socket?,
    ) = checkClientTrusted(chain, authType)

    override fun checkClientTrusted(
        chain: Array<out X509Certificate>?,
        authType: String?,
        engine: SSLEngine?,
    ) = checkClientTrusted(chain, authType)

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

    companion object {
        /** A TLS 1.3-only client context that trusts only [pin]. */
        fun context(pin: ByteArray): SSLContext = SpkiPinTrustManager(pin).context()

        // Only the initial six-digit flow can observe a previously unknown key.
        internal fun observing(hint: ByteArray?): SpkiPinTrustManager {
            require(hint == null || hint.size == 8)
            return SpkiPinTrustManager(null, hint?.copyOf())
        }

        /** Restricts a socket from [context] to TLS 1.3 before its handshake starts. */
        fun restrict(socket: SSLSocket): SSLSocket =
            socket.apply { enabledProtocols = arrayOf("TLSv1.3") }
    }
}

/** The host presented a different key than the pinned one: never retried automatically. */
class PinMismatchException : CertificateException("host pin mismatch")
