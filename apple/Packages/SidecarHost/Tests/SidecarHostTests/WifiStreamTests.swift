import CoreGraphics
import Foundation
import XCTest

@testable import SidecarHost

final class WifiStreamTests: XCTestCase {
    func testNegotiationCadenceExactRoundTripAndTimeout() throws {
        let old = WifiHealth(features: 0, now: 0)
        XCTAssertEqual(old.tick(now: 9), .idle)
        XCTAssertNil(old.echo(Data(count: 12)))
        let health = WifiHealth(features: 1, now: 0)
        XCTAssertEqual(health.tick(now: 1.99), .idle)
        guard case .ping(let nonce) = health.tick(now: 2) else { return XCTFail() }
        XCTAssertEqual(health.echo(nonce + Data([1])), nonce)
        XCTAssertNil(health.reply(Data(count: 12), now: 2.1))
        XCTAssertEqual(health.reply(nonce, now: 2.125), 125)
        XCTAssertNil(health.reply(nonce, now: 5))
        XCTAssertEqual(health.tick(now: 8.125), .lost)
    }

    func testOnlyPersistentPressureSuggestsLowerQuality() {
        let health = WifiHealth(features: 2)
        let clear = FrameTransmissionGate.WindowReport(elapsed: 2, captured: 60, sent: 60, skipped: 0,
            avgWriteMs: 10, maxWriteMs: 20, measuredFps: 30, transferMbps: 8)
        health.queued(seconds: 0.5)
        XCTAssertFalse(health.congested(clear))
        XCTAssertFalse(health.congested(clear))
        for i in 1...3 {
            var report = Data(count: 24)
            report[20] = 8
            health.report(report)
            XCTAssertEqual(health.congested(clear), i == 3)
        }
    }

    func testSleepSuppressesRebindAndWakeRearmsIt() {
        var state = WifiRecovery()
        let lan = [LocalInterface(name: "test", address: [192, 168, 0, 1], prefixLength: 24)]
        state.sleep()
        XCTAssertFalse(state.changed(lan))
        state.wake()
        XCTAssertTrue(state.changed(lan))
        XCTAssertFalse(state.changed(lan))
        XCTAssertTrue(state.changed([]))
    }

    private final class Wire: ByteStream {
        let entered = DispatchSemaphore(value: 0)
        let resume = DispatchSemaphore(value: 0)
        var bytes = Data()
        var isFinished = false
        var onClose: () -> Void = {}
        func close() {
            isFinished = true
            onClose()
        }
        func read(maxLength: Int, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Data { Data() }
        func write(_ data: Data, deadline: TimeInterval?, isCancelled: () -> Bool) throws -> Int {
            if bytes.count == 1 {
                entered.signal()
                let remaining = (deadline ?? 0) - ProcessInfo.processInfo.systemUptime
                guard resume.wait(timeout: .now() + remaining) == .success else { throw ByteStreamError.timedOut }
            }
            bytes.append(data.first!)
            return 1
        }
    }

    func testHeartbeatLossClosesWithoutWaitingForBlockedWriter() {
        let wire = Wire()
        let writer = WifiWriter(output: wire, gate: FrameTransmissionGate(), features: 1)
        let now = ProcessInfo.processInfo.systemUptime
        writer.heartbeat(now: now + 2)
        XCTAssertEqual(wire.entered.wait(timeout: .now() + 1), .success)
        writer.heartbeat(now: now + 6)
        XCTAssertTrue(wire.isFinished)
        wire.resume.signal()
        writer.finish()
    }

    func testBlockedFrameOnePendingConcurrentPongAndIDRRecovery() throws {
        let wire = Wire()
        let gate = FrameTransmissionGate()
        let writer = WifiWriter(output: wire, gate: gate, features: 1)
        var requests = 0
        func frame(_ n: UInt8, idr: Bool = false) {
            writer.frame(Data([3, n]), idr: idr, config: idr ? Data([n]) : nil, caps: Data([0]),
                force: { requests += 1 }, retry: {})
        }
        frame(1, idr: true)
        XCTAssertEqual(wire.entered.wait(timeout: .now() + 1), .success)
        XCTAssertFalse(gate.canAcceptCaptureFrame())
        frame(2)
        frame(3)
        XCTAssertEqual(requests, 1)
        let done = expectation(description: "pong")
        DispatchQueue.global().async {
            writer.control(.pong, Data(count: 12))
            done.fulfill()
        }
        wire.resume.signal()
        wait(for: [done], timeout: 3)
        frame(4)
        frame(5, idr: true)
        writer.finish()
        XCTAssertEqual(gate.framesDropped, 2)
        let input = InputStream(data: wire.bytes)
        input.open()
        defer { input.close() }
        let packets = try (0..<8).map { _ in try readPacket(from: input) }
        XCTAssertEqual(packets.map { $0.0 }, [.caps, .config, .frame, .frame, .pong, .caps, .config, .frame])
        XCTAssertEqual(packets[4].1, Data(count: 12))
        XCTAssertEqual(packets[6].1, Data([5]))
        XCTAssertEqual(packets[7].1, Data([5]))
    }

    func testStalledPartialPacketClosesAndReleasesHeldPen() throws {
        let wire = Wire()
        var events: [CGEvent] = []
        let injector = InputInjector(targetDisplayID: CGMainDisplayID()) { events.append($0) }
        injector.handle(try XCTUnwrap(TouchMessage(data: Data([0, 1, 0, 0, 0, 0, 0, 0]))))
        wire.onClose = { injector.cancel() }
        let writer = WifiWriter(output: wire, gate: FrameTransmissionGate(), features: 1)
        let start = ProcessInfo.processInfo.systemUptime
        writer.control(.pong, Data(count: 12))
        writer.control(.pong, Data(count: 12))
        XCTAssertTrue(wire.isFinished)
        XCTAssertEqual(wire.bytes.count, 1)
        XCTAssertGreaterThan(ProcessInfo.processInfo.systemUptime - start, 1.9)
        XCTAssertLessThan(ProcessInfo.processInfo.systemUptime - start, 3.5)
        XCTAssertEqual(events.map { $0.type }, [.mouseMoved, .leftMouseDown, .leftMouseUp, .mouseMoved])
        XCTAssertEqual(events.last?.getIntegerValueField(.mouseEventSubtype), 2)
        XCTAssertEqual(events.last?.getIntegerValueField(.tabletProximityEventEnterProximity), 0)
    }
}
