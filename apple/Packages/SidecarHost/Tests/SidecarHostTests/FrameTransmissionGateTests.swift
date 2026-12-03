import XCTest

@testable import SidecarHost

final class FrameTransmissionGateTests: XCTestCase {
    func testSingleFrameInFlightBackpressureAndCaptureRetry() {
        let gate = FrameTransmissionGate()
        gate.resetForNewSession()

        XCTAssertTrue(gate.canAcceptCaptureFrame())
        let started = gate.beginWrite(now: 100.0)
        XCTAssertEqual(started, 100.0)

        // While a write is in flight, a new capture sample asks for retry without dropping yet;
        // subsequent capture samples while still in flight count as dropped.
        XCTAssertFalse(gate.canAcceptCaptureFrame())
        XCTAssertEqual(gate.framesDropped, 0)
        XCTAssertFalse(gate.canAcceptCaptureFrame())
        XCTAssertEqual(gate.framesDropped, 1)

        // A second concurrent encoded frame write is dropped immediately.
        XCTAssertNil(gate.beginWrite(now: 100.1))
        XCTAssertEqual(gate.framesDropped, 2)

        XCTAssertTrue(gate.recordWriteSuccess(wireBytes: 25_000, startedAt: 100.0, now: 100.01))
        XCTAssertTrue(gate.finishWrite())
        XCTAssertFalse(gate.finishWrite())
    }

    func testPollDetectsStalledWriteAndReportsRollingWindow() {
        let gate = FrameTransmissionGate()
        gate.resetForNewSession()
        gate.startStreamingClock(now: 10.0)

        if case .waitingForFirstFrame(let timedOut) = gate.poll(
            firstFrameDeadline: 20.0, announcedStreaming: false, now: 15.0)
        {
            XCTAssertFalse(timedOut)
        } else {
            XCTFail("Expected waitingForFirstFrame")
        }

        let start = gate.beginWrite(now: 15.0)!
        _ = gate.recordWriteSuccess(wireBytes: 100_000, startedAt: start, now: 15.005)
        _ = gate.finishWrite()

        if case .report(let report) = gate.poll(
            firstFrameDeadline: 20.0, announcedStreaming: false, now: 16.0)
        {
            XCTAssertEqual(report.sent, 1)
            XCTAssertGreaterThan(report.transferMbps, 0)
        } else {
            XCTFail("Expected initial streaming report")
        }

        _ = gate.beginWrite(now: 20.0)
        if case .stalled = gate.poll(firstFrameDeadline: 20.0, announcedStreaming: true, now: 31.0) {
            // Expected stall after > 10s write
        } else {
            XCTFail("Expected stalled outcome")
        }
    }
}
