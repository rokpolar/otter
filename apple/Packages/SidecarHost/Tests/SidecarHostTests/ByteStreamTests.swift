import Darwin
import Foundation
import Network
import XCTest

@testable import SidecarHost

/// Runs the same loopback checks against both adapters: CFStream sockets (ADB, and AOA's file
/// descriptor uses the same class) and Network.framework (Wi-Fi).
final class ByteStreamTests: XCTestCase {
    private typealias Connect = (_ port: UInt16) throws -> any ByteStream

    private let adapters: [(name: String, connect: Connect)] = [
        ("foundation", { try LoopbackPeer.foundationStream(port: $0) }),
        (
            "network",
            {
                try NetworkByteStream.connect(
                    to: .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: $0)!),
                    deadline: now() + 5)
            }
        ),
    ]

    func testPacketsRoundTrip() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            let stream = try connect(peer.port)
            defer { stream.close() }
            let remote = try peer.accept()
            defer { Darwin.close(remote) }

            try writePacket(type: .touch, body: Data([1, 2, 3]), to: stream, progressTimeout: 5)
            XCTAssertEqual(LoopbackPeer.receive(remote, count: 8), [4, 0, 0, 0, 4, 1, 2, 3], name)

            LoopbackPeer.send(remote, [2, 0, 0, 0, 0x11, 9])
            let (type, body) = try readPacket(from: stream, deadline: now() + 5)
            XCTAssertEqual(type, .gesture, name)
            XCTAssertEqual(body, Data([9]), name)
            XCTAssertFalse(stream.isFinished, name)
        }
    }

    /// A packet split across TCP segments is reassembled, and a read never returns more than asked.
    func testPartialReadsAreReassembled() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            let stream = try connect(peer.port)
            defer { stream.close() }
            let remote = try peer.accept()
            defer { Darwin.close(remote) }

            DispatchQueue.global().async {
                LoopbackPeer.send(remote, [3, 0])
                Thread.sleep(forTimeInterval: 0.05)
                LoopbackPeer.send(remote, [0, 0, 0x04])
                Thread.sleep(forTimeInterval: 0.05)
                LoopbackPeer.send(remote, [7, 8, 0xAA, 0xBB, 0xCC])
            }
            let (type, body) = try readPacket(from: stream, deadline: now() + 5)
            XCTAssertEqual(type, .touch, name)
            XCTAssertEqual(body, Data([7, 8]), name)
            let chunk = try stream.read(maxLength: 2, deadline: now() + 5, isCancelled: { false })
            XCTAssertEqual(chunk, Data([0xAA, 0xBB]), name)
            XCTAssertEqual(try stream.readExact(count: 1, deadline: now() + 5), Data([0xCC]), name)
        }
    }

    func testPeerCloseIsEndOfStream() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            let stream = try connect(peer.port)
            defer { stream.close() }
            let remote = try peer.accept()
            LoopbackPeer.send(remote, [5])
            Darwin.close(remote)

            XCTAssertEqual(try stream.read(maxLength: 8, deadline: now() + 5, isCancelled: { false }), Data([5]), name)
            XCTAssertEqual(try stream.read(maxLength: 8, deadline: now() + 5, isCancelled: { false }), Data(), name)
            XCTAssertTrue(stream.isFinished, name)
            XCTAssertThrowsError(try readPacket(from: stream, deadline: now() + 5), name) {
                XCTAssertEqual($0 as? ProtocolError, .invalidPacket, name)
            }
        }
    }

    /// A timed-out or cancelled read consumes nothing: the bytes that arrive later still come out.
    func testDeadlineAndCancellationLoseNoData() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            let stream = try connect(peer.port)
            defer { stream.close() }
            let remote = try peer.accept()
            defer { Darwin.close(remote) }

            var started = now()
            XCTAssertThrowsError(
                try stream.read(maxLength: 4, deadline: now() + 0.1, isCancelled: { false }), name
            ) { XCTAssertEqual($0 as? ByteStreamError, .timedOut, name) }
            XCTAssertLessThan(now() - started, 2, name)

            started = now()
            XCTAssertThrowsError(
                try stream.read(maxLength: 4, deadline: nil, isCancelled: { now() - started > 0.05 }), name
            ) { XCTAssertTrue($0 is CancellationError, name) }
            XCTAssertLessThan(now() - started, 2, name)

            LoopbackPeer.send(remote, [1, 2, 3])
            XCTAssertEqual(try stream.readExact(count: 3, deadline: now() + 5), Data([1, 2, 3]), name)
        }
    }

    /// `close()` from another thread ends a read that has no deadline and no cancellation check.
    func testCloseWakesABlockedRead() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            let stream = try connect(peer.port)
            let remote = try peer.accept()
            defer { Darwin.close(remote) }

            let done = DispatchSemaphore(value: 0)
            var outcome: Error?
            DispatchQueue.global().async {
                do { _ = try stream.read(maxLength: 4, deadline: nil, isCancelled: { false }) } catch {
                    outcome = error
                }
                done.signal()
            }
            Thread.sleep(forTimeInterval: 0.1)
            let closedAt = now()
            stream.close()
            XCTAssertEqual(done.wait(timeout: .now() + 2), .success, name)
            XCTAssertLessThan(now() - closedAt, 1, name)
            XCTAssertEqual(outcome as? ByteStreamError, .closed, name)
            XCTAssertTrue(stream.isFinished, name)
            stream.close()  // a second close is harmless
        }
    }

    /// A peer that stops reading fills the buffers; the next write then waits out its deadline
    /// instead of blocking forever, and a closed stream is freed.
    func testStalledPeerTimesOutWritesAndTheStreamIsFreed() throws {
        for (name, connect) in adapters {
            let peer = try LoopbackPeer()
            weak var released: AnyObject?
            let remote: Int32
            do {
                let stream = try connect(peer.port)
                released = stream
                remote = try peer.accept()
                let chunk = Data(count: 256 * 1024)
                var timedOut = false
                for _ in 0..<1024 where !timedOut {
                    do {
                        try stream.writeAll(chunk, progressTimeout: 0.2)
                    } catch ByteStreamError.timedOut {
                        timedOut = true
                    }
                }
                XCTAssertTrue(timedOut, "\(name): writes never stalled")
                stream.close()
                XCTAssertThrowsError(try stream.write(chunk, deadline: nil, isCancelled: { false }), name) {
                    XCTAssertEqual($0 as? ByteStreamError, .closed, name)
                }
            }
            defer { Darwin.close(remote) }
            let deadline = now() + 2
            while released != nil && now() < deadline { Thread.sleep(forTimeInterval: 0.01) }
            XCTAssertNil(released, "\(name): stream leaked after close")
        }
    }

    private func networkPair() throws -> (stream: NetworkByteStream, remote: Int32) {
        let peer = try LoopbackPeer()
        let stream = try NetworkByteStream.connect(
            to: .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: peer.port)!), deadline: now() + 5)
        let remote = try peer.accept()
        addTeardownBlock {
            stream.close()
            Darwin.close(remote)
        }
        return (stream, remote)
    }

    private func waitForInput(_ stream: NetworkByteStream) -> Bool {
        let deadline = now() + 5
        while !stream.hasPendingInput, now() < deadline { Thread.sleep(forTimeInterval: 0.005) }
        return stream.hasPendingInput
    }

    /// Reading ahead goes on after a read: what comes next is noticed without another read, and is
    /// not lost when reading ahead is turned off.
    func testNetworkReadAheadNoticesEveryLaterInput() throws {
        let (stream, remote) = try networkPair()
        stream.readsAhead = true
        XCTAssertFalse(stream.hasPendingInput, "asking never waits for the peer")
        for value: UInt8 in 1...3 {
            LoopbackPeer.send(remote, [value, 9])
            XCTAssertTrue(waitForInput(stream))
            if value == 3 { stream.readsAhead = false }
            XCTAssertEqual(try stream.readExact(count: 2, deadline: now() + 5), Data([value, 9]))
            XCTAssertFalse(stream.hasPendingInput)
        }
        LoopbackPeer.send(remote, [4])
        XCTAssertEqual(try stream.readExact(count: 1, deadline: now() + 5), Data([4]))
    }

    /// A partly filled inbox takes only what still fits, also after a read has made a little room.
    func testNetworkReadAheadNeverBuffersMoreThanItsLimit() throws {
        let (stream, remote) = try networkPair()
        let limit = NetworkByteStream.readAheadLimit
        let bytes = (0..<limit * 3).map { UInt8(truncatingIfNeeded: $0 &* 31 ^ $0 >> 8) }
        /// Waits for `count` buffered bytes, then gives any excess time to arrive.
        func expectBuffered(_ count: Int, line: UInt = #line) {
            let deadline = now() + 5
            while stream.bufferedByteCount < count, now() < deadline { Thread.sleep(forTimeInterval: 0.002) }
            Thread.sleep(forTimeInterval: 0.1)
            XCTAssertEqual(stream.bufferedByteCount, count, line: line)
        }
        stream.readsAhead = true
        LoopbackPeer.send(remote, Array(bytes[..<(limit - 1)]))
        expectBuffered(limit - 1)
        let sent = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
            LoopbackPeer.send(remote, Array(bytes[(limit - 1)...]))
            sent.signal()
        }
        expectBuffered(limit)
        var received = Data()
        for count in [1, 1000] {
            received += try stream.readExact(count: count, deadline: now() + 5)
            expectBuffered(limit)
        }
        received += try stream.readExact(count: bytes.count - received.count, deadline: now() + 5)
        XCTAssertEqual(received, Data(bytes))
        XCTAssertEqual(sent.wait(timeout: .now() + 5), .success)
    }

    /// More than the read-ahead limit: the rest waits in the socket, and every byte then arrives in
    /// order, followed by the end of the stream.
    func testNetworkReadAheadStopsAtItsLimitAndKeepsTheEnd() throws {
        let (stream, remote) = try networkPair()
        stream.readsAhead = true
        let total = NetworkByteStream.readAheadLimit * 64
        let bytes = (0..<total).map { UInt8(truncatingIfNeeded: $0 &* 31 ^ $0 >> 8) }
        let sent = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
            LoopbackPeer.send(remote, bytes)
            _ = Darwin.shutdown(remote, SHUT_WR)
            sent.signal()
        }
        XCTAssertTrue(waitForInput(stream))
        XCTAssertEqual(sent.wait(timeout: .now() + 0.3), .timedOut, "a peer that isn't read is held back")
        XCTAssertEqual(try stream.readExact(count: total, deadline: now() + 10), Data(bytes))
        XCTAssertEqual(try stream.read(maxLength: 1, deadline: now() + 5, isCancelled: { false }), Data())
        XCTAssertTrue(stream.isFinished)
    }

    func testNetworkConnectToAClosedPortFailsPromptly() throws {
        let port = try LoopbackPeer().port  // the listener closes when the peer is released
        let started = now()
        XCTAssertThrowsError(
            try NetworkByteStream.connect(
                to: .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: port)!),
                deadline: now() + 10))
        XCTAssertLessThan(now() - started, 5)
    }

    func testNetworkBufferLimitSplitsLargeWrites() throws {
        let peer = try LoopbackPeer()
        let stream = NetworkByteStream(
            connection: NWConnection(
                to: .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: peer.port)!), using: .tcp),
            sendBufferLimit: 1000)
        stream.start()
        defer { stream.close() }
        try stream.waitUntilReady(deadline: now() + 5, isCancelled: { false })
        let remote = try peer.accept()
        defer { Darwin.close(remote) }
        XCTAssertEqual(try stream.write(Data(count: 2500), deadline: now() + 5, isCancelled: { false }), 1000)
        try stream.writeAll(Data(repeating: 7, count: 2500), progressTimeout: 5)
        XCTAssertEqual(LoopbackPeer.receive(remote, count: 3500).count, 3500)
    }
}

final class WifiSettingsTests: XCTestCase {
    private func defaults() -> UserDefaults {
        let name = "otter-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    /// Settings from 1.2.0 have none of the new keys: sharing stays off, USB video is untouched.
    func testLegacySettingsKeepUsbAndSharingOff() {
        let legacy = defaults()
        legacy.set("aoa", forKey: "transportMode")
        legacy.set("p1280", forKey: "macResolution")
        XCTAssertEqual(WifiSettings.load(from: legacy), WifiSettings(sharingEnabled: false))
        XCTAssertEqual(AppState.loadVideo(for: .aoa, from: legacy).0, .p1280)
        XCTAssertEqual(AppState.loadVideo(for: .wifi, from: legacy).0, .fit1920)
    }

    func testRoundTripAndSeparateWifiVideo() {
        let stored = defaults()
        WifiSettings(sharingEnabled: true).save(to: stored)
        XCTAssertEqual(WifiSettings.load(from: stored), WifiSettings(sharingEnabled: true))
        let (resolution, fps, bitrate) = AppState.loadVideo(for: .wifi, from: stored)
        XCTAssertEqual(resolution, .fit1920)
        XCTAssertEqual(fps, .fps30)
        XCTAssertEqual(bitrate, .mbps8)
        stored.set("fps60", forKey: WifiSettings.Keys.fps)
        XCTAssertEqual(AppState.loadVideo(for: .wifi, from: stored).1, .fps60)
        XCTAssertEqual(AppState.loadVideo(for: .adb, from: stored).1, .followTablet)
    }

    func testUnsetWifiBitrateFollowsTheResolution() {
        let stored = defaults()
        for (resolution, bitrate) in [
            ("fit2560", BitrateChoice.followTablet), ("followTablet", .followTablet), ("p1280", .mbps8), ("fit1920", .mbps8),
        ] {
            stored.set(resolution, forKey: WifiSettings.Keys.resolution)
            XCTAssertEqual(AppState.loadVideo(for: .wifi, from: stored).2, bitrate, resolution)
        }
        stored.set("mbps8", forKey: WifiSettings.Keys.bitrate)
        stored.set("fit2560", forKey: WifiSettings.Keys.resolution)
        XCTAssertEqual(AppState.loadVideo(for: .wifi, from: stored).0, .fit2560)
        XCTAssertEqual(AppState.loadVideo(for: .wifi, from: stored).2, .mbps8)
    }

    func testOnlyWifiHasAWriteDeadline() {
        XCTAssertEqual(TransportMode.wifi.writeProgressTimeout, 2)
        XCTAssertNil(TransportMode.adb.writeProgressTimeout)
        XCTAssertNil(TransportMode.aoa.writeProgressTimeout)
        XCTAssertFalse(TransportMode.wifi.isUSB)
        XCTAssertTrue(TransportMode(rawValue: "wifi") == .wifi)
        XCTAssertTrue(TransportMode.wifi.makeTransport(wifi: nil) is IdleTransport)
    }
}

private func now() -> TimeInterval { ProcessInfo.processInfo.systemUptime }

/// A plain BSD listener on 127.0.0.1 that plays the tablet's side of the connection.
private final class LoopbackPeer {
    let port: UInt16
    private let listener: Int32

    init() throws {
        let listener = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        guard listener >= 0 else { throw POSIXError(.EIO) }
        self.listener = listener
        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafeMutablePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(listener, $0, length) == 0 && Darwin.getsockname(listener, $0, &length) == 0
            }
        }
        port = UInt16(bigEndian: address.sin_port)
        guard bound, Darwin.listen(listener, 4) == 0 else { throw POSIXError(.EADDRINUSE) }
    }

    deinit { Darwin.close(listener) }

    func accept() throws -> Int32 {
        var descriptor = pollfd(fd: listener, events: Int16(POLLIN), revents: 0)
        guard poll(&descriptor, 1, 5000) > 0 else { throw POSIXError(.ETIMEDOUT) }
        let fd = Darwin.accept(listener, nil, nil)
        guard fd >= 0 else { throw POSIXError(.EIO) }
        var noSigpipe: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSigpipe, socklen_t(MemoryLayout<Int32>.size))
        return fd
    }

    static func send(_ fd: Int32, _ bytes: [UInt8]) {
        _ = bytes.withUnsafeBytes { Darwin.send(fd, $0.baseAddress, $0.count, 0) }
    }

    static func receive(_ fd: Int32, count: Int) -> [UInt8] {
        var out = [UInt8]()
        var buffer = [UInt8](repeating: 0, count: 65536)
        var descriptor = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        while out.count < count, poll(&descriptor, 1, 5000) > 0 {
            let n = Darwin.recv(fd, &buffer, min(buffer.count, count - out.count), 0)
            if n <= 0 { break }
            out.append(contentsOf: buffer.prefix(n))
        }
        return out
    }

    /// The same CFStream socket pair `AdbTransport` opens.
    static func foundationStream(port: UInt16) throws -> FoundationByteStream {
        var readStream: Unmanaged<CFReadStream>?
        var writeStream: Unmanaged<CFWriteStream>?
        CFStreamCreatePairWithSocketToHost(nil, "127.0.0.1" as CFString, UInt32(port), &readStream, &writeStream)
        guard let input = readStream?.takeRetainedValue() as InputStream?,
            let output = writeStream?.takeRetainedValue() as OutputStream?
        else { throw POSIXError(.EIO) }
        input.open()
        output.open()
        let deadline = now() + 5
        while input.streamStatus != .open || output.streamStatus != .open {
            guard now() < deadline, input.streamStatus != .error else { throw POSIXError(.ECONNREFUSED) }
            Thread.sleep(forTimeInterval: 0.01)
        }
        return FoundationByteStream(input: input, output: output)
    }
}
