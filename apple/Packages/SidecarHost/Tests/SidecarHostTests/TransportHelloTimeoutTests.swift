import XCTest

@testable import SidecarHost

final class TransportHelloTimeoutTests: XCTestCase {
    // length 15, HELLO, version 1, 1920 x 1200, 240 dpi (little-endian)
    private let hello = Data([15, 0, 0, 0, 1, 1, 0, 0x80, 7, 0, 0, 0xB0, 4, 0, 0, 240, 0, 0, 0])

    /// Over AOA the user may still be answering Android's app chooser; giving up early forces a
    /// slow close-and-reopen of the accessory. ADB keeps the short wait for a stuck peer. Once
    /// HELLO starts, both give it a short time to finish.
    func testEachTransportUsesItsHelloWait() {
        XCTAssertEqual(TransportMode.aoa.helloTimeout, HelloTimeout(firstByte: 60, rest: 5))
        XCTAssertEqual(TransportMode.adb.helloTimeout, HelloTimeout(firstByte: 6, rest: 5))
    }

    func testLateHelloIsReadWithinTheFirstByteWait() throws {
        let input = ScriptedInput(hello, firstByteDelay: 0.2)
        let read = try readHello(
            from: input, timeout: HelloTimeout(firstByte: 30, rest: 30), isStopped: { false })
        XCTAssertEqual(read.width, 1920)
        XCTAssertEqual(read.height, 1200)
    }

    func testSilentPeerTimesOutAfterTheFirstByteWait() {
        let input = ScriptedInput(hello, firstByteDelay: 3600)
        assertHelloTimedOut(
            try readHello(
                from: input, timeout: HelloTimeout(firstByte: 0.1, rest: 30), isStopped: { false }))
    }

    /// A HELLO that starts and then stalls is cut off by the short wait, not the long one.
    func testStalledHelloTimesOutAfterTheShortWait() {
        let input = ScriptedInput(hello, firstByteDelay: 0, stallAfter: 6)
        let start = ProcessInfo.processInfo.systemUptime
        assertHelloTimedOut(
            try readHello(
                from: input, timeout: HelloTimeout(firstByte: 3600, rest: 0.1), isStopped: { false }
            ))
        XCTAssertLessThan(ProcessInfo.processInfo.systemUptime - start, 30)
    }

    func testStopEndsTheWaitWithoutATimeout() {
        let input = ScriptedInput(hello, firstByteDelay: 3600)
        XCTAssertThrowsError(
            try readHello(
                from: input, timeout: HelloTimeout(firstByte: 3600, rest: 3600), isStopped: { true }
            )
        ) { error in
            XCTAssertTrue(error is CancellationError, "\(error)")
        }
    }

    func testClosedStreamEndsTheWaitAtOnce() {
        let input = ScriptedInput(hello, firstByteDelay: 3600, status: .atEnd)
        XCTAssertThrowsError(
            try readHello(
                from: input, timeout: HelloTimeout(firstByte: 3600, rest: 3600),
                isStopped: { false }))
    }

    private func assertHelloTimedOut(
        _ expression: @autoclosure () throws -> HelloMessage, file: StaticString = #filePath,
        line: UInt = #line
    ) {
        XCTAssertThrowsError(try expression(), file: file, line: line) { error in
            guard case ProtocolError.helloTimedOut = error else {
                return XCTFail("expected helloTimedOut, got \(error)", file: file, line: line)
            }
        }
    }
}

/// Delivers its bytes after `firstByteDelay`, and never delivers those past `stallAfter`.
private final class ScriptedInput: InputStream {
    override func property(forKey key: Stream.PropertyKey) -> Any? { nil }
    private var bytes: [UInt8]
    private var available: Int
    private let readyAt: TimeInterval
    private let status: Stream.Status

    init(
        _ data: Data, firstByteDelay: TimeInterval, stallAfter: Int? = nil,
        status: Stream.Status = .open
    ) {
        bytes = Array(data)
        available = stallAfter ?? data.count
        readyAt = ProcessInfo.processInfo.systemUptime + firstByteDelay
        self.status = status
        super.init(data: Data())
    }

    override func open() {}
    override func close() {}
    override var streamStatus: Stream.Status { status }
    override var streamError: Error? { nil }
    override var hasBytesAvailable: Bool {
        available > 0 && ProcessInfo.processInfo.systemUptime >= readyAt
    }
    override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength: Int) -> Int {
        let count = min(available, maxLength)
        for index in 0..<count { buffer[index] = bytes[index] }
        bytes.removeFirst(count)
        available -= count
        return count
    }
}
