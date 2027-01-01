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
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class HostTrustStoreTest {
    private class FlakyFile : TrustFile {
        var text: String? = null
        var failure: Exception? = null
        var writeFailure: Exception? = null
        var writes = 0

        override fun read(): String? {
            failure?.let { throw it }
            return text
        }

        override fun write(text: String) {
            writeFailure?.let { throw it }
            writes++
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

    // ---- Pairing a saved computer again ----

    private val newPeer = ByteArray(16) { 3 }
    private val newSecret = ByteArray(32) { (it + 100).toByte() }

    private fun stageAgain() = store.stagePairing(pin, newPeer, newSecret, "Mac", emptyList())

    private fun sealedText(secret: ByteArray) = WifiContract.base64url(cipher.seal(secret))

    private fun assertOnlyOldPairing(store: HostTrustStore) {
        val kept = store.find(pin)!!
        assertTrue(kept.committed)
        assertArrayEquals(peerId, kept.peerId)
        assertArrayEquals(secret, store.secret(kept))
        assertEquals(1, store.hosts().count { it.matches(pin) })
        assertNull(store.find(pin, newPeer))
        assertFalse("pending secret left in the file", file.text!!.contains(sealedText(newSecret)))
    }

    @Test
    fun pairingAgainKeepsTheCommittedRecordUsable() {
        val old = savedHost()
        stageAgain()
        assertFound(old)
        assertArrayEquals(newPeer, store.find(pin)!!.peerId)
        val listed = store.hosts().single()
        assertTrue(listed.committed)
        assertArrayEquals(peerId, listed.peerId)
    }

    @Test
    fun restartDuringPairingAgainKeepsTheCommittedRecordAndDropsThePendingOne() {
        savedHost()
        stageAgain()
        assertTrue(file.text!!.contains(sealedText(newSecret)))
        assertOnlyOldPairing(HostTrustStore(file, cipher))
    }

    @Test
    fun restartKeepsThePendingRecordOfAFirstPairing() {
        stageAgain()
        val restarted = HostTrustStore(file, cipher)
        val pending = restarted.find(pin)!!
        assertFalse(pending.committed)
        assertArrayEquals(newSecret, restarted.secret(pending))
    }

    @Test
    fun leftoversThatCannotBeClearedYetAreClearedByTheNextLoad() {
        savedHost()
        stageAgain()
        val restarted = HostTrustStore(file, cipher)
        file.writeFailure = IOException("full")
        assertTrue(restarted.find(pin)!!.committed)
        assertTrue(file.text!!.contains(sealedText(newSecret)))
        file.writeFailure = null
        assertOnlyOldPairing(restarted)
    }

    @Test
    fun undoingAnAttemptLeavesOnlyTheCommittedRecord() {
        savedHost()
        val undo = stageAgain()
        undo()
        assertOnlyOldPairing(store)
        undo()
        assertOnlyOldPairing(store)
    }

    @Test
    fun undoingAnAttemptBringsBackAnEarlierPendingRecord() {
        store.savePending(pin, peerId, secret, "Mac", emptyList())
        stageAgain()()
        val kept = store.find(pin)!!
        assertFalse(kept.committed)
        assertArrayEquals(peerId, kept.peerId)
        assertFound(kept)
    }

    @Test
    fun promotingReplacesTheOldRecordAndItsSecretInOneWrite() {
        savedHost()
        val undo = stageAgain()
        val writes = file.writes
        store.promote(pin, newPeer)
        assertEquals(writes + 1, file.writes)
        undo() // too late: the pairing is committed
        for (current in listOf(store, HostTrustStore(file, cipher))) {
            val saved = current.hosts().single()
            assertTrue(saved.committed)
            assertArrayEquals(newPeer, saved.peerId)
            assertArrayEquals(newSecret, current.secret(saved))
            assertNull(current.find(pin, peerId))
        }
        assertFalse(file.text!!.contains(sealedText(secret)))
    }

    @Test
    fun failedPromotionLeavesTheCommittedRecord() {
        savedHost()
        stageAgain()
        file.writeFailure = IOException("full")
        assertThrows(IOException::class.java) { store.promote(pin, newPeer) }
        file.writeFailure = null
        assertOnlyOldPairing(HostTrustStore(file, cipher))
    }

    @Test
    fun recordKeptForRecoverySurvivesRestartsNextToTheCommittedOne() {
        savedHost()
        stageAgain()
        store.keepForRecovery(pin, newPeer)
        store.addEndpoints(pin, newPeer, listOf(WifiContract.Endpoint("10.0.0.2", 27184)))
        val restarted = HostTrustStore(file, cipher).also { it.hosts() }
        for (current in listOf(restarted, HostTrustStore(file, cipher))) {
            assertArrayEquals(peerId, current.hosts().single().peerId)
            val later = current.findRecoverable(pin)!!
            assertFalse(later.committed)
            assertArrayEquals(newPeer, later.peerId)
            assertArrayEquals(newSecret, current.secret(later))
        }
        restarted.promote(pin, newPeer)
        assertNull(restarted.findRecoverable(pin))
        assertArrayEquals(newPeer, restarted.hosts().single().peerId)
    }

    @Test
    fun undoingAnotherAttemptBringsBackTheRecordKeptForRecovery() {
        savedHost()
        stageAgain()
        store.keepForRecovery(pin, newPeer)
        store.stagePairing(pin, ByteArray(16) { 4 }, newSecret, "Mac", emptyList())()
        assertArrayEquals(newPeer, store.findRecoverable(pin)!!.peerId)
        assertArrayEquals(peerId, store.findCommitted(pin)!!.peerId)
    }

    private val thirdPeer = ByteArray(16) { 4 }
    private val thirdSecret = ByteArray(32) { (it + 200).toByte() }

    /** A committed pairing, one kept for recovery, and a third attempt. Returns the attempt's undo. */
    private fun stageThird(): () -> Unit {
        savedHost()
        stageAgain()
        store.keepForRecovery(pin, newPeer)
        return store.stagePairing(pin, thirdPeer, thirdSecret, "Mac", emptyList())
    }

    private fun assertCommittedAndRecoverable(current: HostTrustStore) {
        assertArrayEquals(peerId, current.hosts().single().peerId)
        assertArrayEquals(secret, current.secret(current.findCommitted(pin)!!))
        val kept = current.findRecoverable(pin)!!
        assertArrayEquals(newPeer, kept.peerId)
        assertArrayEquals(newSecret, current.secret(kept))
        assertNull(current.find(pin, thirdPeer))
        assertFalse(file.text!!.contains(sealedText(thirdSecret)))
    }

    @Test
    fun restartDuringAThirdAttemptDropsOnlyThatAttempt() {
        stageThird()
        assertArrayEquals(thirdPeer, store.find(pin)!!.peerId)
        assertArrayEquals(peerId, store.hosts().single().peerId)
        for (sealed in listOf(secret, newSecret, thirdSecret)) assertTrue(file.text!!.contains(sealedText(sealed)))
        assertCommittedAndRecoverable(HostTrustStore(file, cipher))
        assertCommittedAndRecoverable(HostTrustStore(file, cipher))
    }

    @Test
    fun undoingAThirdAttemptDropsOnlyThatAttempt() {
        stageThird()()
        assertCommittedAndRecoverable(store)
    }

    private fun assertOnly(peer: ByteArray) {
        for (current in listOf(store, HostTrustStore(file, cipher))) {
            val saved = current.find(pin)!!
            assertTrue(saved.committed)
            assertArrayEquals(peer, saved.peerId)
            assertNull(current.findRecoverable(pin))
        }
        assertEquals(1, Regex("\"sealed\"").findAll(file.text!!).count())
    }

    @Test
    fun undoingAThirdAttemptKeepsARecoveredPairingOnce() {
        val undo = stageThird()
        store.promote(pin, newPeer)
        undo()
        assertOnly(newPeer)
    }

    @Test
    fun undoingAThirdAttemptDoesNotBringBackASettledRecord() {
        val undo = stageThird()
        store.markConnected(pin, peerId, WifiContract.Endpoint("10.0.0.2", 27184), 1234)
        undo()
        assertOnly(peerId)
    }

    @Test
    fun undoingAThirdAttemptDoesNotBringBackRevokedPairings() {
        val undo = stageThird()
        store.forget(pin, newPeer)
        store.forget(pin, peerId)
        undo()
        assertTrue(store.hosts().isEmpty())
        assertFalse(file.text!!.contains("sealed"))
    }

    /** The third attempt replaced the record kept for recovery, which is then settled elsewhere. */
    @Test
    fun undoingAfterReplacingTheRecoverableRecordRespectsWhatHappenedSince() {
        val revoked = stageThird()
        store.keepForRecovery(pin, thirdPeer)
        store.forget(pin, newPeer) // an older connection is told `revoked` late
        revoked()
        assertOnly(peerId)

        val settled = stageThird()
        store.keepForRecovery(pin, thirdPeer)
        store.markConnected(pin, peerId, WifiContract.Endpoint("10.0.0.2", 27184), 1234)
        settled()
        assertOnly(peerId)
    }

    @Test
    fun promotingAThirdAttemptReplacesBothOthersInOneWrite() {
        stageThird()
        val writes = file.writes
        assertArrayEquals(thirdPeer, store.promote(pin, thirdPeer)!!.peerId)
        assertEquals(writes + 1, file.writes)
        val current = HostTrustStore(file, cipher)
        assertArrayEquals(thirdPeer, current.hosts().single().peerId)
        assertNull(current.findRecoverable(pin))
        assertFalse(file.text!!.contains(sealedText(secret)))
        assertFalse(file.text!!.contains(sealedText(newSecret)))
    }

    @Test
    fun onlyTheLatestRecordIsKeptForRecovery() {
        val undo = stageThird()
        store.keepForRecovery(pin, thirdPeer)
        val restarted = HostTrustStore(file, cipher)
        assertArrayEquals(thirdPeer, restarted.findRecoverable(pin)!!.peerId)
        assertArrayEquals(peerId, restarted.hosts().single().peerId)
        assertNull(restarted.find(pin, newPeer))
        undo() // the computer turned out not to have committed it
        assertCommittedAndRecoverable(store)
        store.keepForRecovery(pin, thirdPeer) // gone by now, so nothing changes
        assertCommittedAndRecoverable(store)
    }

    @Test
    fun recoveringAnOlderPairingLeavesTheRunningAttemptAlone() {
        stageThird()
        store.promote(pin, newPeer)
        assertArrayEquals(newPeer, store.hosts().single().peerId)
        assertNull(store.find(pin, peerId))
        assertArrayEquals(thirdPeer, store.promote(pin, thirdPeer)!!.peerId)
        assertNull(store.find(pin, newPeer))
    }

    @Test
    fun withoutACommittedPairingBothPendingRecordsAreKeptButListedOnce() {
        stageAgain()
        store.keepForRecovery(pin, newPeer)
        store.stagePairing(pin, thirdPeer, thirdSecret, "Mac", emptyList())
        val restarted = HostTrustStore(file, cipher)
        assertArrayEquals(thirdPeer, restarted.hosts().single().peerId)
        assertArrayEquals(thirdPeer, restarted.find(pin)!!.peerId)
        assertArrayEquals(newPeer, restarted.findRecoverable(pin)!!.peerId)
    }

    @Test
    fun promoteReturnsOnlyTheRequestedPairing() {
        savedHost()
        stageAgain()
        store.saveProvisioned(pin, peerId, secret, "Mac", emptyList()) // replaces both records
        val before = file.text
        assertNull(store.promote(pin, newPeer))
        assertEquals(before, file.text)
        assertArrayEquals(peerId, store.promote(pin, peerId)!!.peerId)

        stageAgain()
        val promoted = store.promote(pin, newPeer)!!
        assertTrue(promoted.committed)
        assertArrayEquals(newPeer, promoted.peerId)
    }

    /** What MainActivity connects to when the cable is unplugged after USB-assisted pairing. */
    @Test
    fun provisionedPairingIsFoundWhilePairingAgain() {
        assertNull(store.findCommitted(pin))
        savedHost()
        stageAgain()
        assertFalse(store.find(pin)!!.committed)
        assertArrayEquals(peerId, store.findCommitted(pin)!!.peerId)
        store.forget(pin, peerId)
        assertNull("a pending pairing isn't one to switch to", store.findCommitted(pin))
    }

    @Test
    fun removingAComputerDropsBothRecords() {
        savedHost()
        stageAgain()
        store.forget(pin)
        assertTrue(store.hosts().isEmpty())
        assertNull(store.find(pin))
        assertFalse(file.text!!.contains(sealedText(secret)))
        assertFalse(file.text!!.contains(sealedText(newSecret)))
    }

    /** What version 1 wrote: one record per computer, committed or pending. */
    @Test
    fun version1FileIsReadAndCanPairAgain() {
        fun record(pin: ByteArray, peer: ByteArray, committed: Boolean, extra: String = "") =
            """{"pin":"${WifiContract.base64url(pin)}","peer_id":"${WifiContract.base64url(peer)}",""" +
                """"label":"Mac","endpoints":["192.168.1.5:27184"],"committed":$committed,""" +
                """"sealed":"${sealedText(secret)}"$extra}"""
        val otherPin = ByteArray(32) { 7 }
        val text = """{"version":1,"hosts":[${record(pin, peerId, true, ""","last_connected":1234""")},""" +
            """${record(otherPin, newPeer, false)}]}"""
        file.text = text

        val committed = store.find(pin)!!
        assertTrue(committed.committed)
        assertEquals(1234L, committed.lastConnectedMillis)
        assertEquals(listOf(WifiContract.Endpoint("192.168.1.5", 27184)), committed.endpoints)
        assertFound(committed)
        val pending = store.find(otherPin)!!
        assertFalse(pending.committed)
        assertFound(pending)
        assertEquals("reading alone rewrites nothing", text, file.text)

        stageAgain()
        val restarted = HostTrustStore(file, cipher)
        assertOnlyOldPairing(restarted)
        assertFalse(restarted.find(otherPin)!!.committed)
    }
}
