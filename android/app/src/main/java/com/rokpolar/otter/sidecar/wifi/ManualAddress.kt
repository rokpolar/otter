package com.rokpolar.otter.sidecar.wifi

import java.net.Inet4Address
import java.net.NetworkInterface

/** The first three octets of an active local IPv4 network: the `/24` a `#<last-octet>` lives in. */
data class Ipv4Prefix(val a: Int, val b: Int, val c: Int) {
    init {
        require(listOf(a, b, c).all { it in 0..255 })
    }

    fun host(last: Int) = "$a.$b.$c.$last"

    override fun toString() = "$a.$b.$c"
}

/** One IPv4 address of a local interface, as `NetworkInterface` reports it. */
data class LocalIpv4(val interfaceName: String, val address: ByteArray, val prefixLength: Int) {
    override fun equals(other: Any?) =
        other is LocalIpv4 &&
            interfaceName == other.interfaceName &&
            address.contentEquals(other.address) &&
            prefixLength == other.prefixLength

    override fun hashCode() = interfaceName.hashCode() * 31 + address.contentHashCode()
}

/**
 * The tablet's active local `/24` prefixes: private IPv4 addresses on Wi-Fi, Ethernet or a
 * hotspot it serves. VPN tunnels and cellular interfaces are skipped, the same way the hosts skip
 * them. A wider subnet (a `/16` office LAN) contributes the `/24` around the tablet's address.
 */
object LocalPrefixes {
    private val SKIPPED = listOf("tun", "ppp", "ipsec", "rmnet", "ccmni", "v4-", "dummy", "clat", "lo")
    const val MAX_PREFIXES = 4

    fun current(): List<Ipv4Prefix> = of(interfaces())

    fun interfaces(): List<LocalIpv4> =
        runCatching {
                NetworkInterface.getNetworkInterfaces()?.toList().orEmpty().flatMap { nic ->
                    if (!nic.isUp || nic.isLoopback || nic.isVirtual) return@flatMap emptyList()
                    nic.interfaceAddresses.mapNotNull { entry ->
                        (entry.address as? Inet4Address)?.let {
                            LocalIpv4(nic.name, it.address, entry.networkPrefixLength.toInt())
                        }
                    }
                }
            }
            .getOrDefault(emptyList())

    fun of(addresses: List<LocalIpv4>): List<Ipv4Prefix> =
        addresses
            .filter { entry -> SKIPPED.none { entry.interfaceName.startsWith(it) } }
            .map { it.address.map { b -> b.toInt() and 0xFF } }
            .filter { it.size == 4 && isPrivate(it) }
            .map { Ipv4Prefix(it[0], it[1], it[2]) }
            .distinct()
            .take(MAX_PREFIXES)

    /** The tablet's own addresses, which a scan skips. */
    fun ownAddresses(addresses: List<LocalIpv4> = interfaces()): Set<String> =
        addresses.map { it.address.joinToString(".") { b -> (b.toInt() and 0xFF).toString() } }.toSet()

    /** RFC 1918 only: link-local and carrier-grade NAT (overlay VPNs) are not a LAN to search. */
    private fun isPrivate(o: List<Int>) =
        o[0] == 10 || (o[0] == 172 && o[1] in 16..31) || (o[0] == 192 && o[1] == 168)
}

/**
 * What the user typed to reach a saved computer: `#123` (the last octet the computer shows, tried
 * on every active local `/24`), a full IPv4 address, `IPv4:port`, an IPv6 address or
 * `[IPv6]:port`. Names are refused, as in the endpoint grammar, so nothing is looked up in DNS.
 * The result is only where to dial: the saved pin still decides who answers.
 */
object ManualAddress {
    fun pairingCode(text: String): String? =
        text.filterNot { it.isWhitespace() || it == '-' }.takeIf { it.length == 6 && it.all { digit -> digit in '0'..'9' } }

    enum class Problem {
        EMPTY,
        NO_LOCAL_NETWORK,
        INVALID,
    }

    sealed interface Result {
        data class Endpoints(val endpoints: List<WifiContract.Endpoint>) : Result

        data class Invalid(val problem: Problem) : Result
    }

    private val SHORTHAND = Regex("""#\s*(\d{1,3})(?::(\d{1,5}))?""")

    fun parse(
        text: String,
        prefixes: List<Ipv4Prefix>,
        defaultPort: Int = WifiContract.PREFERRED_TCP_PORT,
    ): Result {
        val input = text.trim()
        if (input.isEmpty()) return Result.Invalid(Problem.EMPTY)
        SHORTHAND.matchEntire(input)?.let { match ->
            val last = match.groupValues[1].toInt()
            val port = match.groupValues[2].ifEmpty { defaultPort.toString() }.toInt()
            if (last !in 1..254 || port !in 1..65535) return Result.Invalid(Problem.INVALID)
            if (prefixes.isEmpty()) return Result.Invalid(Problem.NO_LOCAL_NETWORK)
            return endpoints(prefixes.take(WifiContract.MAX_ENDPOINTS).map { "${it.host(last)}:$port" })
        }
        val candidate =
            when {
                input.startsWith("[") -> input
                input.count { it == ':' } >= 2 -> "[$input]:$defaultPort" // bare IPv6
                ':' in input -> input
                else -> "$input:$defaultPort"
            }
        return endpoints(listOf(candidate))
    }

    private fun endpoints(texts: List<String>): Result =
        try {
            val parsed = texts.map(WifiContract::parseEndpoint)
            if (parsed.any { it.port == 0 }) Result.Invalid(Problem.INVALID) else Result.Endpoints(parsed)
        } catch (_: WifiContract.ContractException) {
            Result.Invalid(Problem.INVALID)
        }
}
