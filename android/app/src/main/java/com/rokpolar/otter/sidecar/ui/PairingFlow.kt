package com.rokpolar.otter.sidecar.ui

import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.annotation.StringRes
import com.rokpolar.otter.sidecar.R
import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import com.rokpolar.otter.sidecar.wifi.HostDiscovery
import com.rokpolar.otter.sidecar.wifi.OtdcProber
import com.rokpolar.otter.sidecar.wifi.PairingTargets
import com.rokpolar.otter.sidecar.wifi.SavedHost
import com.rokpolar.otter.sidecar.wifi.WifiClient
import com.rokpolar.otter.sidecar.wifi.WifiContract
import com.rokpolar.otter.sidecar.wifi.WifiFailure
import com.rokpolar.otter.sidecar.wifi.WifiServices
import java.util.concurrent.Executor
import kotlin.concurrent.thread

/**
 * Pairs with a new computer by its six digits or its `otter-pair:` code. Used from the UI thread,
 * and calls back on it, through [main].
 */
class PairingFlow(
    private val context: Context,
    private val ui: Ui,
    private val newClient: () -> WifiClient = { WifiServices.client(context) },
    private val main: Executor = mainThread(),
) {
    interface Ui {
        fun pairingChanged()

        /** Several computers show a code; call [submit] again with the picked one. */
        fun chooseComputer(code: String, computers: List<HostDiscovery.Computer>)

        /** No computer answered; call [submit] again with its address. */
        fun askAddress(code: String)

        fun paired(host: SavedHost)
    }

    enum class Stage {
        IDLE,
        SEARCHING,
        ASKING,
    }

    var stage = Stage.IDLE
        private set

    @get:StringRes
    var problem: Int? = null
        private set

    val found: Boolean
        get() = computers.choice != null

    private val computers = PairingTargets()
    private var discovery: AutoCloseable? = null
    private var probe: OtdcProber? = null
    private var client: WifiClient? = null

    /** Hears computers on the network while the boxes are on screen. */
    fun browse(on: Boolean) {
        if (on == (discovery != null)) return
        if (on) {
            var current: AutoCloseable? = null
            current =
                HostDiscovery(context).browse { host ->
                    main.execute { if (discovery != null && discovery === current) heard(host) }
                }
            discovery = current
        } else {
            discovery?.close()
            discovery = null
            computers.clear()
        }
    }

    fun submit(
        code: String,
        picked: HostDiscovery.Computer? = null,
        address: List<WifiContract.Endpoint>? = null,
    ) {
        if (stage != Stage.IDLE) return
        // Ask once more right now: a computer may have opened its code a moment ago.
        val current = OtdcProber(scheduleMs = listOf(0, 200), listenAfterLastMs = 350)
        probe = current
        update(Stage.SEARCHING, null)
        thread(name = "OtterPairProbe", isDaemon = true) {
            runCatching {
                current.run { reply, source ->
                    val address = source.hostAddress ?: return@run
                    val endpoint = WifiContract.Endpoint(address, reply.tcpPort)
                    val host =
                        HostDiscovery.Computer(reply.hostHint, reply.label, endpoint, reply.pairingOpen)
                    main.execute { if (probe === current) heard(host) }
                }
            }
            main.execute {
                if (probe !== current) return@execute
                probe = null
                pair(code, picked, address)
            }
        }
    }

    private fun pair(
        code: String,
        picked: HostDiscovery.Computer?,
        address: List<WifiContract.Endpoint>?,
    ) {
        val matches = address?.let(computers::matching)
        val open = computers.rows.filter { it.pairingOpen }.ifEmpty { computers.rows }
        val host =
            when {
                matches != null -> matches.singleOrNull()
                else -> picked ?: computers.choice ?: open.singleOrNull()
            }
        val endpoints = address ?: host?.let(computers::endpoints)
        when {
            matches != null && matches.size > 1 -> {
                update(Stage.IDLE, null)
                ui.chooseComputer(code, matches)
            }
            endpoints != null ->
                run {
                    val label = host?.label ?: endpoints.first().host
                    it.pairWithCode(endpoints, host?.hint, code, WifiServices.tabletLabel(), label)
                }
            open.isNotEmpty() -> {
                update(Stage.IDLE, null)
                ui.chooseComputer(code, open)
            }
            else -> {
                update(Stage.IDLE, null)
                ui.askAddress(code)
            }
        }
    }

    /** The QR code, or the same text copied on the computer. */
    fun submitInvitation(text: String) {
        if (stage != Stage.IDLE) return
        val invitation =
            try {
                WifiContract.parseInvitation(text, System.currentTimeMillis() / 1000)
            } catch (e: WifiContract.ContractException) {
                val expired = e.code == "expired_invitation"
                show(if (expired) R.string.wifi_error_expired else R.string.wifi_invalid_code)
                return
            }
        run { it.pair(invitation, WifiServices.tabletLabel()) }
    }

    private fun run(operation: (WifiClient) -> SavedHost) {
        val current = newClient()
        client = current
        update(Stage.ASKING, null)
        thread(name = "OtterWifiPairing", isDaemon = true) {
            val outcome = runCatching { operation(current) }
            main.execute {
                if (client !== current) return@execute
                client = null
                outcome
                    .onSuccess { host ->
                        Diagnostics.info(TAG, "Paired with ${host.label}")
                        stage = Stage.IDLE
                        ui.paired(host)
                    }
                    .onFailure { error ->
                        val kind = (error as? WifiFailure)?.kind ?: WifiFailure.Kind.UNREACHABLE
                        Diagnostics.warn(TAG, "Pairing failed: $kind")
                        update(Stage.IDLE, kind.pairingMessage())
                    }
            }
        }
    }

    fun show(@StringRes problem: Int?) = update(stage, problem)

    fun cancel() {
        if (stage == Stage.IDLE && problem == null) return
        probe?.cancel()
        probe = null
        client?.cancel()
        client = null
        update(Stage.IDLE, null)
    }

    private fun heard(host: HostDiscovery.Computer) {
        if (computers.update(host)) ui.pairingChanged()
    }

    private fun update(stage: Stage, @StringRes problem: Int?) {
        this.stage = stage
        this.problem = problem
        ui.pairingChanged()
    }

    private companion object {
        const val TAG = "Otter.Wifi"

        fun mainThread(): Executor {
            val handler = Handler(Looper.getMainLooper())
            return Executor { handler.post(it) }
        }
    }
}
