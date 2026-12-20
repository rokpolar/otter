import CoreMedia
import CoreVideo
import Foundation
import VideoToolbox

final class H264Encoder {
    /// Delivers a fully serialized FRAME packet payload (type + pts + keyframe flag + NALs),
    /// built in a single pass from the encoder's output buffer to avoid extra copies.
    typealias EncodedHandler = (_ framePayload: Data, _ isKeyframe: Bool) -> Void

    private var session: VTCompressionSession?
    private let video: VideoSettings
    fileprivate let onFailure: () -> Void
    private let handler: EncodedHandler
    private let keyLock = NSLock()
    private var pendingKeyframe = true
    private(set) var parameterSets: (sps: Data, pps: Data)?

    init(video: VideoSettings, onFailure: @escaping () -> Void, handler: @escaping EncodedHandler) {
        self.video = video
        self.handler = handler
        self.onFailure = onFailure
    }

    func start() throws {
        let encoderSpec =
            [kVTVideoEncoderSpecification_EnableLowLatencyRateControl: true] as CFDictionary

        var session: VTCompressionSession?
        func createSession(specification: CFDictionary?) -> OSStatus {
            VTCompressionSessionCreate(
                allocator: kCFAllocatorDefault,
                width: Int32(video.width),
                height: Int32(video.height),
                codecType: kCMVideoCodecType_H264,
                encoderSpecification: specification,
                imageBufferAttributes: nil,
                compressedDataAllocator: nil,
                outputCallback: encoderCallback,
                refcon: Unmanaged.passUnretained(self).toOpaque(),
                compressionSessionOut: &session
            )
        }
        var status = createSession(specification: encoderSpec)
        if status != noErr {
            status = createSession(specification: nil)
        }
        guard status == noErr, let session else {
            throw EncoderError.sessionCreationFailed(status)
        }
        self.session = session

        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_RealTime, value: kCFBooleanTrue)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_ProfileLevel,
            value: kVTProfileLevel_H264_High_AutoLevel)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_AllowFrameReordering, value: kCFBooleanFalse)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxKeyFrameInterval,
            value: (video.fps * 4) as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration,
            value: 4 as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: video.fps as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_AverageBitRate,
            value: (video.bitrateMbps * 1_000_000) as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxFrameDelayCount, value: 1 as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_PrioritizeEncodingSpeedOverQuality,
            value: kCFBooleanTrue)

        VTCompressionSessionPrepareToEncodeFrames(session)
        keyLock.withLock { pendingKeyframe = true }
    }

    func stop() {
        if let session {
            VTCompressionSessionCompleteFrames(session, untilPresentationTimeStamp: .invalid)
            VTCompressionSessionInvalidate(session)
        }
        session = nil
        parameterSets = nil
    }

    func forceKeyframe() {
        keyLock.withLock { pendingKeyframe = true }
    }
    /// Returns false if the frame was dropped due to backpressure (caller should skip encode).
    func encode(pixelBuffer: CVPixelBuffer, pts: CMTime, canAcceptFrame: () -> Bool) -> Bool {
        guard canAcceptFrame() else { return false }
        guard let session else { return false }

        var flags = VTEncodeInfoFlags()
        var frameProps: CFDictionary?
        let force = keyLock.withLock {
            defer { pendingKeyframe = false }
            return pendingKeyframe
        }
        if force {
            frameProps = [kVTEncodeFrameOptionKey_ForceKeyFrame: true] as CFDictionary
        }

        let status = VTCompressionSessionEncodeFrame(
            session,
            imageBuffer: pixelBuffer,
            presentationTimeStamp: pts,
            duration: .invalid,
            frameProperties: frameProps,
            sourceFrameRefcon: nil,
            infoFlagsOut: &flags
        )
        guard status == noErr else {
            fputs("Otter: encode failed (\(status))\n", stderr)
            onFailure()
            return false
        }
        if frameProps != nil {
            // A static extended desktop may not produce a second complete frame.
            // Flush the initial keyframe instead of leaving it in the codec pipeline.
            VTCompressionSessionCompleteFrames(session, untilPresentationTimeStamp: pts)
        }
        return true
    }

    fileprivate func handleEncoded(_ sampleBuffer: CMSampleBuffer) {
        guard CMSampleBufferDataIsReady(sampleBuffer) else { onFailure(); return }

        let attachments =
            CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false)
            as? [[CFString: Any]]
        let notSync = attachments?.first?[kCMSampleAttachmentKey_NotSync] as? Bool ?? false
        let isKeyframe = !notSync

        if (isKeyframe || parameterSets == nil),
            let format = CMSampleBufferGetFormatDescription(sampleBuffer),
            let sps = Self.parameterSet(in: format, at: 0),
            let pps = Self.parameterSet(in: format, at: 1)
        {
            parameterSets = (sps, pps)
        }

        guard let source = CMSampleBufferGetDataBuffer(sampleBuffer) else { onFailure(); return }
        let blockBuffer: CMBlockBuffer
        if CMBlockBufferIsRangeContiguous(source, atOffset: 0, length: 0) {
            blockBuffer = source
        } else {
            var contiguous: CMBlockBuffer?
            guard CMBlockBufferCreateContiguous(
                allocator: nil, sourceBuffer: source, blockAllocator: nil, customBlockSource: nil,
                offsetToData: 0, dataLength: 0, flags: 0, blockBufferOut: &contiguous
            ) == noErr, let contiguous else {
                onFailure()
                return
            }
            blockBuffer = contiguous
        }
        defer { withExtendedLifetime(blockBuffer) {} }
        var length = 0
        var dataPointer: UnsafeMutablePointer<Int8>?
        guard
            CMBlockBufferGetDataPointer(
                blockBuffer, atOffset: 0, lengthAtOffsetOut: nil, totalLengthOut: &length,
                dataPointerOut: &dataPointer) == noErr,
            let dataPointer
        else { onFailure(); return }

        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        guard
            let payload = Self.buildFramePayload(
                avcc: dataPointer, length: length, pts: pts, isKeyframe: isKeyframe)
        else { onFailure(); return }
        // A sync attachment alone does not prove an IDR. Check the AVCC NAL types too.
        var offset = 12
        var idr = false
        while isKeyframe && offset + 4 < payload.count {
            if payload[offset + 4] & 0x1f == 5 { idr = true; break }
            offset += 4 + Int(payload.readUInt32LE(at: offset))
        }
        handler(payload, idr)
    }

    private static func parameterSet(in format: CMFormatDescription, at index: Int) -> Data? {
        var pointer: UnsafePointer<UInt8>?
        var size = 0
        let status = CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
            format, parameterSetIndex: index, parameterSetPointerOut: &pointer,
            parameterSetSizeOut: &size, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil)
        guard status == noErr, let pointer, (1...Int(UInt16.max)).contains(size) else { return nil }
        return Data(bytes: pointer, count: size)
    }

    /// Serializes the FRAME packet body straight from the encoder's AVCC output
    /// (4-byte BE length-prefixed NALs) directly into the wire payload.
    static func buildFramePayload(
        avcc: UnsafeMutablePointer<Int8>, length: Int, pts: CMTime, isKeyframe: Bool
    ) -> Data? {
        let bytes = UnsafeRawPointer(avcc).assumingMemoryBound(to: UInt8.self)

        func nalLength(at offset: Int) -> Int {
            (Int(bytes[offset]) << 24)
                | (Int(bytes[offset + 1]) << 16)
                | (Int(bytes[offset + 2]) << 8)
                | Int(bytes[offset + 3])
        }

        var nalCount = 0
        var offset = 0
        while offset + 4 <= length {
            let nalLen = nalLength(at: offset)
            guard nalLen > 0, offset + 4 + nalLen <= length else { return nil }
            nalCount += 1
            offset += 4 + nalLen
        }
        guard offset == length, nalCount > 0, nalCount <= Int(UInt16.max) else { return nil }

        let seconds = CMTimeGetSeconds(pts)
        let ptsMicros = seconds.isFinite && seconds > 0 ? UInt64(seconds * 1_000_000) : 0

        var body = Data(capacity: 12 + length)
        body.append(PacketType.frame.rawValue)
        body.appendUInt64LE(ptsMicros)
        body.append(isKeyframe ? 1 : 0)
        body.appendUInt16LE(UInt16(nalCount))
        offset = 0
        for _ in 0..<nalCount {
            let nalLen = nalLength(at: offset)
            body.appendUInt32LE(UInt32(nalLen))
            body.append(bytes + offset + 4, count: nalLen)
            offset += 4 + nalLen
        }
        return body
    }
}

private let encoderCallback: VTCompressionOutputCallback = { refcon, _, status, _, sampleBuffer in
    guard let refcon else { return }
    let encoder = Unmanaged<H264Encoder>.fromOpaque(refcon).takeUnretainedValue()
    guard status == noErr else {
        fputs("Otter: encoder output failed (\(status))\n", stderr)
        encoder.onFailure()
        return
    }
    if let sampleBuffer { encoder.handleEncoded(sampleBuffer) }
}

enum EncoderError: Error, LocalizedError {
    case sessionCreationFailed(OSStatus)

    var errorDescription: String? {
        switch self {
        case .sessionCreationFailed(let s): return String(format: L("Couldn't start the H.264 encoder (code %@). Try a lower resolution and reconnect."), "\(s)")
        }
    }
}
