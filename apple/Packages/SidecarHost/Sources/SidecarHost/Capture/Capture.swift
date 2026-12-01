import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit

final class DisplayCapture: NSObject {
    typealias FrameHandler = (CVPixelBuffer, CMTime) -> Bool

    private let displayID: CGDirectDisplayID
    private let width: Int
    private let height: Int
    private let fps: Int
    @MainActor private var stream: SCStream?
    @MainActor private var stopped = false
    private let failureLock = NSLock()
    private var stopError: Error?
    private var handler: FrameHandler?
    private var pendingFrame: (CVPixelBuffer, CMTime)?
    private let queue = DispatchQueue(label: "com.submonitor.capture")

    init(
        displayID: CGDirectDisplayID, width: Int, height: Int, fps: Int = 60,
        handler: @escaping FrameHandler
    ) {
        self.displayID = displayID
        self.width = width
        self.height = height
        self.fps = fps
        self.handler = handler
        super.init()
    }

    @MainActor
    func start() async throws {
        var availableDisplay: SCDisplay?
        let deadline = ProcessInfo.processInfo.systemUptime + 5
        repeat {
            try Task.checkCancellation()
            guard !stopped else { throw CancellationError() }
            let content = try await SCShareableContent.excludingDesktopWindows(
                false, onScreenWindowsOnly: true)
            availableDisplay = content.displays.first(where: { $0.displayID == displayID })
            if availableDisplay != nil { break }
            // Keep the same virtual display while ScreenCaptureKit discovers it.
            // Recreating it here starts display registration all over again.
            try await Task.sleep(nanoseconds: 100_000_000)
        } while ProcessInfo.processInfo.systemUptime < deadline
        try Task.checkCancellation()
        guard !stopped else { throw CancellationError() }
        guard let display = availableDisplay else { throw CaptureError.displayNotFound }

        let filter = SCContentFilter(display: display, excludingWindows: [])
        let config = SCStreamConfiguration()
        config.width = width
        config.height = height
        config.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(fps))
        config.queueDepth = 3
        // NV12 (1.5 B/px) instead of BGRA (4 B/px): ~2.7x less memory bandwidth,
        // and the encoder consumes it directly without a pixel-format conversion pass.
        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        config.showsCursor = true
        if #available(macOS 14.0, *) {
            config.captureResolution = .automatic
        }

        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        // stop() may have run while startCapture was suspended.
        if stopped || Task.isCancelled {
            try? await stream.stopCapture()
            throw CancellationError()
        }
        self.stream = stream
    }

    func checkForFailure() throws {
        failureLock.lock()
        defer { failureLock.unlock() }
        if let stopError { throw stopError }
    }

    // All pending-frame access takes place on the capture output queue.
    func deliver(_ pixelBuffer: CVPixelBuffer, at pts: CMTime) {
        pendingFrame = handler?(pixelBuffer, pts) == false ? (pixelBuffer, pts) : nil
    }

    func retryPendingFrame() {
        queue.async { [self] in
            if let (pixelBuffer, pts) = pendingFrame { deliver(pixelBuffer, at: pts) }
        }
    }

    func finishFrameDelivery() {
        queue.sync {
            handler = nil
            pendingFrame = nil
        }
    }

    @MainActor
    func stop() async {
        stopped = true
        let activeStream = stream
        stream = nil
        if let activeStream {
            try? await activeStream.stopCapture()
        }
    }
}

extension DisplayCapture: SCStreamOutput {
    func stream(
        _ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
        of type: SCStreamOutputType
    ) {
        guard type == .screen else { return }

        // Skip idle/incomplete frames: when the screen is static, ScreenCaptureKit
        // marks repeats as non-complete — encoding them wastes CPU and bandwidth.
        guard
            let attachmentsArray = CMSampleBufferGetSampleAttachmentsArray(
                sampleBuffer, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
            let statusRaw = attachmentsArray.first?[.status] as? Int,
            let status = SCFrameStatus(rawValue: statusRaw),
            status == .complete
        else { return }

        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        deliver(pixelBuffer, at: pts)
    }
}

extension DisplayCapture: SCStreamDelegate {
    func stream(_ stream: SCStream, didStopWithError error: Error) {
        failureLock.lock()
        stopError = error
        failureLock.unlock()
        fputs("SubMonitor: capture stopped: \(error)\n", stderr)
    }
}

enum CaptureError: Error, LocalizedError {
    case displayNotFound
    case scaleUnavailable
    case startTimedOut
    case permissionRequired
    case videoStalled

    static func requiresUserAction(_ error: Error) -> Bool {
        if let error = error as? CaptureError, error == .permissionRequired { return true }
        let nsError = error as NSError
        return nsError.domain == SCStreamErrorDomain &&
            (nsError.code == SCStreamError.userDeclined.rawValue ||
             nsError.code == SCStreamError.userStopped.rawValue)
    }

    var errorDescription: String? {
        switch self {
        case .displayNotFound: return "확장 디스플레이를 만들 수 없어요. 화면 모드를 미러링으로 바꿔 연결해 주세요."
        case .scaleUnavailable: return "이 해상도에서 화면 배율을 적용할 수 없어요. 다른 배율이나 해상도를 선택해 주세요."
        case .startTimedOut: return "화면 공유 시작 시간이 초과됐어요. 다시 연결합니다."
        case .videoStalled: return "화면 전송이 멈춰 다시 연결합니다."
        case .permissionRequired:
            return "이 Otter의 화면 기록 권한이 아직 적용되지 않았어요. ‘화면 기록 허용…’에서 Otter을 허용하고 앱을 다시 실행해 주세요."
        }
    }
}
