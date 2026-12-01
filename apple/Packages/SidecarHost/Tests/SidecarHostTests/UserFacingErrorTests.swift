import Foundation
import XCTest

@testable import SidecarHost

/// StreamSession shows `error.localizedDescription` in the UI. An error without a Korean
/// description would surface as the system's generic English text.
final class UserFacingErrorTests: XCTestCase {
    func testEverySessionErrorHasAKoreanDescription() {
        let errors: [Error] = [
            ProtocolError.invalidPacket, ProtocolError.payloadTooLarge, ProtocolError.unsupportedHello,
            TransportError.deviceNotFound, TransportError.accessoryNotFound, TransportError.multipleDevices,
            CaptureError.displayNotFound, CaptureError.scaleUnavailable, CaptureError.startTimedOut,
            CaptureError.permissionRequired, CaptureError.videoStalled,
            EncoderError.sessionCreationFailed(-12902),
        ]
        for error in errors {
            let text = error.localizedDescription
            XCTAssertTrue(
                text.unicodeScalars.contains { (0xAC00...0xD7A3).contains($0.value) },
                "\(error): \(text)")
        }
    }

    func testAoaMissingDeviceDoesNotMentionUsbDebugging() {
        XCTAssertFalse(TransportError.accessoryNotFound.localizedDescription.contains("USB 디버깅"))
    }
}
