import XCTest

@testable import SidecarHost

final class TransportHelloTimeoutTests: XCTestCase {
    /// Over AOA the user may still be answering Android's app chooser; giving up early forces a
    /// slow close-and-reopen of the accessory. ADB keeps the short wait for a stuck peer.
    func testAoaWaitsThroughTheTabletPromptAndAdbStaysShort() {
        XCTAssertGreaterThanOrEqual(TransportMode.aoa.helloTimeout, 30)
        XCTAssertEqual(TransportMode.adb.helloTimeout, 6)
    }

    func testLateHelloIsReadWithinTheWaitAndTimesOutAfterIt() throws {
        // A peer that answers only after a delay: the reader must keep waiting, not time out.
        // length 15, HELLO, version 1, 1920 x 1200, 240 dpi (little-endian)
        let wire = Data([15, 0, 0, 0, 1, 1, 0, 0x80, 7, 0, 0, 0xB0, 4, 0, 0, 240, 0, 0, 0])
        let read = try readHello(from: DelayedInput(wire, delay: 0.3), timeout: 1, isStopped: { false })
        XCTAssertEqual(read.width, 1920)
        XCTAssertThrowsError(
            try readHello(from: DelayedInput(wire, delay: 0.3), timeout: 0.1, isStopped: { false }))
    }
}

private final class DelayedInput: InputStream {
    private var bytes: [UInt8]
    private let readyAt: TimeInterval

    init(_ data: Data, delay: TimeInterval) {
        bytes = Array(data)
        readyAt = ProcessInfo.processInfo.systemUptime + delay
        super.init(data: Data())
    }

    override func open() {}
    override func close() {}
    override var streamStatus: Stream.Status { .open }
    override var hasBytesAvailable: Bool {
        !bytes.isEmpty && ProcessInfo.processInfo.systemUptime >= readyAt
    }
    override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength: Int) -> Int {
        let count = min(bytes.count, maxLength)
        for index in 0..<count { buffer[index] = bytes[index] }
        bytes.removeFirst(count)
        return count
    }
}
