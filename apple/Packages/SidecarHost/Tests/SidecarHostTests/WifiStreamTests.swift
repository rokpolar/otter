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

    private let wifi4 = LocalInterface(name: "en0", address: [192, 168, 1, 10], prefixLength: 24)
    private let wifi6 = LocalInterface(name: "en0", address: [0xFD] + [UInt8](repeating: 0, count: 14) + [1], prefixLength: 64)
    private let ethernet = LocalInterface(name: "en7", address: [10, 0, 0, 5], prefixLength: 24)

    private func local(_ interface: LocalInterface) -> ActiveLocalEndpoint {
        ActiveLocalEndpoint(address: Data(interface.address), interfaceName: interface.name)
    }

    func testUnrelatedInterfaceChangeKeepsActiveSession() {
        let newWifi6 = LocalInterface(name: "en0", address: [0xFD] + [UInt8](repeating: 0, count: 14) + [2], prefixLength: 64)
        let v4 = local(wifi4)
        var state = WifiRecovery(interfaces: [wifi4, wifi6])
        XCTAssertEqual(state.interfaceAction([wifi4, wifi6, ethernet], activeLocal: v4), .refreshDiscovery)
        XCTAssertEqual(state.interfaceAction([wifi4, wifi6], activeLocal: v4), .refreshDiscovery)
        XCTAssertEqual(state.interfaceAction([wifi4, newWifi6], activeLocal: v4), .refreshDiscovery)
        // A session over IPv6 is kept the same way.
        XCTAssertEqual(
            state.interfaceAction([wifi4, newWifi6, ethernet], activeLocal: local(newWifi6)),
            .refreshDiscovery)
    }

    func testLosingActiveAddressRestartsListener() {
        var state = WifiRecovery(interfaces: [wifi4, wifi6, ethernet])
        XCTAssertEqual(
            state.interfaceAction([wifi4, ethernet], activeLocal: local(wifi6)), .restartListener)
        // The same interface with a new address (DHCP) doesn't carry the old connection.
        let renewed = LocalInterface(name: "en0", address: [192, 168, 1, 11], prefixLength: 24)
        XCTAssertEqual(
            state.interfaceAction([renewed, ethernet], activeLocal: local(wifi4)), .restartListener)
        XCTAssertEqual(state.interfaceAction([], activeLocal: local(renewed)), .restartListener)
    }

    private let linkLocal: [UInt8] = [0xFE, 0x80] + [UInt8](repeating: 0, count: 13) + [1]

    func testSameAddressOnAnotherInterfaceIsNotTheActiveOne() {
        for (address, prefix) in [(linkLocal, 64), (wifi4.address, 24)] {
            let en0 = LocalInterface(name: "en0", address: address, prefixLength: prefix)
            let en7 = LocalInterface(name: "en7", address: address, prefixLength: prefix)
            var state = WifiRecovery(interfaces: [en0])
            XCTAssertEqual(state.interfaceAction([en0, en7], activeLocal: local(en0)), .refreshDiscovery)
            XCTAssertEqual(state.interfaceAction([en0], activeLocal: local(en0)), .refreshDiscovery)
            XCTAssertEqual(state.interfaceAction([en0, en7], activeLocal: local(en0)), .refreshDiscovery)
            XCTAssertEqual(state.interfaceAction([en7], activeLocal: local(en0)), .restartListener)
        }
    }

    func testUnknownInterfaceKeepsOnlyRoutableAddresses() {
        let en0 = LocalInterface(name: "en0", address: linkLocal, prefixLength: 64)
        var state = WifiRecovery(interfaces: [en0, wifi4])
        XCTAssertEqual(
            state.interfaceAction(
                [en0, wifi4, ethernet],
                activeLocal: ActiveLocalEndpoint(address: Data(linkLocal), interfaceName: nil)),
            .restartListener)
        XCTAssertEqual(
            state.interfaceAction(
                [en0, wifi4], activeLocal: ActiveLocalEndpoint(address: Data(wifi4.address), interfaceName: nil)),
            .refreshDiscovery)
    }

    func testUnknownInterfaceIsTheOnlyPreviousOwnerOfTheAddress() {
        let active = ActiveLocalEndpoint(address: Data(wifi4.address), interfaceName: nil)
        let moved = LocalInterface(name: "en7", address: wifi4.address, prefixLength: 24)
        let other = LocalInterface(name: "en1", address: [10, 0, 1, 5], prefixLength: 24)

        var state = WifiRecovery(interfaces: [wifi4])
        XCTAssertEqual(state.interfaceAction([wifi4, other], activeLocal: active), .refreshDiscovery)
        XCTAssertEqual(state.interfaceAction([wifi4], activeLocal: active), .refreshDiscovery)
        XCTAssertEqual(state.interfaceAction([moved], activeLocal: active), .restartListener)

        // A second owner appears: the next change couldn't tell them apart.
        state = WifiRecovery(interfaces: [wifi4])
        XCTAssertEqual(state.interfaceAction([wifi4, moved], activeLocal: active), .restartListener)

        // Two owners: the session may be on either.
        for next in [[wifi4], [moved], [wifi4, moved, other]] {
            state = WifiRecovery(interfaces: [wifi4, moved])
            XCTAssertEqual(state.interfaceAction(next, activeLocal: active), .restartListener)
        }
        // No owner before the change.
        state = WifiRecovery(interfaces: [other])
        XCTAssertEqual(state.interfaceAction([wifi4, other], activeLocal: active), .restartListener)
    }

    func testInterfaceChangeWithoutSessionRestartsListener() {
        var state = WifiRecovery(interfaces: [wifi4])
        XCTAssertEqual(state.interfaceAction([wifi4, ethernet], activeLocal: nil), .restartListener)
    }

    func testUnchangedInterfacesNeedNoAction() {
        var state = WifiRecovery(interfaces: [wifi4])
        XCTAssertEqual(state.interfaceAction([wifi4], activeLocal: nil), .none)
        XCTAssertEqual(state.interfaceAction([wifi4], activeLocal: local(wifi4)), .none)
        // A change is reported once.
        XCTAssertEqual(state.interfaceAction([ethernet], activeLocal: nil), .restartListener)
        XCTAssertEqual(state.interfaceAction([ethernet], activeLocal: nil), .none)
    }

    func testInterfaceActionWaitsForWake() {
        // `wake()` reads this Mac's real interfaces, so use a documentation address it can't have.
        let next = [LocalInterface(name: "test", address: [192, 0, 2, 1], prefixLength: 24)]
        let active = local(next[0])
        var state = WifiRecovery(interfaces: [wifi4])
        state.sleep()
        XCTAssertEqual(state.interfaceAction(next, activeLocal: nil), .none)
        XCTAssertEqual(state.interfaceAction(next, activeLocal: active), .none)
        state.wake()
        XCTAssertEqual(state.interfaceAction(next, activeLocal: active), .refreshDiscovery)
        XCTAssertEqual(state.interfaceAction(next, activeLocal: active), .none)
    }

    func testChoosingAnInterfaceKeepsOnlyASessionOnIt() {
        let all = [wifi4, wifi6, ethernet]
        let active = local(wifi4)
        var state = WifiRecovery(interfaces: LocalNetworkPolicy.serving(all).interfaces)
        XCTAssertEqual(
            state.interfaceAction(
                LocalNetworkPolicy.serving(all, selected: "en0").interfaces, activeLocal: active),
            .refreshDiscovery)
        XCTAssertEqual(
            state.interfaceAction(
                LocalNetworkPolicy.serving(all, selected: "en7").interfaces, activeLocal: active),
            .restartListener)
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
        let packets = try (0..<7).map { _ in try readPacket(from: input) }
        XCTAssertEqual(packets.map { $0.0 }, [.caps, .config, .frame, .frame, .pong, .config, .frame])
        XCTAssertEqual(packets[4].1, Data(count: 12))
        XCTAssertEqual(packets[5].1, Data([5]))
        XCTAssertEqual(packets[6].1, Data([5]))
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
