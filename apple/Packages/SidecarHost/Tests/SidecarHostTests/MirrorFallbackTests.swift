import CoreGraphics
import XCTest

@testable import SidecarHost

/// When macOS can't make the extended display (the private CGVirtualDisplay API is gone or keeps
/// failing), the session mirrors the main display instead of failing and retrying forever.
final class MirrorFallbackTests: XCTestCase {
    private func session(
        mode: DisplayMode, details: @escaping (String) -> Void,
        makeVirtualDisplay: @escaping StreamSession.VirtualDisplayFactory
    ) -> StreamSession {
        var preferences = StreamPreferences(resolution: .fit1920, fps: .fps60, bitrate: .mbps18)
        preferences.mode = mode
        return StreamSession(
            transportMode: "adb", preferences: preferences,
            onStateChange: { details($0.detail) }, onStopped: { _ in },
            makeVirtualDisplay: makeVirtualDisplay)
    }

    func testFailedExtendedDisplayMirrorsThisSession() throws {
        var details: [String] = []
        var attempts = 0
        let session = session(mode: .extend, details: { details.append($0) }) { _, _, _, _ in
            attempts += 1
            throw CaptureError.displayNotFound
        }
        var video: StreamSession.VideoSettings = (1920, 1200, 60, 18)
        XCTAssertEqual(try session.prepareDisplay(video: &video), CGMainDisplayID())
        XCTAssertEqual(attempts, 1)
        XCTAssertEqual(session.sessionMode, .mirror)
        XCTAssertEqual(details.last, L("Couldn't create the extended display. Mirroring the Mac's screen instead…"))
        XCTAssertTrue(video.width <= 1920 && video.height <= 1200 && video.width % 2 == 0 && video.height % 2 == 0)
    }

    func testOtherFailuresStillEndTheSession() {
        let session = session(mode: .extend, details: { _ in }) { _, _, _, _ in throw CancellationError() }
        var video: StreamSession.VideoSettings = (1920, 1200, 60, 18)
        XCTAssertThrowsError(try session.prepareDisplay(video: &video)) { XCTAssertTrue($0 is CancellationError) }
    }

    func testMirrorPreferenceNeverMakesADisplay() throws {
        var details: [String] = []
        let session = session(mode: .mirror, details: { details.append($0) }) { _, _, _, _ in
            XCTFail("mirror mode must not create a virtual display")
            throw CaptureError.displayNotFound
        }
        var video: StreamSession.VideoSettings = (1920, 1200, 60, 18)
        XCTAssertEqual(try session.prepareDisplay(video: &video), CGMainDisplayID())
        XCTAssertEqual(session.sessionMode, .mirror)
        XCTAssertEqual(details.last, L("Preparing the Mac screen…"))
    }
}
