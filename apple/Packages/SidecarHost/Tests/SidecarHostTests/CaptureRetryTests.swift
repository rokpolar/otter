import CoreVideo
import XCTest

@testable import SidecarHost

/// A frame declined while a write is still running is offered again; it is still one sample.
final class CaptureRetryTests: XCTestCase {
    func testRetriedFrameIsMarkedAsRetry() throws {
        var buffer: CVPixelBuffer?
        CVPixelBufferCreate(nil, 16, 16, kCVPixelFormatType_32BGRA, nil, &buffer)
        let pixelBuffer = try XCTUnwrap(buffer)
        var offers: [Bool] = []
        let video = VideoSettings(width: 16, height: 16, fps: 60, bitrateMbps: 18)
        let capture = DisplayCapture(displayID: 0, video: video) { _, _, retry in
            offers.append(retry)
            return offers.count > 1  // decline the first offer
        }
        capture.deliver(pixelBuffer, at: .zero)
        capture.retryPendingFrame()
        capture.retryPendingFrame()  // nothing pending any more
        capture.finishFrameDelivery()  // waits for the capture queue
        XCTAssertEqual(offers, [false, true])
        XCTAssertEqual(offers.filter { !$0 }.count, 1)
    }
}
