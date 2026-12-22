import Foundation
import XCTest

@testable import SidecarHost

final class ProtocolCancellationTests: XCTestCase {
    private final class StalledInput: InputStream {
        override func property(forKey key: Stream.PropertyKey) -> Any? { nil }
        var prefix: [UInt8]
        init(_ prefix: [UInt8]) {
            self.prefix = prefix
            super.init(data: Data())
        }
        override var streamStatus: Stream.Status { .open }
        override var hasBytesAvailable: Bool { !prefix.isEmpty }
        override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength: Int) -> Int {
            XCTAssertFalse(prefix.isEmpty, "Must not enter a blocking read without data")
            let count = min(prefix.count, maxLength)
            for index in 0..<count { buffer[index] = prefix[index] }
            prefix.removeFirst(count)
            return count
        }
    }

    func testCancellationWhileIdleOrMidPacket() {
        for prefix: [UInt8] in [[], [11, 0], [11, 0, 0, 0, 4]] {
            let stream = StalledInput(prefix)
            let deadline = ProcessInfo.processInfo.systemUptime + 0.02
            XCTAssertThrowsError(
                try readPacket(
                    from: stream,
                    isCancelled: {
                        ProcessInfo.processInfo.systemUptime >= deadline
                    })
            ) { XCTAssertTrue($0 is CancellationError) }
        }
    }

    func testCompletePacketStillReads() throws {
        let stream = InputStream(data: Data([2, 0, 0, 0, 4, 7]))
        stream.open()
        defer { stream.close() }
        let (type, body) = try readPacket(from: stream, isCancelled: { false })
        XCTAssertEqual(type, .touch)
        XCTAssertEqual(body, Data([7]))
    }

    func testUnknownPacketTypeIsSkipped() throws {
        // An optional packet from a newer peer (type 0x7F) precedes a TOUCH packet.
        let stream = InputStream(data: Data([3, 0, 0, 0, 0x7F, 1, 2, 2, 0, 0, 0, 4, 9]))
        stream.open()
        defer { stream.close() }
        let (type, body) = try readPacket(from: stream, isCancelled: { false })
        XCTAssertEqual(type, .touch)
        XCTAssertEqual(body, Data([9]))
    }
}

final class HelloDeadlineTests: XCTestCase {
    private final class SilentInput: InputStream {
        override func property(forKey key: Stream.PropertyKey) -> Any? { nil }
        var prefix: [UInt8]
        init(_ prefix: [UInt8]) {
            self.prefix = prefix
            super.init(data: Data())
        }
        override var streamStatus: Stream.Status { .open }
        override var hasBytesAvailable: Bool { !prefix.isEmpty }
        override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength: Int) -> Int {
            let count = min(prefix.count, maxLength)
            for index in 0..<count { buffer[index] = prefix[index] }
            prefix.removeFirst(count)
            return count
        }
    }

    func testSilentOrStalledTabletTimesOut() {
        // Nothing at all, then a partial length header, then a header with half a body.
        for prefix: [UInt8] in [[], [17, 0], [17, 0, 0, 0, 1, 1, 0]] {
            let timeout = HelloTimeout(firstByte: 0.05, rest: 0.05)
            XCTAssertThrowsError(
                try readHello(from: SilentInput(prefix), timeout: timeout, isStopped: { false })
            ) {
                XCTAssertEqual($0 as? ProtocolError, .helloTimedOut, "\(prefix)")
            }
        }
    }

    func testUserStopIsNotATimeout() {
        let timeout = HelloTimeout(firstByte: 5, rest: 5)
        XCTAssertThrowsError(
            try readHello(from: SilentInput([]), timeout: timeout, isStopped: { true })
        ) {
            XCTAssertTrue($0 is CancellationError)
        }
    }
}
