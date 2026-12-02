import CoreGraphics
import CoreMedia
import Foundation

final class StreamSession {
    typealias VideoSettings = (width: Int, height: Int, fps: Int, bitrateMbps: Int)
    typealias VirtualDisplayFactory = (
        _ width: Int, _ height: Int, _ scale: DisplayScale, _ isCancelled: () -> Bool
    ) throws -> VirtualDisplay
    private let transportMode: String
    private let preferences: StreamPreferences
    private let onStateChange: (SessionSnapshot) -> Void
    private let onStopped: (Bool) -> Void
    private var preparationStarted = ProcessInfo.processInfo.systemUptime

    private var transport: (any StreamTransport)?
    private var virtualDisplay: VirtualDisplay?
    private var capture: DisplayCapture?
    private var encoder: H264Encoder?
    private var workerThread: Thread?
    private let lifecycleLock = NSLock()
    private var stopRequested = false
    private var connectionBroken = false
    private let touchReaderGroup = DispatchGroup()

    private var shouldStop: Bool {
        lifecycleLock.lock()
        defer { lifecycleLock.unlock() }
        return stopRequested
    }

    private var transportBroken: Bool {
        get {
            lifecycleLock.lock()
            defer { lifecycleLock.unlock() }
            return connectionBroken
        }
        set {
            lifecycleLock.lock()
            connectionBroken = newValue
            lifecycleLock.unlock()
        }
    }

    // Stats
    private var framesSent = 0
    private var bytesSent = 0
    private var usbLink: USBLinkInfo?
    private var framesDropped = 0
    /// Per stats window (writeLock): complete frames from ScreenCaptureKit, and frame write times.
    private var framesCaptured = 0
    private var windowDropped = 0
    private var writeSeconds = 0.0
    private var slowestWrite = 0.0
    private var lastStatsTime = ProcessInfo.processInfo.systemUptime

    // Backpressure: only one frame in flight on the wire
    private let writeLock = NSLock()
    private var writeStartedAt: TimeInterval?
    private var needsCaptureRetry = false
    private let displayLock = NSLock()
    private var currentDisplayID: CGDirectDisplayID = 0
    private var didSendFirstFrame = false
    private var injector: InputInjector?
    private let makeVirtualDisplay: VirtualDisplayFactory
    /// What this session shows: the preference, or mirror after the extended display failed.
    private(set) var sessionMode: DisplayMode = .extend
    private var mirrorFallback = false

    init(
        transportMode: String, preferences: StreamPreferences,
        onStateChange: @escaping (SessionSnapshot) -> Void, onStopped: @escaping (Bool) -> Void,
        makeVirtualDisplay: @escaping VirtualDisplayFactory = VirtualDisplay.create
    ) {
        self.makeVirtualDisplay = makeVirtualDisplay
        self.transportMode = transportMode
        self.preferences = preferences
        self.onStateChange = onStateChange
        self.onStopped = onStopped
    }

    private func emit(
        state: ConnectionState, detail: String, width: Int = 0, height: Int = 0, fps: Int = 0,
        bitrateMbps: Int = 0, measuredFps: Int = 0, transferMbps: Double = 0
    ) {
        if state == .connected {
            logPreparation(detail)
        }
        displayLock.lock()
        let displayID = currentDisplayID
        displayLock.unlock()
        writeLock.lock()
        let dropped = framesDropped
        writeLock.unlock()
        onStateChange(
            SessionSnapshot(
                state: state,
                detail: detail,
                width: width,
                height: height,
                fps: fps,
                bitrateMbps: bitrateMbps,
                measuredFps: measuredFps,
                transferMbps: transferMbps,
                usbLink: usbLink,
                framesDropped: dropped,
                displayID: displayID
            ))
    }

    private func logPreparation(_ stage: String) {
        let elapsed = ProcessInfo.processInfo.systemUptime - preparationStarted
        fputs(String(format: "Sidecar startup +%.3fs: %@\n", elapsed, stage), stderr)
    }

    func applyPlacement(_ placement: TabletPlacement, expectedID: CGDirectDisplayID) -> Bool {
        displayLock.lock()
        defer { displayLock.unlock() }
        guard currentDisplayID == expectedID, expectedID != 0 else { return false }
        return DisplayArranger.place(virtualID: expectedID, placement: placement)
    }

    func start() {
        guard workerThread == nil else { return }
        let thread = Thread { [weak self] in
            self?.runLoop()
        }
        thread.name = "SubMonitorSession"
        workerThread = thread
        thread.start()
    }

    func stop() {
        lifecycleLock.lock()
        stopRequested = true
        let activeTransport = transport
        lifecycleLock.unlock()
        // Unblock reads, but leave capture/encoder/display cleanup to the worker.
        activeTransport?.close()
    }

    private func runLoop() {
        var requiresUserAction = false
        while !shouldStop {
            emit(state: .waiting, detail: L("Connect the USB cable and open Otter on the tablet"))
            do {
                // Threads made with Thread have no autorelease pool that drains on its own.
                try autoreleasepool { try runSession() }
            } catch {
                if !shouldStop {
                    fputs("SubMonitor: session error: \(error)\n", stderr)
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
        writeLock.lock()
        didSendFirstFrame = false
        framesSent = 0
        framesDropped = 0
        writeLock.unlock()
        let (input, output, hello) = try connectTablet()
        let (tabletWidth, tabletHeight) = (Int(hello.width), Int(hello.height))
        let resolved = preferences.resolve(
            tabletWidth: tabletWidth,
            tabletHeight: tabletHeight,
            tabletFps: Int(hello.fps),
            tabletBitrate: Int(hello.bitrateMbps)
        )
        let (width, height) = (resolved.width, resolved.height)
        let fps = resolved.fps
        let bitrateMbps = resolved.bitrate

        var video: VideoSettings = (width, height, fps, bitrateMbps)
        let targetDisplayID = try prepareDisplay(video: &video)
        fputs(
            "SubMonitor: \(sessionMode.rawValue) \(video.width)x\(video.height) @ \(video.fps) fps, \(video.bitrateMbps) Mbps (tablet offered \(tabletWidth)x\(tabletHeight))\n",
            stderr)
        guard !shouldStop else { throw CancellationError() }

        // Tablet touches/pen strokes come back as TOUCH packets on the same connection.
        let inputInjector = InputInjector(targetDisplayID: targetDisplayID)
        injector = inputInjector
        transportBroken = false
        startTouchReader(input: input, injector: inputInjector)

        let cap = makeCapture(displayID: targetDisplayID, video: video)
        capture = cap
        try startEncoder(video: video, output: output, capture: cap)
        try startCapture(cap, video: video)
        try streamUntilDisconnected(input: input, video: video)
    }

    private func connectTablet() throws -> (InputStream, OutputStream, HelloMessage) {
        let transport: any StreamTransport
        if transportMode.lowercased() == "aoa" {
            transport = AoaTransport()
        } else {
            transport = AdbTransport()
        }
        lifecycleLock.lock()
        guard !stopRequested else {
            lifecycleLock.unlock()
            throw CancellationError()
        }
        self.transport = transport
        lifecycleLock.unlock()

        emit(state: .waiting, detail: L("Connecting to the tablet…"))
        // Keep these stream references for this session. Closing the transport
        // must produce an I/O error, never a fatal getter on a cleared socket.
        let (input, output) = try transport.connect(timeout: 60)
        guard !shouldStop else { throw CancellationError() }

        emit(state: .connected, detail: L("Matching display settings with the tablet…"))
        // Same limit as the Python host.
        let hello = try readHello(from: input, timeout: 6, isStopped: { self.shouldStop })
        guard !shouldStop else { throw CancellationError() }
        try transport.verifySession()

        usbLink = transport.usbLinkInfo()
        return (input, output, hello)
    }

    /// Extend when the preference says so and macOS can make the display; otherwise mirror. A
    /// failed extended display falls back to mirroring for this session instead of retrying
    /// forever, so a macOS update that breaks the private CGVirtualDisplay API leaves Otter usable.
    func prepareDisplay(video: inout VideoSettings) throws -> CGDirectDisplayID {
        sessionMode = preferences.mode
        mirrorFallback = false
        if sessionMode == .extend {
            do {
                return try prepareExtendedDisplay(video: &video)
            } catch CaptureError.displayNotFound {
                fputs(
                    "SubMonitor: extended display unavailable (\(VirtualDisplay.isSupported ? "creation failed" : "CGVirtualDisplay missing")); mirroring this session\n",
                    stderr)
                virtualDisplay?.destroy()
                virtualDisplay = nil
                displayLock.lock()
                currentDisplayID = 0
                displayLock.unlock()
                sessionMode = .mirror
                mirrorFallback = true
            }
        }
        return prepareMirroredDisplay(video: &video)
    }

    /// Mirror the Mac's main display: fit the requested box to its aspect ratio.
    private func prepareMirroredDisplay(video: inout VideoSettings) -> CGDirectDisplayID {
        let mainID = CGMainDisplayID()
        let mainBounds = CGDisplayBounds(mainID)
        if mainBounds.width > 0, mainBounds.height > 0 {
            let aspect = mainBounds.width / mainBounds.height
            var w = video.width
            var h = Int(Double(w) / aspect)
            if h > video.height {
                h = video.height
                w = Int(Double(h) * aspect)
            }
            video.width = w & ~1
            video.height = h & ~1
        }
        emit(
            state: .connected,
            detail: mirrorFallback ? L("Couldn't create the extended display. Mirroring the Mac's screen instead…") : L("Preparing the Mac screen…"),
            width: video.width, height: video.height, fps: video.fps, bitrateMbps: video.bitrateMbps)
        return mainID
    }

    private func prepareExtendedDisplay(video: inout VideoSettings) throws -> CGDirectDisplayID {
        let (width, height, fps, bitrateMbps) = video
        emit(
            state: .connected, detail: L("Creating the extended display…"), width: width, height: height,
            fps: fps, bitrateMbps: bitrateMbps)
        let vd = try makeVirtualDisplay(width, height, preferences.displayScale, { self.shouldStop })
        virtualDisplay = vd
        displayLock.lock()
        currentDisplayID = vd.displayID
        displayLock.unlock()

        // Registration is asynchronous. Proceed as soon as the display is usable.
        let registrationDeadline = ProcessInfo.processInfo.systemUptime + 5
        while CGDisplayBounds(vd.displayID).width <= 1 || CGDisplayIsActive(vd.displayID) == 0 {
            guard !shouldStop else { throw CancellationError() }
            guard ProcessInfo.processInfo.systemUptime < registrationDeadline else {
                throw CaptureError.displayNotFound
            }
            Thread.sleep(forTimeInterval: 0.05)
        }
        try vd.applyScale()
        emit(
            state: .connected, detail: L("Positioning the extended display…"), width: width, height: height,
            fps: fps, bitrateMbps: bitrateMbps)
        if !DisplayArranger.place(virtualID: vd.displayID, placement: .load()) {
            fputs("SubMonitor: could not restore tablet placement\n", stderr)
        }
        return vd.displayID
    }

    private func startEncoder(video: VideoSettings, output: OutputStream, capture: DisplayCapture) throws {
        let (width, height, fps, bitrateMbps) = video
        emit(
            state: .connected, detail: L("Preparing video…"), width: width, height: height, fps: fps,
            bitrateMbps: bitrateMbps)
        var configDelivered = false
        // Pressure and tilt reach apps only when macOS lets Otter post input events.
        let canInject = CGPreflightPostEventAccess()
        var flags: CapsMessage.Flags = canInject ? [.input, .pressure, .tilt, .gestures] : []
        if sessionMode == .extend { flags.insert(.extended) }
        let capabilities = CapsMessage(flags: flags)

        let enc = H264Encoder(
            width: width, height: height, fps: fps, bitrateMbps: bitrateMbps,
            onFailure: { [weak self] in self?.transportBroken = true }
        ) {
            [weak self] framePayload, isKeyframe in
            guard let self, !self.shouldStop, !self.transportBroken else { return }
            if !configDelivered {
                if let sets = self.encoder?.takeParameterSets(), isKeyframe {
                    let config = ConfigMessage(
                        sps: sets.sps, pps: sets.pps, width: width, height: height, fps: fps)
                    do {
                        try writePacket(type: .caps, body: capabilities.serialized, to: output)
                        try writePacket(type: .config, body: config.serialized, to: output)
                        configDelivered = true
                    } catch {
                        self.transportBroken = true
                        fputs("SubMonitor: CONFIG send failed: \(error)\n", stderr)
                    }
                }
            }
            guard configDelivered else { return }
            self.sendFrame(payload: framePayload, output: output, capture: capture)
        }
        encoder = enc
        try enc.start()
        enc.forceKeyframe()
    }

    private func makeCapture(displayID: CGDirectDisplayID, video: VideoSettings) -> DisplayCapture {
        DisplayCapture(displayID: displayID, width: video.width, height: video.height, fps: video.fps) {
            [weak self] pixelBuffer, pts, retry in
            // Encoding the first frame produces the SPS/PPS needed for CONFIG.
            // Waiting for CONFIG here would prevent encoding from ever starting.
            guard let self, !self.shouldStop, !self.transportBroken else { return true }
            if !retry {
                self.writeLock.lock()
                self.framesCaptured += 1
                self.writeLock.unlock()
            }
            return self.encoder?.encode(pixelBuffer: pixelBuffer, pts: pts) { [weak self] in
                guard let self else { return false }
                self.writeLock.lock()
                defer { self.writeLock.unlock() }
                guard self.writeStartedAt != nil else { return true }
                if self.needsCaptureRetry {
                    self.framesDropped += 1
                    self.windowDropped += 1
                }
                self.needsCaptureRetry = true
                return false
            } ?? true
        }
    }

    private func startCapture(_ cap: DisplayCapture, video: VideoSettings) throws {
        let (width, height, fps, bitrateMbps) = video
        let captureReady = DispatchSemaphore(value: 0)
        var captureError: Error?
        emit(
            state: .connected, detail: L("Starting screen capture…"), width: width, height: height, fps: fps,
            bitrateMbps: bitrateMbps)
        let captureTask = Task {
            defer { captureReady.signal() }
            do {
                try await cap.start()
            } catch {
                fputs("SubMonitor: capture start failed: \(error)\n", stderr)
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
        let (width, height, fps, bitrateMbps) = video
        emit(
            state: .connected, detail: L("Sending the first frame to the tablet…"), width: width, height: height,
            fps: fps, bitrateMbps: bitrateMbps)
        let firstFrameDeadline = ProcessInfo.processInfo.systemUptime + 10
        var announcedStreaming = false
        lastStatsTime = ProcessInfo.processInfo.systemUptime

        // Block until transport fails or stop requested
        while !shouldStop && !transportBroken {
            Thread.sleep(forTimeInterval: 0.25)
            try capture?.checkForFailure()
            if input.streamStatus == .error || input.streamStatus == .closed {
                break
            }
            writeLock.lock()
            let hasFirstFrame = didSendFirstFrame
            let now = ProcessInfo.processInfo.systemUptime
            let stalledWrite = writeStartedAt.map { now - $0 > 10 } ?? false
            let elapsed = max(now - lastStatsTime, 0.001)
            let measured = Int(Double(framesSent) / elapsed)
            let transferMbps = Double(bytesSent) * 8 / elapsed / 1_000_000
            let publish = hasFirstFrame && (!announcedStreaming || elapsed >= 2)
            if publish {
                // Where frames go missing: capture rate, frames skipped while a write was still
                // running, and how long writes into the adb/AOA stream take.
                fputs(
                    String(
                        format: "Sidecar stats %.1fs: captured %d, sent %d, skipped %d, write avg %.1f ms max %.1f ms\n",
                        elapsed, framesCaptured, framesSent, windowDropped,
                        framesSent > 0 ? writeSeconds * 1000 / Double(framesSent) : 0, slowestWrite * 1000),
                    stderr)
                framesSent = 0
                bytesSent = 0
                framesCaptured = 0
                windowDropped = 0
                writeSeconds = 0
                slowestWrite = 0
            }
            writeLock.unlock()
            if stalledWrite || (!hasFirstFrame && now >= firstFrameDeadline) {
                throw CaptureError.videoStalled
            }
            if publish {
                announcedStreaming = true
                emit(
                    state: .streaming,
                    detail: mirrorFallback
                        ? L("Mirroring (couldn't create the extended display)") + " · \(width)×\(height) · \(measured) fps"
                        : "\(width)×\(height) · \(measured) fps",
                    width: width,
                    height: height,
                    fps: fps,
                    bitrateMbps: bitrateMbps,
                    measuredFps: measured,
                    transferMbps: transferMbps
                )
                lastStatsTime = now
            }
        }
    }

    /// Reads tablet→Mac packets (TOUCH) until the stream breaks. Doubles as fast
    /// disconnect detection: a failed read ends the session immediately.
    private func startTouchReader(input: InputStream, injector: InputInjector) {
        touchReaderGroup.enter()
        let thread = Thread { [weak self] in
            guard let self else { return }
            defer { self.touchReaderGroup.leave() }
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
            injector.cancel()
            self.transportBroken = true
        }
        thread.name = "SubMonitorTouchReader"
        thread.start()
    }

    private func sendFrame(payload: Data, output: OutputStream, capture: DisplayCapture) {
        writeLock.lock()
        if writeStartedAt != nil {
            framesDropped += 1
            windowDropped += 1
            writeLock.unlock()
            return
        }
        let started = ProcessInfo.processInfo.systemUptime
        writeStartedAt = started
        writeLock.unlock()

        do {
            try writePacket(payload: payload, to: output)
            writeLock.lock()
            let firstFrame = !didSendFirstFrame
            didSendFirstFrame = true
            framesSent += 1
            bytesSent += payload.count + 4
            let took = ProcessInfo.processInfo.systemUptime - started
            writeSeconds += took
            slowestWrite = max(slowestWrite, took)
            writeLock.unlock()
            if firstFrame { logPreparation("first video frame sent") }
        } catch {
            transportBroken = true
            fputs("SubMonitor: frame send failed: \(error)\n", stderr)
        }

        writeLock.lock()
        writeStartedAt = nil
        let retry = needsCaptureRetry
        needsCaptureRetry = false
        writeLock.unlock()
        if retry { capture.retryPendingFrame() }
    }

    private func teardown() {
        let cleanupStarted = ProcessInfo.processInfo.systemUptime
        transportBroken = true
        lifecycleLock.lock()
        let activeTransport = transport
        transport = nil
        lifecycleLock.unlock()
        activeTransport?.close()
        touchReaderGroup.wait()
        injector?.cancel()
        injector = nil
        writeLock.lock()
        writeStartedAt = nil
        needsCaptureRetry = false
        writeLock.unlock()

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

        virtualDisplay?.destroy()
        virtualDisplay = nil
        displayLock.lock()
        currentDisplayID = 0
        displayLock.unlock()
        fputs(
            String(
                format: "Sidecar cleanup: %.3fs\n",
                ProcessInfo.processInfo.systemUptime - cleanupStarted), stderr)
    }

}
