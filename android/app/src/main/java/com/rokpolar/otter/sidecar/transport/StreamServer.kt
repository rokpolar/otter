package com.rokpolar.otter.sidecar.transport

import com.rokpolar.otter.sidecar.diagnostics.Diagnostics
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicBoolean

class StreamServer(
    private val port: Int = DEFAULT_PORT,
    private val onDisconnected: () -> Unit = {},
) : ClientTransport {
    @Volatile private var serverSocket: ServerSocket? = null
    @Volatile private var clientSocket: Socket? = null
    private val running = AtomicBoolean(false)
    private var thread: Thread? = null

    override val reconnectsOnSessionEnd: Boolean = false

    override fun start(onConnected: (InputStream, OutputStream) -> Thread?): Boolean {
        if (!running.compareAndSet(false, true)) return true
        thread =
            Thread(
                    {
                        while (running.get()) {
                            try {
                                val server = ServerSocket()
                                serverSocket = server
                                server.reuseAddress = true
                                server.bind(
                                    InetSocketAddress(InetAddress.getByName("127.0.0.1"), port)
                                )
                                Diagnostics.info(TAG, "Listening on port $port")
                                acceptClients(server, onConnected)
                            } catch (e: Exception) {
                                if (running.get()) Diagnostics.warn(TAG, "Server error", e)
                            } finally {
                                clientSocket?.closeQuietly()
                                clientSocket = null
                                serverSocket?.closeQuietly()
                                serverSocket = null
                            }
                            if (running.get()) {
                                try {
                                    Thread.sleep(500)
                                } catch (_: InterruptedException) {
                                    break
                                }
                            }
                        }
                    },
                    "OtterStreamServer",
                )
                .also { it.start() }
        return true
    }

    private fun acceptClients(
        server: ServerSocket,
        onConnected: (InputStream, OutputStream) -> Thread?,
    ) {
        while (running.get()) {
            val socket = server.accept()
            clientSocket = socket
            try {
                if (!running.get()) return
                if (!socket.inetAddress.isLoopbackAddress) continue
                socket.tcpNoDelay = true
                Diagnostics.info(TAG, "Computer connected over ADB")
                onConnected(socket.getInputStream(), socket.getOutputStream())?.join()
            } catch (e: Exception) {
                if (running.get()) Diagnostics.warn(TAG, "Computer disconnected", e)
            } finally {
                socket.closeQuietly()
                clientSocket = null
                onDisconnected()
            }
            // Keep the listening socket open for immediate mode changes.
        }
    }

    override fun stop() {
        running.set(false)
        clientSocket?.closeQuietly()
        serverSocket?.closeQuietly()
    }

    override fun awaitStopped(): Boolean {
        thread?.join(3000)
        return thread?.isAlive != true
    }

    private fun Socket.closeQuietly() {
        try {
            close()
        } catch (_: Exception) {}
    }

    private fun ServerSocket.closeQuietly() {
        try {
            close()
        } catch (_: Exception) {}
    }

    companion object {
        const val DEFAULT_PORT = 27183
        const val TAG = "Otter.StreamServer"
    }
}
