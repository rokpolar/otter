package com.rokpolar.otter.sidecar.wifi

import android.security.keystore.KeyPermanentlyInvalidatedException
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.Key
import java.security.KeyStore
import java.security.KeyStoreException
import java.security.MessageDigest
import java.security.UnrecoverableKeyException
import javax.crypto.BadPaddingException
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONArray
import org.json.JSONObject

/** Seals shared secrets at rest. Android uses [KeystoreSecretCipher]; JVM tests use a fake. */
interface SecretCipher {
    fun seal(plain: ByteArray): ByteArray

    fun open(sealed: ByteArray): ByteArray
}

/**
 * Runs [getKey]. The Keystore also reports a failed service call as [UnrecoverableKeyException],
 * with that failure as the cause. That is rethrown as a lookup failure, so it isn't mistaken for a
 * lost key.
 */
internal fun lookUpKey(getKey: () -> Key?): SecretKey? =
    try {
        getKey() as? SecretKey
    } catch (e: UnrecoverableKeyException) {
        val cause = e.cause ?: throw e
        throw KeyStoreException("couldn't look up the key", cause)
    }

/**
 * AES-256-GCM with a non-exportable Android Keystore key. Output is the 12-byte IV followed by the
 * ciphertext and tag. Uninstalling the app (or clearing its data) deletes the key, and with it
 * every saved pairing.
 */
class KeystoreSecretCipher(private val alias: String = "otter-wifi-secrets") : SecretCipher {
    /** The key already in the Keystore, or null if there is none. Never creates one. */
    private fun existingKey(): SecretKey? {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        return lookUpKey { store.getKey(alias, null) }
    }

    /** For sealing only: a new key can't open anything sealed before it. */
    private fun key(): SecretKey {
        existingKey()?.let { return it }
        val generator = KeyGenerator.getInstance("AES", KEYSTORE)
        generator.init(
            android.security.keystore.KeyGenParameterSpec.Builder(
                    alias,
                    android.security.keystore.KeyProperties.PURPOSE_ENCRYPT or
                        android.security.keystore.KeyProperties.PURPOSE_DECRYPT,
                )
                .setBlockModes(android.security.keystore.KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(android.security.keystore.KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generator.generateKey()
    }

    override fun seal(plain: ByteArray): ByteArray {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key()) }
        return cipher.iv + cipher.doFinal(plain)
    }

    override fun open(sealed: ByteArray): ByteArray {
        require(sealed.size > IV_SIZE) { "sealed secret too short" }
        val key = existingKey() ?: throw UnrecoverableKeyException("the sealing key is gone")
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, sealed, 0, IV_SIZE))
        return cipher.doFinal(sealed, IV_SIZE, sealed.size - IV_SIZE)
    }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_SIZE = 12
    }
}

/** Where the host list lives. Writes must be atomic and durable before returning. */
interface TrustFile {
    fun read(): String?

    fun write(text: String)
}

/**
 * Write to a temporary file, fsync, then rename over the old file, so a crash leaves either the
 * old list or the new one. Lives in `noBackupFilesDir`, which Android never backs up.
 */
class AtomicTrustFile(private val file: File) : TrustFile {
    override fun read(): String? = if (file.exists()) file.readText() else null

    override fun write(text: String) {
        val temp = File(file.parentFile, "${file.name}.tmp")
        FileOutputStream(temp).use {
            it.write(text.toByteArray(Charsets.UTF_8))
            it.fd.sync()
        }
        if (!temp.renameTo(file)) throw IOException("couldn't replace ${file.name}")
    }
}

/**
 * A computer this tablet paired with (or is pairing with). [committed] is false between storing
 * the credentials and seeing `pair_accepted` (or a successful proof that recovers a lost one).
 */
class SavedHost(
    pin: ByteArray,
    peerId: ByteArray,
    val label: String,
    val endpoints: List<WifiContract.Endpoint>,
    val committed: Boolean,
    val lastConnectedMillis: Long? = null,
) {
    private val pinBytes = pin.copyOf()
    private val peerBytes = peerId.copyOf()

    val pin: ByteArray
        get() = pinBytes.copyOf()

    val peerId: ByteArray
        get() = peerBytes.copyOf()

    /** Stable key for this computer: its pin. Safe to show in logs only truncated. */
    val id: String
        get() = WifiContract.base64url(pinBytes)

    fun matches(pin: ByteArray) = MessageDigest.isEqual(pinBytes, pin)

    override fun toString() = "SavedHost($label, committed=$committed)"
}

/**
 * Saved computers: pin, peer ID, label, last-known endpoints and pending/committed state in a
 * private file, with the shared secret sealed by a [SecretCipher].
 *
 * A computer has at most one committed record, one pending record of the latest attempt and one
 * pending record kept for recovery. Pairing it again adds the
 * pending one and leaves the committed one alone until [promote] replaces it, so an attempt that
 * is cut short never costs a working pairing. A pending record marked by [keepForRecovery] outlives
 * its attempt, until the computer's answers settle which of the two it accepts. The secrets are sealed with one shared Keystore key,
 * so dropping a record from the file is all it takes to delete its secret.
 */
class HostTrustStore(private val file: TrustFile, private val cipher: SecretCipher) {
    /** What [readSecret] found. Only [PermanentError] means the saved secret is lost for good. */
    sealed interface SecretLookup {
        class Found(val secret: ByteArray) : SecretLookup

        /** No record for this pin and peer ID. */
        data object Missing : SecretLookup

        /** The key is gone or invalidated, or the sealed secret is damaged. */
        class PermanentError(val cause: Throwable) : SecretLookup

        /** The Keystore or the file failed for now. The record is still there; try again later. */
        class TransientError(val cause: Throwable) : SecretLookup
    }

    private val lock = Any()

    /** Whether the file is known to hold no pending record that an earlier process left behind. */
    private var leftoversCleared = false

    /** Pending records that an attempt really took out of the file, by that attempt's peer ID. */
    private val replaced = mutableMapOf<String, List<Record>>()

    private fun allHosts(): List<SavedHost> = synchronized(lock) { load().map { it.host } }

    /** Every saved computer once: its committed pairing, or its newest pending one if it has none. */
    fun hosts(): List<SavedHost> =
        synchronized(lock) { load() }
            .groupBy { it.host.id }
            .values
            .map { records -> (records.firstOrNull { it.host.committed } ?: newest(records)!!).host }

    /** The newest pairing with this computer: a pending one while there is one. */
    fun find(pin: ByteArray): SavedHost? =
        newest(synchronized(lock) { load() }.filter { it.host.matches(pin) })?.host

    /** Of one computer's records: the latest attempt, then the one kept for recovery, then the committed one. */
    private fun newest(records: List<Record>): Record? =
        records.firstOrNull { it.isAttempt } ?: records.firstOrNull { it.recoverable } ?: records.firstOrNull()

    /** The working pairing with this computer, even while it is being paired again. */
    fun findCommitted(pin: ByteArray): SavedHost? = allHosts().firstOrNull { it.committed && it.matches(pin) }

    /** The pending pairing [keepForRecovery] marked, if the computer has one. */
    fun findRecoverable(pin: ByteArray): SavedHost? =
        synchronized(lock) { load().firstOrNull { it.recoverable && it.host.matches(pin) }?.host }

    /**
     * The computer may have committed this pending pairing, but the Keystore kept the tablet from
     * asking. It is kept, also across restarts and later attempts, for [WifiClient.authenticate] to
     * settle. Only the latest one is: it replaces one kept before.
     */
    fun keepForRecovery(pin: ByteArray, peerId: ByteArray) =
        synchronized(lock) {
            val records = load()
            val pending = records.firstOrNull { it.isFor(pin, peerId) && !it.host.committed } ?: return
            val older = records.filter { it !== pending && it.recoverable && it.host.matches(pin) }
            save(records.filterNot { it === pending || it in older } + pending.copy(recoverable = true))
            remember(peerId, older)
        }

    /** Only once the file no longer has [records], so the undo can't duplicate one. */
    private fun remember(peerId: ByteArray, records: List<Record>) {
        if (records.isNotEmpty()) replaced.merge(WifiContract.base64url(peerId), records) { a, b -> a + b }
    }

    /** The pairing with exactly this [peerId], even while the computer is being paired again. */
    fun find(pin: ByteArray, peerId: ByteArray): SavedHost? =
        allHosts().firstOrNull { it.matches(pin) && it.peerId.contentEquals(peerId) }

    /**
     * [savePending], returning what undoes it. The undo drops only this attempt's record, and puts back
     * the older pending ones it took out of the file, as the host may have committed them: one from
     * an earlier attempt if there is no committed pairing, and one kept for recovery if
     * [keepForRecovery] replaced it with this attempt's. A record that stayed in the file is never
     * put back, whatever became of it meanwhile.
     */
    internal fun stagePairing(
        pin: ByteArray,
        peerId: ByteArray,
        secret: ByteArray,
        label: String,
        endpoints: List<WifiContract.Endpoint>,
    ): () -> Unit {
        synchronized(lock) {
            val older = load().filter { it.host.matches(pin) && it.isAttempt }
            savePending(pin, peerId, secret, label, endpoints)
            remember(peerId, older)
        }
        return { undoPairing(pin, peerId) }
    }

    private fun undoPairing(pin: ByteArray, peerId: ByteArray) =
        synchronized(lock) {
            val records = load()
            val rest = records.filterNot { it.isFor(pin, peerId) && !it.host.committed }
            if (rest.size < records.size) {
                val left = rest.filter { it.host.matches(pin) }
                val older = replaced[WifiContract.base64url(peerId)].orEmpty().filter { old ->
                    if (old.recoverable) left.none { it.recoverable } else left.none { it.host.committed }
                }
                save(rest + older)
            }
            replaced -= WifiContract.base64url(peerId)
        }

    /**
     * Stores credentials before `pair_request` is sent, so a lost reply can be recovered. Replaces
     * the pending record of an earlier attempt, never a committed one or one kept for recovery.
     */
    fun savePending(
        pin: ByteArray,
        peerId: ByteArray,
        secret: ByteArray,
        label: String,
        endpoints: List<WifiContract.Endpoint>,
    ) = update { records ->
        records.filterNot { it.host.matches(pin) && it.isAttempt } +
            Record(SavedHost(pin, peerId, label, endpoints, committed = false), cipher.seal(secret))
    }

    /**
     * A credential provisioned over an authenticated USB session (WIFI_PROVISION): the host
     * commits only after this tablet answers "stored", so it is saved as committed.
     */
    fun saveProvisioned(
        pin: ByteArray,
        peerId: ByteArray,
        secret: ByteArray,
        label: String,
        endpoints: List<WifiContract.Endpoint>,
    ) = update { records ->
        records.filterNot { it.host.matches(pin) } +
            Record(SavedHost(pin, peerId, label, endpoints, committed = true), cipher.seal(secret))
    }

    /**
     * `pair_accepted` (or a proof the host accepted) arrived: the pending record becomes the
     * computer's only one, in the same write that drops those it replaces. Recovering an older
     * pairing leaves the attempt that came after it alone. Returns the
     * committed pairing with [peerId], or null if it is gone: removed, or replaced by another one.
     */
    fun promote(pin: ByteArray, peerId: ByteArray): SavedHost? =
        synchronized(lock) {
            val records = load()
            val record = records.firstOrNull { it.isFor(pin, peerId) } ?: return null
            if (record.host.committed) return record.host
            val host = record.host.run {
                SavedHost(pin, peerId, label, endpoints, committed = true, lastConnectedMillis)
            }
            val kept = records.filterNot {
                it.host.matches(pin) && (it === record || !(record.recoverable && it.isAttempt))
            }
            save(kept + Record(host, record.sealed))
            host
        }

    /**
     * Puts [endpoint] first so the next reconnect dials it first. A committed pairing that connects
     * also settles that the one kept for recovery isn't needed.
     */
    fun markConnected(pin: ByteArray, peerId: ByteArray, endpoint: WifiContract.Endpoint, now: Long) =
        update { records ->
            val works = records.any { it.isFor(pin, peerId) && it.host.committed }
            records
                .filterNot { works && it.recoverable && it.host.matches(pin) }
                .changed(pin, peerId) {
                    val ordered = (listOf(endpoint) + it.endpoints.filter { e -> e != endpoint })
                        .take(WifiContract.MAX_ENDPOINTS)
                    SavedHost(it.pin, it.peerId, it.label, ordered, it.committed, now)
                }
        }

    /** Puts addresses the user typed or a scan found first, so the next dial tries them first. */
    fun addEndpoints(pin: ByteArray, peerId: ByteArray, found: List<WifiContract.Endpoint>) =
        change(pin, peerId) {
            val ordered = (found + it.endpoints.filter { e -> e !in found }).distinct().take(WifiContract.MAX_ENDPOINTS)
            SavedHost(it.pin, it.peerId, it.label, ordered, it.committed, it.lastConnectedMillis)
        }

    fun forget(pin: ByteArray) = update { records -> records.filterNot { it.host.matches(pin) } }

    /** Forgets only the pairing with [peerId]: a newer one with the same computer stays. */
    fun forget(pin: ByteArray, peerId: ByteArray) =
        synchronized(lock) {
            save(load().filterNot { it.isFor(pin, peerId) })
            // Revoked for good, so undoing the attempt that replaced it mustn't bring it back either.
            replaced.replaceAll { _, records -> records.filterNot { it.isFor(pin, peerId) } }
        }

    /** Only the record with the same [peerId] is changed: a newer pairing is never overwritten. */
    private fun change(pin: ByteArray, peerId: ByteArray, transform: (SavedHost) -> SavedHost) =
        update { it.changed(pin, peerId, transform) }

    private fun List<Record>.changed(pin: ByteArray, peerId: ByteArray, transform: (SavedHost) -> SavedHost) =
        map { if (it.isFor(pin, peerId)) it.copy(host = transform(it.host)) else it }

    /** The secret of [host], read only after TLS has verified the host's pin. */
    fun readSecret(host: SavedHost): SecretLookup =
        synchronized(lock) {
            val record =
                try {
                    load().firstOrNull { it.isFor(host.pin, host.peerId) }
                } catch (e: Exception) {
                    return SecretLookup.TransientError(e) // the file couldn't be read
                } ?: return SecretLookup.Missing
            try {
                SecretLookup.Found(cipher.open(record.sealed))
            } catch (e: Exception) {
                if (isPermanent(e)) SecretLookup.PermanentError(e) else SecretLookup.TransientError(e)
            }
        }

    /** [readSecret] for callers that don't need to know why there is no secret. */
    fun secret(host: SavedHost): ByteArray? = (readSecret(host) as? SecretLookup.Found)?.secret

    private fun isPermanent(error: Throwable): Boolean =
        generateSequence(error) { it.cause }
            .take(MAX_CAUSES) // a cause chain can loop
            .any {
                it is KeyPermanentlyInvalidatedException ||
                    it is BadPaddingException || // includes AEADBadTagException
                    it is UnrecoverableKeyException ||
                    it is IllegalArgumentException
            }

    /** [recoverable] is only ever set on a pending record; see [keepForRecovery]. */
    private data class Record(val host: SavedHost, val sealed: ByteArray, val recoverable: Boolean = false) {
        /** Pending and not kept for recovery: only its own attempt still needs it. */
        val isAttempt: Boolean
            get() = !host.committed && !recoverable

        fun isFor(pin: ByteArray, peerId: ByteArray) = host.matches(pin) && host.peerId.contentEquals(peerId)
    }

    private fun update(transform: (List<Record>) -> List<Record>) =
        synchronized(lock) { save(transform(load())) }

    /**
     * The saved records. A pending record next to a committed one when this process first looks
     * belongs to an attempt that died with an earlier process, and is dropped unless it was kept
     * for recovery. A pending record on its own is kept too: it may be all there is to recover a
     * pairing the host committed.
     */
    private fun load(): List<Record> {
        val records = read()
        if (leftoversCleared) return records
        val kept = records.filter { record ->
            !record.isAttempt || records.none { it.host.committed && it.host.matches(record.host.pin) }
        }
        if (kept.size == records.size) {
            leftoversCleared = true
        } else {
            runCatching { save(kept) } // if this fails, the next load or save clears them
        }
        return kept
    }

    private fun read(): List<Record> {
        val text = file.read() ?: return emptyList()
        val array = runCatching { JSONObject(text).getJSONArray("hosts") }.getOrNull() ?: return emptyList()
        return (0 until array.length()).mapNotNull { index ->
            runCatching {
                    val o = array.getJSONObject(index)
                    val endpoints = o.getJSONArray("endpoints")
                    Record(
                        SavedHost(
                            WifiContract.decodeBase64url(o.getString("pin"), 32),
                            WifiContract.decodeBase64url(o.getString("peer_id"), 16),
                            WifiContract.checkLabel(o.getString("label")),
                            (0 until endpoints.length()).map {
                                WifiContract.parseEndpoint(endpoints.getString(it))
                            },
                            o.getBoolean("committed"),
                            if (o.has("last_connected")) o.getLong("last_connected") else null,
                        ),
                        WifiContract.decodeBase64url(o.getString("sealed")),
                        !o.getBoolean("committed") && o.optBoolean("recoverable"),
                    )
                }
                .getOrNull() // a damaged record is dropped, never half-trusted
        }
    }

    private fun save(records: List<Record>) {
        val array = JSONArray()
        for (record in records) {
            val host = record.host
            array.put(
                JSONObject()
                    .put("pin", WifiContract.base64url(host.pin))
                    .put("peer_id", WifiContract.base64url(host.peerId))
                    .put("label", host.label)
                    .put("endpoints", JSONArray(host.endpoints.map { it.toString() }))
                    .put("committed", host.committed)
                    .put("sealed", WifiContract.base64url(record.sealed))
                    .apply { host.lastConnectedMillis?.let { put("last_connected", it) } }
                    .apply { if (record.recoverable) put("recoverable", true) }
            )
        }
        file.write(JSONObject().put("version", VERSION).put("hosts", array).toString())
        leftoversCleared = true // what is saved always comes from load()
    }

    private companion object {
        const val MAX_CAUSES = 16

        /**
         * 2: a computer can have a pending record besides its committed one, and a pending record
         * can be "recoverable". Version 1 had one record per computer and no such mark; both are
         * read alike.
         */
        const val VERSION = 2
    }
}
