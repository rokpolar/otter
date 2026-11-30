package com.rokpolar.myapp.sidecar

import android.util.Log
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicBoolean

class StreamServer(
    private val port: Int = 27183,
    private val onClientConnected: (InputStream, OutputStream) -> Unit,
    private val onDisconnected: () -> Unit,
) {
    @Volatile private var serverSocket: ServerSocket? = null
    @Volatile private var clientSocket: Socket? = null
    private val running = AtomicBoolean(false)
    private var thread: Thread? = null

    fun start() {
        if (!running.compareAndSet(false, true)) return
        thread =
            Thread {
                while (running.get()) {
                    try {
                        val server = ServerSocket()
                        serverSocket = server
                        server.reuseAddress = true
                        server.bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"), port))
                        Log.i(TAG, "Listening on port $port")
                        acceptClients(server)
                    } catch (e: Exception) {
                        if (running.get()) Log.w(TAG, "Server error: ${e.message}")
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
            }
                .also {
                    it.name = "SubMonitorStreamServer"
                    it.start()
                }
    }

    private fun acceptClients(server: ServerSocket) {
        while (running.get()) {
            val socket = server.accept()
            clientSocket = socket
            try {
                if (!running.get()) return
                if (!socket.inetAddress.isLoopbackAddress) continue
                socket.tcpNoDelay = true
                onClientConnected(socket.getInputStream(), socket.getOutputStream())
            } catch (e: Exception) {
                if (running.get()) Log.w(TAG, "Client disconnected: ${e.message}")
            } finally {
                socket.closeQuietly()
                clientSocket = null
                onDisconnected()
            }
            // Keep the listening socket open for immediate mode changes.
        }
    }

    fun stop() {
        running.set(false)
        clientSocket?.closeQuietly()
        serverSocket?.closeQuietly()
        // Closing sockets wakes I/O without interrupting decoder cleanup.
    }

    fun awaitStopped(): Boolean {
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
        private const val TAG = "SubMonitor.StreamServer"
    }
}
