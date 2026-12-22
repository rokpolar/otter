import CoreGraphics
import Foundation

/// The session's side of USB-assisted Wi-Fi pairing. Callbacks run on the session's reader
/// thread; `send` queues a packet and returns at once.
struct USBPairingHooks {
    var onOffer: (_ body: Data, _ send: @escaping (PacketType, Data) -> Void) -> Void
    var onResult: (_ body: Data) -> Void
    /// The USB session that offered has ended.
    var onEnded: () -> Void
}

final class StreamSession {
    private let transportMode: TransportMode
    private let preferences: StreamPreferences
    private let onStateChange: (SessionSnapshot) -> Void
    private let onStopped: (Bool) -> Void
    private let display: SessionDisplay
    private let makeTransport: () -> any StreamTransport
    private let wifiPreferences: StreamPreferences?
    private let usbPairing: USBPairingHooks?
    private var wifiWriter: WifiWriter?
    private var heartbeat: DispatchSourceTimer?
    private var congested = false
    private let gate = FrameTransmissionGate()
    /// Frames, CAPS/CONFIG and control packets come from different threads; one at a time.
    private let writeLock = NSLock()
    private let controlQueue = DispatchQueue(label: "com.rokpolar.otter.session.control")
    /// The link this session connected over. In a USB mode with Wi-Fi sharing on, a paired
    /// tablet may connect over Wi-Fi instead (`RacingTransport`).
    private var link: TransportMode
    private var tabletSize: TabletSize?
    private var tabletName: String?
    private var offeredWifi = false
    /// Counts connections (guarded by `lifecycleLock`), so a control packet queued for one
    /// connection is never written after it ended, nor marks the next one broken.
    private var connectionCount = 0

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
        onStopped: @escaping (Bool) -> Void,
        makeVirtualDisplay: @escaping SessionDisplay.Factory = VirtualDisplay.create,
        makeTransport: (() -> any StreamTransport)? = nil,
        wifiPreferences: StreamPreferences? = nil,
        usbPairing: USBPairingHooks? = nil
    ) {
        self.transportMode = transportMode
        self.link = transportMode
        self.wifiPreferences = wifiPreferences
        self.usbPairing = usbPairing
        self.makeTransport = makeTransport ?? { transportMode.makeTransport(wifi: nil) }
        self.preferences = preferences
        self.onStateChange = onStateChange
        self.onStopped = onStopped
        self.display = SessionDisplay(
            preferences: preferences, makeVirtualDisplay: makeVirtualDisplay)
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
                displayID: display.virtualID,
                wifiCongested: state == .streaming && congested,
                link: link,
                tabletSize: tabletSize,
                tabletName: tabletName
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
            emit(
                state: .waiting,
                detail: transportMode.isUSB
                    ? L("Connect the USB cable and open Otter on the tablet")
                    : L("Waiting for a paired tablet to connect over Wi-Fi…"))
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

        let (stream, hello) = try connectTablet()
        let (tabletWidth, tabletHeight) = (Int(hello.width), Int(hello.height))
        tabletSize = TabletSize(width: tabletWidth, height: tabletHeight)
        let preferences = link == .wifi ? (wifiPreferences ?? self.preferences) : self.preferences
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
        if link == .wifi {
            let writer = WifiWriter(
                output: stream, gate: gate, features: (stream as? NetworkByteStream)?.features ?? 0)
            wifiWriter = writer
            if let network = stream as? NetworkByteStream,
                network.features & WifiContract.featureHeartbeat != 0
            {
                let timer = DispatchSource.makeTimerSource(queue: controlQueue)
                timer.schedule(deadline: .now() + 2, repeating: .milliseconds(500), leeway: .milliseconds(100))
                timer.setEventHandler {
                    if !stream.isFinished {
                        writer.heartbeat(now: ProcessInfo.processInfo.systemUptime)
                    }
                }
                heartbeat = timer
                timer.resume()
            }
        }
        startTouchReader(stream: stream, injector: InputInjector(targetDisplayID: targetDisplayID))

        let cap = makeCapture(displayID: targetDisplayID, video: video)
        capture = cap
        try startEncoder(video: video, output: stream, capture: cap)
        try startCapture(cap, video: video)
        try streamUntilDisconnected(stream: stream, video: video)
    }

    private func connectTablet() throws -> (any ByteStream, HelloMessage) {
        let transport = makeTransport()
        link = transportMode
        tabletSize = nil
        tabletName = nil
        offeredWifi = false
        try lifecycleLock.withLock {
            guard !stopRequested else { throw CancellationError() }
            connectionCount += 1
            self.transport = transport
        }

        if transportMode.isUSB { emit(state: .waiting, detail: L("Connecting to the tablet…")) }
        let stream = try transport.connect(timeout: 60)
        guard !shouldStop else { throw CancellationError() }
        link = transport.connectedLink ?? transportMode
        tabletName = transport.tabletName
        if link != transportMode { fputs("Otter: a paired tablet connected over Wi-Fi\n", stderr) }

        emit(
            state: .connected,
            detail: link == .aoa
                ? L("Open Otter on the tablet. If it asks which app to use, choose Otter…")
                : L("Matching display settings with the tablet…"))
        let hello = try readHello(
            from: stream, timeout: link.helloTimeout, isStopped: { self.shouldStop })
        guard !shouldStop else { throw CancellationError() }
        try transport.verifySession()

        usbLink = transport.usbLinkInfo()
        return (stream, hello)
    }

    private func startEncoder(video: VideoSettings, output: any ByteStream, capture: DisplayCapture) throws {
        emit(state: .connected, detail: L("Preparing video…"), video: video)
        var configDelivered = false
        let canInject = CGPreflightPostEventAccess()
        var flags: CapsMessage.Flags = canInject ? [.input, .pressure, .tilt, .gestures] : []
        if display.mode == .extend { flags.insert(.extended) }
        if link.isUSB, usbPairing != nil { flags.insert(.wifiPairing) }
        let capabilities = CapsMessage(flags: flags)

        let enc = H264Encoder(
            video: video,
            onFailure: { [weak self] in self?.transportBroken = true }
        ) { [weak self] framePayload, isKeyframe in
            guard let self, !self.shouldStop, !self.transportBroken else { return }
            if let writer = self.wifiWriter {
                let config = isKeyframe ? self.encoder?.parameterSets.map {
                    ConfigMessage(
                        sps: $0.sps, pps: $0.pps, width: video.width, height: video.height,
                        fps: video.fps
                    ).serialized
                } : nil
                writer.frame(
                    framePayload, idr: isKeyframe, config: config, caps: capabilities.serialized,
                    force: { self.encoder?.forceKeyframe() },
                    retry: { capture.retryPendingFrame() })
                return
            }
            if !configDelivered {
                guard isKeyframe, let sets = self.encoder?.parameterSets else { return }
                let config = ConfigMessage(
                    sps: sets.sps, pps: sets.pps, width: video.width, height: video.height,
                    fps: video.fps)
                do {
                    let timeout = self.link.writeProgressTimeout
                    try self.writeLock.withLock {
                        try writePacket(
                            type: .caps, body: capabilities.serialized, to: output,
                            progressTimeout: timeout)
                        try writePacket(
                            type: .config, body: config.serialized, to: output,
                            progressTimeout: timeout)
                    }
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

    private func streamUntilDisconnected(stream: any ByteStream, video: VideoSettings) throws {
        emit(state: .connected, detail: L("Sending the first frame to the tablet…"), video: video)
        let firstFrameDeadline = ProcessInfo.processInfo.systemUptime + 10
        var announcedStreaming = false
        gate.startStreamingClock()

        while !shouldStop && !transportBroken {
            Thread.sleep(forTimeInterval: 0.25)
            try capture?.checkForFailure()
            if stream.isFinished {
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
                congested = wifiWriter?.health.congested(report) ?? false
                announcedStreaming = true
                let stats = "\(video.resolutionLabel), \(report.measuredFps) fps"
                let detail = display.mirrorFallback
                    ? L("Mirroring (couldn't create the extended display)") + ", " + stats
                    : stats
                emit(
                    state: .streaming, detail: detail, video: video,
                    measuredFps: report.measuredFps,
                    transferMbps: report.transferMbps
                )
            }
        }
    }

    /// Reads tablet -> Mac packets (TOUCH/GESTURE, and the Wi-Fi offer and provision result on
    /// USB) until the stream breaks.
    private func startTouchReader(stream: any ByteStream, injector: InputInjector) {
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
                        from: stream, isCancelled: { self.shouldStop || self.transportBroken }
                    )
                else { break }
                autoreleasepool {
                    if type == .touch, let touch = TouchMessage(data: body) {
                        injector.handle(touch)
                    } else if type == .gesture, let gesture = GestureMessage(data: body) {
                        injector.handle(gesture)
                    } else {
                        if let writer = self.wifiWriter {
                            switch type {
                            case .ping:
                                if let echo = writer.health.echo(body) { writer.control(.pong, echo) }
                            case .pong:
                                if let ms = writer.health.reply(body, now: ProcessInfo.processInfo.systemUptime) {
                                    DiagnosticsLog.shared.add(String(format: "Wi-Fi RTT %.1f ms", ms))
                                }
                            case .recvReport: writer.health.report(body)
                            default: break
                            }
                        }
                        self.handleWifiPairing(type: type, body: body, stream: stream)
                    }
                }
            }
        }
        thread.name = "OtterTouchReader"
        thread.start()
    }

    /// Packets 0x15/0x17 count only on a USB session that advertised CAPS bit 5. The tablet may
    /// offer once; results go to the hooks, which match them to what they sent.
    private func handleWifiPairing(type: PacketType, body: Data, stream: any ByteStream) {
        guard link.isUSB, let hooks = usbPairing else { return }
        switch type {
        case .wifiOffer:
            guard !offeredWifi else { return }
            offeredWifi = true
            let connection = lifecycleLock.withLock { connectionCount }
            hooks.onOffer(body) { [weak self] type, body in
                self?.sendControl(type: type, body: body, output: stream, connection: connection)
            }
        case .wifiProvisionResult:
            guard offeredWifi else { return }
            hooks.onResult(body)
        default:
            return
        }
    }

    private func sendControl(type: PacketType, body: Data, output: any ByteStream, connection: Int) {
        controlQueue.async { [weak self] in
            guard let self, !self.shouldStop, !self.transportBroken,
                self.lifecycleLock.withLock({ self.connectionCount == connection && self.transport != nil })
            else { return }
            do {
                try self.writeLock.withLock {
                    try writePacket(
                        type: type, body: body, to: output, progressTimeout: self.link.writeProgressTimeout)
                }
            } catch {
                self.transportBroken = true
                fputs("Otter: control send failed: \(error)\n", stderr)
            }
        }
    }

    private func sendFrame(payload: Data, output: any ByteStream, capture: DisplayCapture) {
        guard let started = gate.beginWrite() else { return }

        do {
            try writeLock.withLock {
                try writePacket(payload: payload, to: output, progressTimeout: link.writeProgressTimeout)
            }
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
        heartbeat?.cancel()
        heartbeat = nil
        activeTransport?.close()
        controlQueue.sync {}
        touchReaderGroup.wait()
        if offeredWifi {
            offeredWifi = false
            usbPairing?.onEnded()
        }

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
        wifiWriter?.finish()
        wifiWriter = nil
        congested = false
        gate.clearInFlightState()

        display.close()
        usbLink = nil
        fputs(
            String(
                format: "Sidecar cleanup: %.3fs\n",
                ProcessInfo.processInfo.systemUptime - cleanupStarted), stderr)
    }
}
