import CoreMedia
import CoreVideo
import Foundation
import VideoToolbox

final class H264Encoder {
    /// Delivers a fully serialized FRAME packet payload (type + pts + keyframe flag + NALs),
    /// built in a single pass from the encoder's output buffer to avoid extra copies.
    typealias EncodedHandler = (_ framePayload: Data, _ isKeyframe: Bool) -> Void

    private var session: VTCompressionSession?
    private let width: Int
    private let height: Int
    private let fps: Int
    private let bitrateMbps: Int
    fileprivate let onFailure: () -> Void
    private let handler: EncodedHandler
    private var pendingKeyframe = true
    private var parameterSets: (sps: Data, pps: Data)?

    init(
        width: Int, height: Int, fps: Int = 60, bitrateMbps: Int = 18,
        onFailure: @escaping () -> Void, handler: @escaping EncodedHandler
    ) {
        self.width = width
        self.height = height
        self.fps = fps
        self.bitrateMbps = bitrateMbps
        self.handler = handler
        self.onFailure = onFailure
    }

    func start() throws {
        var encoderSpec: CFDictionary?
        if #available(macOS 11.0, *) {
            encoderSpec =
                [kVTVideoEncoderSpecification_EnableLowLatencyRateControl: true] as CFDictionary
        }

        var session: VTCompressionSession?
        var status = VTCompressionSessionCreate(
            allocator: kCFAllocatorDefault,
            width: Int32(width),
            height: Int32(height),
            codecType: kCMVideoCodecType_H264,
            encoderSpecification: encoderSpec,
            imageBufferAttributes: nil,
            compressedDataAllocator: nil,
            outputCallback: encoderCallback,
            refcon: Unmanaged.passUnretained(self).toOpaque(),
            compressionSessionOut: &session
        )
        if status != noErr {
            // Low-latency rate control unsupported on some encoders; retry without it
            status = VTCompressionSessionCreate(
                allocator: kCFAllocatorDefault,
                width: Int32(width),
                height: Int32(height),
                codecType: kCMVideoCodecType_H264,
                encoderSpecification: nil,
                imageBufferAttributes: nil,
                compressedDataAllocator: nil,
                outputCallback: encoderCallback,
                refcon: Unmanaged.passUnretained(self).toOpaque(),
                compressionSessionOut: &session
            )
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
        // Keyframes are the most expensive frames to encode and send. The transport is
        // reliable (no packet loss), so a long GOP is safe; keyframes are forced on
        // (re)connect anyway.
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxKeyFrameInterval,
            value: (fps * 4) as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration,
            value: 4 as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: fps as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_AverageBitRate,
            value: (bitrateMbps * 1_000_000) as CFNumber)
        VTSessionSetProperty(
            session, key: kVTCompressionPropertyKey_MaxFrameDelayCount, value: 1 as CFNumber)

        if #available(macOS 11.0, *) {
            VTSessionSetProperty(
                session, key: kVTCompressionPropertyKey_PrioritizeEncodingSpeedOverQuality,
                value: kCFBooleanTrue)
        }

        VTCompressionSessionPrepareToEncodeFrames(session)
        pendingKeyframe = true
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
        pendingKeyframe = true
    }

    func takeParameterSets() -> (sps: Data, pps: Data)? {
        parameterSets
    }

    /// Returns false if the frame was dropped due to backpressure (caller should skip encode).
    func encode(pixelBuffer: CVPixelBuffer, pts: CMTime, canAcceptFrame: () -> Bool) -> Bool {
        guard canAcceptFrame() else { return false }
        guard let session else { return false }

        var flags = VTEncodeInfoFlags()
        var frameProps: CFDictionary?
        if pendingKeyframe {
            frameProps = [kVTEncodeFrameOptionKey_ForceKeyFrame: true] as CFDictionary
            pendingKeyframe = false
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
            fputs("SubMonitor: encode failed (\(status))\n", stderr)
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
        guard CMSampleBufferDataIsReady(sampleBuffer) else { return }

        if parameterSets == nil {
            if let format = CMSampleBufferGetFormatDescription(sampleBuffer) {
                var spsSize = 0
                var spsCount = 0
                var spsPointer: UnsafePointer<UInt8>?
                var ppsSize = 0
                var ppsCount = 0
                var ppsPointer: UnsafePointer<UInt8>?
                CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                    format, parameterSetIndex: 0,
                    parameterSetPointerOut: &spsPointer, parameterSetSizeOut: &spsSize,
                    parameterSetCountOut: &spsCount, nalUnitHeaderLengthOut: nil
                )
                CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                    format, parameterSetIndex: 1,
                    parameterSetPointerOut: &ppsPointer, parameterSetSizeOut: &ppsSize,
                    parameterSetCountOut: &ppsCount, nalUnitHeaderLengthOut: nil
                )
                if let spsPointer, let ppsPointer {
                    parameterSets = (
                        Data(bytes: spsPointer, count: spsSize),
                        Data(bytes: ppsPointer, count: ppsSize)
                    )
                }
            }
        }

        let attachments =
            CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false)
            as? [[CFString: Any]]
        let notSync = attachments?.first?[kCMSampleAttachmentKey_NotSync] as? Bool ?? false
        let isKeyframe = !notSync

        guard let source = CMSampleBufferGetDataBuffer(sampleBuffer) else { return }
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
        else { return }

        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        guard
            let payload = Self.buildFramePayload(
                avcc: dataPointer, length: length, pts: pts, isKeyframe: isKeyframe)
        else { return }
        handler(payload, isKeyframe)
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

        // First pass: count NALs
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

        // Second pass: emit payload (type u8 + pts u64 + keyframe u8 + count u16 + [len u32 + nal])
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
        fputs("SubMonitor: encoder output failed (\(status))\n", stderr)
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
