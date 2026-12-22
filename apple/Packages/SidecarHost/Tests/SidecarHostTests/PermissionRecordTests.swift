import XCTest

@testable import SidecarHost

final class PermissionRecordTests: XCTestCase {
    private let suite = "PermissionRecordTests"
    private var defaults: UserDefaults!
    private var cleared: [PermissionRecord.Service] = []

    override func setUp() {
        defaults = UserDefaults(suiteName: suite)
        defaults.removePersistentDomain(forName: suite)
        cleared = []
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suite)
    }

    private func record(_ signature: String, succeeds: Bool = true) -> PermissionRecord {
        PermissionRecord(signature: signature, defaults: defaults) {
            self.cleared.append($0)
            return succeeds
        }
    }

    func testAnUpdateWithAnotherSignatureClearsTheDeadEntryOnce() {
        record("old").confirm(.screenRecording)
        record("new").clearIfStale(.screenRecording)
        record("new").clearIfStale(.screenRecording)
        XCTAssertEqual(cleared, [.screenRecording])
    }

    func testTheSameSignatureKeepsTheEntry() {
        record("same").confirm(.screenRecording)
        record("same").clearIfStale(.screenRecording)
        XCTAssertEqual(cleared, [])
    }

    func testAnEntryFromBeforeOtterKeptARecordIsCleared() {
        record("new").clearIfStale(.accessibility)
        XCTAssertEqual(cleared, [.accessibility])
    }

    func testEachPermissionHasItsOwnRecord() {
        record("new").confirm(.accessibility)
        record("new").clearIfStale(.screenRecording)
        XCTAssertEqual(cleared, [.screenRecording])
    }

    func testAFailedClearIsTriedAgain() {
        record("new", succeeds: false).clearIfStale(.screenRecording)
        record("new").clearIfStale(.screenRecording)
        XCTAssertEqual(cleared.count, 2)
    }
}
