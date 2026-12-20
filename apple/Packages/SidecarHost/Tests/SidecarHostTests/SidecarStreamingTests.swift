import CoreMedia
import ScreenCaptureKit
import XCTest

@testable import SidecarHost

final class SidecarStreamingTests: XCTestCase {
    func testExtendedDisplayEdgesStayOnTheTablet() {
        let bounds = CGRect(x: -1600, y: -900, width: 1600, height: 900)
        XCTAssertEqual(InputInjector.displayPoint(x: 0, y: 0, in: bounds), bounds.origin)
        XCTAssertEqual(InputInjector.displayPoint(x: .max, y: .max, in: bounds), CGPoint(x: -1, y: -1))
    }

    func testUserStoppedAndDeniedDoNotAutomaticallyRetry() {
        for code in [SCStreamError.userStopped, .userDeclined] {
            XCTAssertTrue(CaptureError.requiresUserAction(NSError(domain: SCStreamErrorDomain, code: code.rawValue)))
        }
        XCTAssertTrue(CaptureError.requiresUserAction(CaptureError.permissionRequired))
        XCTAssertFalse(CaptureError.requiresUserAction(CaptureError.videoStalled))
        XCTAssertFalse(CaptureError.requiresUserAction(NSError(domain: "transport", code: SCStreamError.userStopped.rawValue)))
    }

    func testFinalFrameIsRetriedAfterAWireStall() throws {
        var pixelBuffer: CVPixelBuffer?
        XCTAssertEqual(CVPixelBufferCreate(nil, 32, 32, kCVPixelFormatType_32BGRA, nil, &pixelBuffer), kCVReturnSuccess)
        let pixel = try XCTUnwrap(pixelBuffer)
        var times: [Int64] = []
        let video = VideoSettings(width: 32, height: 32, fps: 60, bitrateMbps: 18)
        let capture = DisplayCapture(displayID: 1, video: video) { _, pts, _ in
            times.append(pts.value)
            return times.count >= 3
        }
        capture.deliver(pixel, at: CMTime(value: 1, timescale: 60))
        capture.deliver(pixel, at: CMTime(value: 2, timescale: 60))
        capture.retryPendingFrame()
        capture.retryPendingFrame()
        capture.finishFrameDelivery()
        XCTAssertEqual(times, [1, 2, 2])
    }

    func testEncodedFrameMatchesWireFormat() throws {
        var nals: [Int8] = [0, 0, 0, 2, 101, 10, 0, 0, 0, 1, 65]
        let payload = try nals.withUnsafeMutableBufferPointer {
            try XCTUnwrap(H264Encoder.buildFramePayload(avcc: $0.baseAddress!, length: $0.count,
                                                        pts: .zero, isKeyframe: true))
        }
        let stream = OutputStream.toMemory()
        stream.open()
        defer { stream.close() }
        try writePacket(payload: payload, to: stream)
        let bytes = try XCTUnwrap(stream.property(forKey: .dataWrittenToMemoryStreamKey) as? Data)
        let header: [UInt8] = [23, 0, 0, 0, 3]
        let body: [UInt8] = [1, 2, 0, 2, 0, 0, 0, 101, 10, 1, 0, 0, 0, 65]
        XCTAssertEqual(bytes, Data(header + Array(repeating: 0, count: 8) + body))
    }
}
