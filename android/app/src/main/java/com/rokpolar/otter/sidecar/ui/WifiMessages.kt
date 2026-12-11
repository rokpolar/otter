package com.rokpolar.otter.sidecar.ui

import androidx.annotation.StringRes
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.wifi.WifiFailure

/** What to tell the user about a Wi-Fi failure. */
@StringRes
fun WifiFailure.Kind.message(): Int =
    when (this) {
        WifiFailure.Kind.PIN_MISMATCH -> R.string.wifi_error_pin
        WifiFailure.Kind.REVOKED -> R.string.wifi_error_revoked
        WifiFailure.Kind.INVALID_PROOF -> R.string.wifi_error_proof
        WifiFailure.Kind.INCOMPATIBLE_VERSION -> R.string.wifi_error_version
        WifiFailure.Kind.PROTOCOL_ERROR -> R.string.wifi_error_protocol
        WifiFailure.Kind.INVALID_TOKEN -> R.string.wifi_error_token
        WifiFailure.Kind.EXPIRED_INVITATION -> R.string.wifi_error_expired
        WifiFailure.Kind.REJECTED -> R.string.wifi_error_rejected
        WifiFailure.Kind.BUSY -> R.string.wifi_error_busy
        WifiFailure.Kind.RATE_LIMITED -> R.string.wifi_error_rate
        WifiFailure.Kind.UNREACHABLE -> R.string.wifi_error_unreachable
    }
