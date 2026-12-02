import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit

final class DisplayCapture: NSObject {
    /// (buffer, pts, retry). `retry` is true when a frame the handler declined is offered again,
    /// so a new ScreenCaptureKit sample is counted once however often it is retried.
    typealias FrameHandler = (CVPixelBuffer, CMTime, Bool) -> Bool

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
    func deliver(_ pixelBuffer: CVPixelBuffer, at pts: CMTime, retry: Bool = false) {
        pendingFrame = handler?(pixelBuffer, pts, retry) == false ? (pixelBuffer, pts) : nil
    }

    func retryPendingFrame() {
        queue.async { [self] in
            if let (pixelBuffer, pts) = pendingFrame { deliver(pixelBuffer, at: pts, retry: true) }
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
        case .displayNotFound: return L("Couldn't create the extended display. Switch the screen mode to Mirror and connect again.")
        case .scaleUnavailable: return L("Can't apply this display scale at this resolution. Choose another scale or resolution.")
        case .startTimedOut: return L("Screen sharing took too long to start. Reconnecting.")
        case .videoStalled: return L("Video stopped. Reconnecting.")
        case .permissionRequired:
            return L("Screen recording permission for this Otter isn't active yet. Allow Otter under “Allow Screen Recording…” and reopen the app.")
        }
    }
}
