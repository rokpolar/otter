package com.rokpolar.otter.sidecar.session

import com.rokpolar.otter.sidecar.wifi.WifiFailure
import kotlin.math.roundToLong
import kotlin.random.Random

/** What to do after an attempt ends. */
sealed interface RetryPlan {
    /** Open [request] after [delayMillis] (0 = right away). */
    data class Open(val request: ConnectionRequest, val delayMillis: Long) : RetryPlan

    /** Ask the activity to resolve USB again (an AOA accessory is single-use per attach). */
    data object ResolveUsb : RetryPlan

    /** The transport keeps listening on its own; nothing to schedule. */
    data object KeepListening : RetryPlan

    /** Don't retry: the user must act (pair again, update, or check the computer). */
    data class Stop(val failure: WifiFailure) : RetryPlan
}

/**
 * Pure retry routing by [ConnectionRequest] kind (no Android types, unit-tested on the JVM).
 *
 * - AOA that cannot open falls back to the ADB listener, as before. So does AOA that ends before the
 *   computer said anything: some tablets keep listing an accessory whose computer is gone, and
 *   opening it again would go on forever. A computer that comes back over AOA attaches it anew.
 * - ADB that throws restarts the ADB listener, as before.
 * - Wi-Fi keeps its destination and backs off 1, 2, 4, then 8 seconds with jitter (plan section 8),
 *   or longer when the host asks with `retry_after_ms` (`busy`, `rate_limited`). It never falls
 *   back to ADB. Terminal failures (pin mismatch, `revoked`, `invalid_proof`,
 *   `incompatible_version`, `protocol_error`) stop retrying.
 */
class ConnectionPolicy(
    private val backoffMillis: LongArray = longArrayOf(1_000, 2_000, 4_000, 8_000),
    private val jitter: Double = 0.2,
    private val random: () -> Double = { Random.nextDouble() },
) {
    init {
        require(backoffMillis.isNotEmpty() && jitter in 0.0..1.0)
    }

    /** [attempt] counts consecutive failures of the same request, starting at 0. */
    fun afterOpenFailure(
        request: ConnectionRequest,
        attempt: Int,
        failure: WifiFailure? = null,
    ): RetryPlan =
        when (request) {
            is ConnectionRequest.UsbAccessory -> RetryPlan.Open(ConnectionRequest.UsbAdb, 0)
            ConnectionRequest.UsbAdb -> RetryPlan.Open(ConnectionRequest.UsbAdb, 0)
            is ConnectionRequest.Wifi ->
                if (failure?.terminal == true) {
                    RetryPlan.Stop(failure)
                } else {
                    RetryPlan.Open(request, maxOf(backoff(attempt), failure?.retryAfterMs ?: 0))
                }
        }

    /**
     * After a protocol session ends on its own (not via stop()). [answered] tells whether the
     * computer ever sent anything in it.
     */
    fun afterSessionEnd(request: ConnectionRequest, answered: Boolean = true): RetryPlan =
        when (request) {
            is ConnectionRequest.UsbAccessory ->
                if (answered) RetryPlan.ResolveUsb else RetryPlan.Open(ConnectionRequest.UsbAdb, 0)
            ConnectionRequest.UsbAdb -> RetryPlan.KeepListening
            is ConnectionRequest.Wifi -> RetryPlan.Open(request, backoff(0))
        }

    fun backoff(attempt: Int): Long {
        val base = backoffMillis[attempt.coerceIn(0, backoffMillis.lastIndex)]
        val spread = (random() * 2 - 1) * jitter // -jitter..+jitter
        return (base * (1 + spread)).roundToLong().coerceAtLeast(0)
    }
}
