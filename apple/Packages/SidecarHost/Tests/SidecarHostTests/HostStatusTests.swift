import XCTest

@testable import SidecarHost

final class HostStatusTests: XCTestCase {
    private func snapshot(
        _ state: ConnectionState, detail: String = "", link: TransportMode = .aoa, displayID: UInt32 = 0,
        congested: Bool = false, bitrate: Int = 18, tabletName: String? = nil
    ) -> SessionSnapshot {
        SessionSnapshot(
            state: state, detail: detail,
            video: state == .streaming ? VideoSettings(width: 1920, height: 1200, fps: 60, bitrateMbps: bitrate) : nil,
            measuredFps: 60, displayID: displayID, wifiCongested: congested, link: link, tabletName: tabletName)
    }

    private func status(_ change: (inout HostStatus.Input) -> Void) -> HostStatus {
        var input = HostStatus.Input()
        change(&input)
        return HostStatus(input)
    }

    private func invitation(pending: String? = nil) -> InvitationBook.Open {
        InvitationBook.Open(
            text: "otter-pair:x", expires: Date(timeIntervalSince1970: 0), pending: pending.map(InvitationBook.PendingApproval.init),
            code: "482917")
    }

    func testStepsInOrderOfWhatTheUserMustDoFirst() {
        XCTAssertEqual(status { _ in }.step, .waiting)
        XCTAssertEqual(status { $0.invitation = invitation() }.step, .pairing(invitation()))
        // A tablet that asks is answered even while another one streams.
        XCTAssertEqual(
            status {
                $0.snapshot = snapshot(.streaming)
                $0.invitation = invitation(pending: "Desk tablet")
            }.step, .asking("Desk tablet"))
        // A code left open doesn't cover the tablet that is connecting or streaming.
        for (state, step) in [(ConnectionState.connected, HostStatus.Step.connecting), (.streaming, .live)] {
            XCTAssertEqual(
                status {
                    $0.snapshot = snapshot(state)
                    $0.invitation = invitation()
                }.step, step)
        }
        XCTAssertEqual(
            status {
                $0.screenAllowed = false
                $0.invitation = invitation(pending: "Desk tablet")
            }.step, .permission)
    }

    func testPausedByTheUserIsNotAFailure() {
        XCTAssertEqual(status { $0.isRunning = false }.step, .paused)
        let failed = status {
            $0.isRunning = false
            $0.snapshot = snapshot(.error, detail: "why")
        }
        XCTAssertEqual(failed.step, .failed)
        XCTAssertEqual(failed.hint, "why")
    }

    func testLiveSaysWhatTheTabletReallyShows() {
        let named = status {
            $0.snapshot = snapshot(.streaming, displayID: 9, tabletName: "Lenovo Yoga Tab")
            $0.side = .left
        }
        XCTAssertEqual(named.mode, .extend)
        XCTAssertEqual(named.title, "Lenovo Yoga Tab")
        XCTAssertEqual(HostStatus.factItems(snapshot(.streaming, displayID: 9)), [L("USB cable"), "1920×1200", "60 fps"])
        XCTAssertEqual(named.facts, "\(L("USB cable"))  1920×1200  60 fps")
        XCTAssertNil(named.hint)

        let fallback = status { $0.snapshot = snapshot(.streaming, displayID: 0) }
        XCTAssertEqual(fallback.mode, .mirror)
        XCTAssertEqual(fallback.title, L("Tablet"))
        XCTAssertNotNil(fallback.hint)
    }

    func testLiveAsksForInputPermissionAndOffersLowerQualityOnce() {
        XCTAssertTrue(
            status {
                $0.snapshot = snapshot(.streaming, displayID: 9)
                $0.inputAllowed = false
            }.needsInputPermission)
        XCTAssertTrue(status { $0.snapshot = snapshot(.streaming, displayID: 9, congested: true) }.isCongested)
        XCTAssertFalse(
            status { $0.snapshot = snapshot(.streaming, displayID: 9, congested: true, bitrate: 4) }.isCongested)
    }

    func testLostIsRememberedWhileTheSessionRetries() {
        var memory = ConnectionMemory()
        memory.observe(from: snapshot(.connected), to: snapshot(.streaming, link: .wifi))
        memory.observe(from: snapshot(.streaming, link: .wifi), to: snapshot(.error, detail: "broken"))
        memory.observe(from: snapshot(.error), to: snapshot(.waiting))
        XCTAssertEqual(memory.lostLink, .wifi)
        XCTAssertEqual(status { $0.memory = memory }.step, .lost(.wifi))

        memory.forgetLost()
        let waiting = status { $0.memory = memory }
        XCTAssertEqual(waiting.step, .waiting)
        XCTAssertEqual(waiting.hint, "broken")

        memory.observe(from: snapshot(.waiting), to: snapshot(.connected))
        XCTAssertEqual(memory, ConnectionMemory())
    }

    func testChangingASettingWhileLiveStaysConnecting() {
        var memory = ConnectionMemory()
        memory.restart(from: .streaming)
        memory.observe(from: snapshot(.connected), to: snapshot(.waiting))
        XCTAssertNil(memory.lostLink)
        XCTAssertEqual(status { $0.memory = memory }.step, .connecting)

        memory.observe(from: snapshot(.waiting), to: snapshot(.error, detail: "no tablet"))
        XCTAssertEqual(status { $0.memory = memory }.step, .waiting)

        memory.restart(from: .waiting)
        XCTAssertFalse(memory.isRestarting)
    }

    func testPriorityIsTheNearestBitrate() {
        for priority in StreamPriority.allCases {
            XCTAssertEqual(StreamPriority(priority.bitrate, streaming: nil), priority)
        }
        XCTAssertEqual(StreamPriority(.mbps4, streaming: nil), .pen)
        XCTAssertEqual(StreamPriority(.followTablet, streaming: nil), .balance)
        XCTAssertEqual(StreamPriority(.followTablet, streaming: 30), .sharp)
    }
}
