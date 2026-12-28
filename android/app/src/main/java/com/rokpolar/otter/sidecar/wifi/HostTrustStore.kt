package com.rokpolar.otter.sidecar.wifi

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.KeyStore
import java.security.MessageDigest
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
 * AES-256-GCM with a non-exportable Android Keystore key. Output is the 12-byte IV followed by the
 * ciphertext and tag. Uninstalling the app (or clearing its data) deletes the key, and with it
 * every saved pairing.
 */
class KeystoreSecretCipher(private val alias: String = "otter-wifi-secrets") : SecretCipher {
    private fun key(): SecretKey {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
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
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, sealed, 0, IV_SIZE))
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
 * private file, with the shared secret sealed by a [SecretCipher]. One record per host pin;
 * pairing the same computer again replaces its record.
 */
class HostTrustStore(private val file: TrustFile, private val cipher: SecretCipher) {
    private val lock = Any()

    fun hosts(): List<SavedHost> = synchronized(lock) { load().map { it.host } }

    fun find(pin: ByteArray): SavedHost? = hosts().firstOrNull { it.matches(pin) }

    /** Keep the previous sealed record available if a pairing attempt is explicitly refused. */
    internal fun stagePairing(
        pin: ByteArray,
        peerId: ByteArray,
        secret: ByteArray,
        label: String,
        endpoints: List<WifiContract.Endpoint>,
    ): () -> Unit {
        val previous = synchronized(lock) {
            val prior = load().firstOrNull { it.host.matches(pin) }
            savePending(pin, peerId, secret, label, endpoints)
            prior
        }
        return {
            update { records ->
                records.flatMap {
                    if (it.host.matches(pin) && it.host.peerId.contentEquals(peerId) && !it.host.committed) {
                        listOfNotNull(previous)
                    } else {
                        listOf(it)
                    }
                }
            }
        }
    }

    /** Stores credentials before `pair_request` is sent, so a lost reply can be recovered. */
    fun savePending(
        pin: ByteArray,
        peerId: ByteArray,
        secret: ByteArray,
        label: String,
        endpoints: List<WifiContract.Endpoint>,
    ) = update { records ->
        records.filterNot { it.host.matches(pin) } +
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

    /** `pair_accepted` (or a proof the host accepted) arrived. */
    fun promote(pin: ByteArray, peerId: ByteArray) = change(pin, peerId) {
        SavedHost(it.pin, it.peerId, it.label, it.endpoints, committed = true, it.lastConnectedMillis)
    }

    /** Puts [endpoint] first so the next reconnect dials it first. */
    fun markConnected(pin: ByteArray, peerId: ByteArray, endpoint: WifiContract.Endpoint, now: Long) =
        change(pin, peerId) {
            val ordered = (listOf(endpoint) + it.endpoints.filter { e -> e != endpoint })
                .take(WifiContract.MAX_ENDPOINTS)
            SavedHost(it.pin, it.peerId, it.label, ordered, it.committed, now)
        }

    /** Puts addresses the user typed or a scan found first, so the next dial tries them first. */
    fun addEndpoints(pin: ByteArray, peerId: ByteArray, found: List<WifiContract.Endpoint>) =
        change(pin, peerId) {
            val ordered = (found + it.endpoints.filter { e -> e !in found }).distinct().take(WifiContract.MAX_ENDPOINTS)
            SavedHost(it.pin, it.peerId, it.label, ordered, it.committed, it.lastConnectedMillis)
        }

    fun forget(pin: ByteArray) = update { records -> records.filterNot { it.host.matches(pin) } }

    /** Forgets only the pairing with [peerId]: a newer one with the same computer stays. */
    fun forget(pin: ByteArray, peerId: ByteArray) = update { records ->
        records.filterNot { it.host.matches(pin) && it.host.peerId.contentEquals(peerId) }
    }

    /** Only the record with the same [peerId] is changed: a newer pairing is never overwritten. */
    private fun change(pin: ByteArray, peerId: ByteArray, transform: (SavedHost) -> SavedHost) =
        update { records ->
            records.map {
                if (it.host.matches(pin) && it.host.peerId.contentEquals(peerId)) {
                    it.copy(host = transform(it.host))
                } else {
                    it
                }
            }
        }

    /** The secret of [host], read only after TLS has verified the host's pin. */
    fun secret(host: SavedHost): ByteArray? =
        synchronized(lock) {
            val record = load().firstOrNull {
                it.host.matches(host.pin) && it.host.peerId.contentEquals(host.peerId)
            } ?: return null
            runCatching { cipher.open(record.sealed) }.getOrNull()
        }

    private data class Record(val host: SavedHost, val sealed: ByteArray)

    private fun update(transform: (List<Record>) -> List<Record>) =
        synchronized(lock) { save(transform(load())) }

    private fun load(): List<Record> {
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
            )
        }
        file.write(JSONObject().put("version", 1).put("hosts", array).toString())
    }
}
