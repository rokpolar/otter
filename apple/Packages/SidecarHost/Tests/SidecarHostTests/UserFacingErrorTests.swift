import Foundation
import XCTest

@testable import SidecarHost

/// StreamSession shows `error.localizedDescription` in the UI. An error without its own
/// description surfaces as the system's generic "The operation couldn't be completed" text.
final class UserFacingErrorTests: XCTestCase {
    func testEverySessionErrorHasItsOwnDescription() {
        let errors: [Error] = [
            ProtocolError.invalidPacket, ProtocolError.payloadTooLarge, ProtocolError.unsupportedHello,
            ProtocolError.helloTimedOut,
            TransportError.deviceNotFound, TransportError.accessoryNotFound, TransportError.multipleDevices,
            TransportError.untrustedReceiver,
            CaptureError.displayNotFound, CaptureError.scaleUnavailable, CaptureError.startTimedOut,
            CaptureError.permissionRequired, CaptureError.videoStalled,
            EncoderError.sessionCreationFailed(-12902),
        ]
        for error in errors {
            let text = error.localizedDescription
            XCTAssertFalse(text.isEmpty, "\(error)")
            XCTAssertFalse(text.contains("couldn’t be completed") || text.contains("couldn't be completed"), "\(error): \(text)")
        }
    }

    func testAoaMissingDeviceDoesNotMentionUsbDebugging() {
        XCTAssertFalse(TransportError.accessoryNotFound.localizedDescription.contains("USB debugging"))
    }
}
