import CoreGraphics
import Foundation

final class StreamSession {
    private let transportMode: TransportMode
    private let preferences: StreamPreferences
    private let onStateChange: (SessionSnapshot) -> Void
    private let onStopped: (Bool) -> Void
    private let display: SessionDisplay
    private let gate = FrameTransmissionGate()

    private var preparationStarted = ProcessInfo.processInfo.systemUptime
    private var transport: (any StreamTransport)?
    private var capture: DisplayCapture?
    private var encoder: H264Encoder?
    private var workerThread: Thread?
    private var usbLink: USBLinkInfo?

    private let lifecycleLock = NSLock()
    private var stopRequested = false
    private var connectionBroken = false
    private let touchReaderGroup = DispatchGroup()

    private var shouldStop: Bool {
        lifecycleLock.withLock { stopRequested }
    }

    private var transportBroken: Bool {
        get { lifecycleLock.withLock { connectionBroken } }
        set { lifecycleLock.withLock { connectionBroken = newValue } }
    }

    init(
        transportMode: TransportMode,
        preferences: StreamPreferences,
        onStateChange: @escaping (SessionSnapshot) -> Void,
        onStopped: @escaping (Bool) -> Void
    ) {
        self.transportMode = transportMode
        self.preferences = preferences
        self.onStateChange = onStateChange
        self.onStopped = onStopped
        self.display = SessionDisplay(preferences: preferences)
    }

    private func emit(
        state: ConnectionState, detail: String, video: VideoSettings? = nil,
        measuredFps: Int = 0, transferMbps: Double = 0
    ) {
        if state == .connected {
            logPreparation(detail)
        }
        onStateChange(
            SessionSnapshot(
                state: state,
                detail: detail,
                video: video,
                measuredFps: measuredFps,
                transferMbps: transferMbps,
                usbLink: usbLink,
                framesDropped: gate.framesDropped,
                displayID: display.virtualID
            ))
    }

    private func logPreparation(_ stage: String) {
        let elapsed = ProcessInfo.processInfo.systemUptime - preparationStarted
        fputs(String(format: "Sidecar startup +%.3fs: %@\n", elapsed, stage), stderr)
    }

    func applyPlacement(_ placement: TabletPlacement, expectedID: CGDirectDisplayID) -> Bool {
        display.applyPlacement(placement, expectedID: expectedID)
    }

    func start() {
        guard workerThread == nil else { return }
        let thread = Thread { [weak self] in
            self?.runLoop()
        }
        thread.name = "OtterSession"
        workerThread = thread
        thread.start()
    }

    func stop() {
        let activeTransport = lifecycleLock.withLock {
            stopRequested = true
            return transport
        }
        // Unblock reads, but leave capture/encoder/display cleanup to the worker.
        activeTransport?.close()
    }

    private func runLoop() {
        var requiresUserAction = false
        while !shouldStop {
            emit(state: .waiting, detail: L("Connect the USB cable and open Otter on the tablet"))
            do {
                try autoreleasepool { try runSession() }
            } catch {
                if !shouldStop {
                    fputs("Otter: session error: \(error)\n", stderr)
                    emit(state: .error, detail: error.localizedDescription)
                    requiresUserAction = CaptureError.requiresUserAction(error)
                }
            }
            autoreleasepool { teardown() }
            if requiresUserAction { break }
            if !shouldStop {
                Thread.sleep(forTimeInterval: 1)
            }
        }
        onStopped(requiresUserAction)
    }

    private func runSession() throws {
        guard CGPreflightScreenCaptureAccess() else {
            throw CaptureError.permissionRequired
        }
        preparationStarted = ProcessInfo.processInfo.systemUptime
        gate.resetForNewSession()

        let (input, output, hello) = try connectTablet()
        let (tabletWidth, tabletHeight) = (Int(hello.width), Int(hello.height))
        let resolved = preferences.resolve(
            tabletWidth: tabletWidth,
            tabletHeight: tabletHeight,
            tabletFps: Int(hello.fps),
            tabletBitrate: Int(hello.bitrateMbps)
        )

        let (targetDisplayID, video) = try display.prepare(
            video: resolved, isCancelled: { self.shouldStop }
        ) { detail, settings in
            emit(state: .connected, detail: detail, video: settings)
        }
        fputs(
            "Otter: \(display.mode.rawValue) \(video.width)x\(video.height) @ \(video.fps) fps, \(video.bitrateMbps) Mbps (tablet offered \(tabletWidth)x\(tabletHeight))\n",
            stderr)
        guard !shouldStop else { throw CancellationError() }

        transportBroken = false
        startTouchReader(input: input, injector: InputInjector(targetDisplayID: targetDisplayID))

        let cap = makeCapture(displayID: targetDisplayID, video: video)
        capture = cap
        try startEncoder(video: video, output: output, capture: cap)
        try startCapture(cap, video: video)
        try streamUntilDisconnected(input: input, video: video)
    }

    private func connectTablet() throws -> (InputStream, OutputStream, HelloMessage) {
        let transport = transportMode.makeTransport()
        try lifecycleLock.withLock {
            guard !stopRequested else { throw CancellationError() }
            self.transport = transport
        }

        emit(state: .waiting, detail: L("Connecting to the tablet…"))
        let (input, output) = try transport.connect(timeout: 60)
        guard !shouldStop else { throw CancellationError() }

        emit(
            state: .connected,
            detail: transportMode == .aoa
                ? L("Open Otter on the tablet. If it asks which app to use, choose Otter…")
                : L("Matching display settings with the tablet…"))
        let hello = try readHello(
            from: input, timeout: transportMode.helloTimeout, isStopped: { self.shouldStop })
        guard !shouldStop else { throw CancellationError() }
        try transport.verifySession()

        usbLink = transport.usbLinkInfo()
        return (input, output, hello)
    }

    private func startEncoder(video: VideoSettings, output: OutputStream, capture: DisplayCapture) throws {
        emit(state: .connected, detail: L("Preparing video…"), video: video)
        var configDelivered = false
        let canInject = CGPreflightPostEventAccess()
        var flags: CapsMessage.Flags = canInject ? [.input, .pressure, .tilt, .gestures] : []
        if display.mode == .extend { flags.insert(.extended) }
        let capabilities = CapsMessage(flags: flags)

        let enc = H264Encoder(
            video: video,
            onFailure: { [weak self] in self?.transportBroken = true }
        ) { [weak self] framePayload, isKeyframe in
            guard let self, !self.shouldStop, !self.transportBroken else { return }
            if !configDelivered {
                guard isKeyframe, let sets = self.encoder?.parameterSets else { return }
                let config = ConfigMessage(
                    sps: sets.sps, pps: sets.pps, width: video.width, height: video.height, fps: video.fps)
                do {
                    try writePacket(type: .caps, body: capabilities.serialized, to: output)
                    try writePacket(type: .config, body: config.serialized, to: output)
                    configDelivered = true
                } catch {
                    self.transportBroken = true
                    fputs("Otter: CONFIG send failed: \(error)\n", stderr)
                    return
                }
            }
            self.sendFrame(payload: framePayload, output: output, capture: capture)
        }
        encoder = enc
        try enc.start()
    }

    private func makeCapture(displayID: CGDirectDisplayID, video: VideoSettings) -> DisplayCapture {
        DisplayCapture(displayID: displayID, video: video) {
            [weak self] pixelBuffer, pts, retry in
            guard let self, !self.shouldStop, !self.transportBroken else { return true }
            self.gate.recordCapturedSample(isRetry: retry)
            return self.encoder?.encode(pixelBuffer: pixelBuffer, pts: pts) { [weak self] in
                self?.gate.canAcceptCaptureFrame() ?? false
            } ?? true
        }
    }

    private func startCapture(_ cap: DisplayCapture, video: VideoSettings) throws {
        let captureReady = DispatchSemaphore(value: 0)
        var captureError: Error?
        emit(state: .connected, detail: L("Starting screen capture…"), video: video)
        let captureTask = Task {
            defer { captureReady.signal() }
            do {
                try await cap.start()
            } catch {
                fputs("Otter: capture start failed: \(error)\n", stderr)
                captureError = error
            }
        }
        let captureDeadline = ProcessInfo.processInfo.systemUptime + 15
        while captureReady.wait(timeout: .now() + 0.1) != .success {
            if shouldStop || transportBroken {
                captureTask.cancel()
                throw CancellationError()
            }
            if ProcessInfo.processInfo.systemUptime >= captureDeadline {
                captureTask.cancel()
                throw CaptureError.startTimedOut
            }
        }
        if let captureError { throw captureError }
        guard !shouldStop else { throw CancellationError() }
    }

    private func streamUntilDisconnected(input: InputStream, video: VideoSettings) throws {
        emit(state: .connected, detail: L("Sending the first frame to the tablet…"), video: video)
        let firstFrameDeadline = ProcessInfo.processInfo.systemUptime + 10
        var announcedStreaming = false
        gate.startStreamingClock()

        while !shouldStop && !transportBroken {
            Thread.sleep(forTimeInterval: 0.25)
            try capture?.checkForFailure()
            if input.streamStatus == .error || input.streamStatus == .closed {
                break
            }
            switch gate.poll(
                firstFrameDeadline: firstFrameDeadline,
                announcedStreaming: announcedStreaming
            ) {
            case .stalled:
                throw CaptureError.videoStalled
            case .waitingForFirstFrame(let timedOut):
                if timedOut { throw CaptureError.videoStalled }
            case .idle:
                break
            case .report(let report):
                fputs(
                    String(
                        format: "Sidecar stats %.1fs: captured %d, sent %d, skipped %d, write avg %.1f ms max %.1f ms\n",
                        report.elapsed, report.captured, report.sent, report.skipped,
                        report.avgWriteMs, report.maxWriteMs),
                    stderr)
                announcedStreaming = true
                let stats = "\(video.resolutionLabel) · \(report.measuredFps) fps"
                let detail = display.mirrorFallback
                    ? L("Mirroring (couldn't create the extended display)") + " · " + stats
                    : stats
                emit(
                    state: .streaming, detail: detail, video: video,
                    measuredFps: report.measuredFps,
                    transferMbps: report.transferMbps
                )
            }
        }
    }

    /// Reads tablet -> Mac packets (TOUCH/GESTURE) until the stream breaks.
    private func startTouchReader(input: InputStream, injector: InputInjector) {
        touchReaderGroup.enter()
        let thread = Thread { [weak self] in
            guard let self else { return }
            defer {
                injector.cancel()
                self.transportBroken = true
                self.touchReaderGroup.leave()
            }
            while !self.shouldStop {
                guard
                    let (type, body) = try? readPacket(
                        from: input, isCancelled: { self.shouldStop || self.transportBroken }
                    )
                else { break }
                autoreleasepool {
                    if type == .touch, let touch = TouchMessage(data: body) {
                        injector.handle(touch)
                    } else if type == .gesture, let gesture = GestureMessage(data: body) {
                        injector.handle(gesture)
                    }
                }
            }
        }
        thread.name = "OtterTouchReader"
        thread.start()
    }

    private func sendFrame(payload: Data, output: OutputStream, capture: DisplayCapture) {
        guard let started = gate.beginWrite() else { return }

        do {
            try writePacket(payload: payload, to: output)
            let isFirstFrame = gate.recordWriteSuccess(
                wireBytes: payload.count + 4, startedAt: started)
            if isFirstFrame { logPreparation("first video frame sent") }
        } catch {
            transportBroken = true
            fputs("Otter: frame send failed: \(error)\n", stderr)
        }

        if gate.finishWrite() {
            capture.retryPendingFrame()
        }
    }

    private func teardown() {
        let cleanupStarted = ProcessInfo.processInfo.systemUptime
        transportBroken = true
        let activeTransport = lifecycleLock.withLock {
            defer { transport = nil }
            return transport
        }
        activeTransport?.close()
        touchReaderGroup.wait()
        gate.clearInFlightState()

        let cap = capture
        capture = nil
        if let cap {
            cap.finishFrameDelivery()
            let sem = DispatchSemaphore(value: 0)
            Task {
                await cap.stop()
                sem.signal()
            }
            _ = sem.wait(timeout: .now() + 3)
        }

        encoder?.stop()
        encoder = nil

        display.close()
        usbLink = nil
        fputs(
            String(
                format: "Sidecar cleanup: %.3fs\n",
                ProcessInfo.processInfo.systemUptime - cleanupStarted), stderr)
    }
}
