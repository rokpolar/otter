package com.rokpolar.otter.sidecar.wifi

import android.security.keystore.KeyPermanentlyInvalidatedException
import com.rokpolar.otter.sidecar.wifi.HostTrustStore.SecretLookup
import java.io.IOException
import java.security.InvalidKeyException
import java.security.KeyStoreException
import java.security.ProviderException
import java.security.UnrecoverableKeyException
import javax.crypto.AEADBadTagException
import javax.crypto.BadPaddingException
import javax.crypto.spec.SecretKeySpec
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class HostTrustStoreTest {
    private class FlakyFile : TrustFile {
        var text: String? = null
        var failure: Exception? = null

        override fun read(): String? {
            failure?.let { throw it }
            return text
        }

        override fun write(text: String) {
            this.text = text
        }
    }

    private class FlakyCipher : SecretCipher {
        var failure: Exception? = null

        override fun seal(plain: ByteArray) = plain.reversedArray()

        override fun open(sealed: ByteArray): ByteArray {
            failure?.let { throw it }
            return sealed.reversedArray()
        }
    }

    private val pin = ByteArray(32) { 1 }
    private val peerId = ByteArray(16) { 2 }
    private val secret = ByteArray(32) { it.toByte() }
    private val file = FlakyFile()
    private val cipher = FlakyCipher()
    private val store = HostTrustStore(file, cipher)

    private fun savedHost(): SavedHost {
        store.saveProvisioned(pin, peerId, secret, "Mac", emptyList())
        return store.find(pin)!!
    }

    private fun assertFound(host: SavedHost) {
        assertArrayEquals(secret, (store.readSecret(host) as SecretLookup.Found).secret)
        assertArrayEquals(secret, store.secret(host))
    }

    @Test
    fun savedSecretIsFound() = assertFound(savedHost())

    @Test
    fun unknownPinOrPeerIsMissing() {
        val host = savedHost()
        val otherPeer = SavedHost(pin, ByteArray(16) { 9 }, "Mac", emptyList(), committed = true)
        assertEquals(SecretLookup.Missing, store.readSecret(otherPeer))
        store.forget(pin)
        assertEquals(SecretLookup.Missing, store.readSecret(host))
        assertNull(store.secret(host))
    }

    @Test
    fun lostKeyOrDamagedSecretIsPermanent() {
        val host = savedHost()
        val errors =
            listOf(
                KeyPermanentlyInvalidatedException(),
                AEADBadTagException(),
                BadPaddingException(),
                UnrecoverableKeyException(),
                IllegalArgumentException(),
            )
        for (error in errors + errors.map { ProviderException(RuntimeException(it)) }) {
            cipher.failure = error
            val result = store.readSecret(host)
            assertTrue("$error", result is SecretLookup.PermanentError)
            assertSame(error, (result as SecretLookup.PermanentError).cause)
            assertNull(store.secret(host))
        }
    }

    @Test
    fun otherFailuresAreTransientAndKeepTheRecord() {
        val host = savedHost()
        val before = file.text
        val errors =
            listOf(
                KeyStoreException(),
                ProviderException(),
                IOException(),
                RuntimeException(),
                InvalidKeyException(KeyStoreException()),
            )
        for (error in errors) {
            cipher.failure = error
            val result = store.readSecret(host)
            assertTrue("$error", result is SecretLookup.TransientError)
            assertSame(error, (result as SecretLookup.TransientError).cause)
            assertNull(store.secret(host))
            assertEquals(before, file.text)

            cipher.failure = null
            assertFound(host)
        }
    }

    /** What [KeystoreSecretCipher] makes of a failed key lookup, and how the store then sees it. */
    @Test
    fun failedKeyLookupIsTransientButALostKeyIsPermanent() {
        val host = savedHost()
        val service = IOException("Keystore service died")
        val busy =
            assertThrows(KeyStoreException::class.java) {
                lookUpKey { throw UnrecoverableKeyException().apply { initCause(service) } }
            }
        assertSame(service, busy.cause)
        cipher.failure = busy
        assertTrue(store.readSecret(host) is SecretLookup.TransientError)

        val lost = UnrecoverableKeyException()
        val thrown = assertThrows(UnrecoverableKeyException::class.java) { lookUpKey { throw lost } }
        assertSame(lost, thrown)
        cipher.failure = thrown
        assertTrue(store.readSecret(host) is SecretLookup.PermanentError)
    }

    @Test
    fun keyLookupReturnsTheKeyOrNull() {
        val key = SecretKeySpec(ByteArray(32), "AES")
        assertSame(key, lookUpKey { key })
        assertNull(lookUpKey { null })
    }

    @Test
    fun unreadableFileIsTransient() {
        val host = savedHost()
        file.failure = IOException("busy")
        assertTrue(store.readSecret(host) is SecretLookup.TransientError)
        file.failure = null
        assertFound(host)
    }

    @Test
    fun loopingCauseChainEnds() {
        val host = savedHost()
        val outer = RuntimeException()
        outer.initCause(RuntimeException(outer))
        cipher.failure = outer
        assertTrue(store.readSecret(host) is SecretLookup.TransientError)
    }
}
