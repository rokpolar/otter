import CoreGraphics
import XCTest

@testable import SidecarHost

final class MirrorFallbackTests: XCTestCase {
    private let video = VideoSettings(width: 1920, height: 1200, fps: 60, bitrateMbps: 18)
    private var preferences = StreamPreferences(resolution: .fit1920, fps: .fps60, bitrate: .mbps18)

    func testFailedExtendedDisplayMirrorsThisSession() throws {
        var details: [String] = []
        var attempts = 0
        let display = SessionDisplay(preferences: preferences) { _, _, _, _ in
            attempts += 1
            throw CaptureError.displayNotFound
        }
        let target = try display.prepare(video: video, isCancelled: { false }) { detail, _ in
            details.append(detail)
        }
        XCTAssertEqual(target.id, CGMainDisplayID())
        XCTAssertEqual(attempts, 1)
        XCTAssertEqual(display.mode, .mirror)
        XCTAssertTrue(display.mirrorFallback)
        XCTAssertEqual(display.virtualID, 0)
        XCTAssertEqual(details.last, L("Couldn't create the extended display. Mirroring the Mac's screen instead…"))
        XCTAssertEqual(target.video, video.fitting(CGDisplayBounds(target.id).size))
    }

    func testOtherFailuresStillEndTheSession() {
        let display = SessionDisplay(preferences: preferences) { _, _, _, _ in
            throw CancellationError()
        }
        XCTAssertThrowsError(
            try display.prepare(video: video, isCancelled: { false }) { _, _ in }
        ) { XCTAssertTrue($0 is CancellationError) }
    }

    func testMirrorPreferenceNeverMakesADisplay() throws {
        preferences.mode = .mirror
        var details: [String] = []
        let display = SessionDisplay(preferences: preferences) { _, _, _, _ in
            XCTFail("mirror mode must not create a virtual display")
            throw CaptureError.displayNotFound
        }
        let target = try display.prepare(video: video, isCancelled: { false }) { detail, _ in
            details.append(detail)
        }
        XCTAssertEqual(target.id, CGMainDisplayID())
        XCTAssertEqual(display.mode, .mirror)
        XCTAssertFalse(display.mirrorFallback)
        XCTAssertEqual(details.last, L("Preparing the Mac screen…"))
    }

    func testMirrorFitsBothOrientationsWithoutChangingQuality() {
        XCTAssertEqual(
            video.fitting(CGSize(width: 2560, height: 1440)),
            VideoSettings(width: 1920, height: 1080, fps: 60, bitrateMbps: 18))
        XCTAssertEqual(
            video.fitting(CGSize(width: 1080, height: 1920)),
            VideoSettings(width: 674, height: 1200, fps: 60, bitrateMbps: 18))
        XCTAssertEqual(video.fitting(.zero), video)
    }
}
