import Foundation

final class AoaTransport: StreamTransport {
    private static let usbQueue = DispatchQueue(label: "Otter.AOA.Lifecycle", qos: .utility)
    private let lock = NSLock()
    private var cancelled = false
    private var readFd: Int32 = -1
    private var _inputStream: FdInputStream?
    private var _outputStream: FdOutputStream?

    func connect(timeout: TimeInterval = 30) throws -> (InputStream, OutputStream) {
        lock.lock()
        let wasCancelled = cancelled
        lock.unlock()
        guard !wasCancelled else { throw CancellationError() }
        let fd = Self.usbQueue.sync { aoa_usb_connect(Int32(timeout)) }
        guard fd >= 0 else {
            throw TransportError.accessoryNotFound
        }
        let input = FdInputStream(fd: fd)
        let output = FdOutputStream()
        lock.lock()
        defer { lock.unlock() }
        guard !cancelled else {
            Self.usbQueue.sync { aoa_usb_close() }
            throw CancellationError()
        }
        readFd = fd
        _inputStream = input
        _outputStream = output
        input.open()
        output.open()
        return (input, output)
    }

    func usbLinkInfo() -> USBLinkInfo? { USBLinkInfo.read(accessory: true) }

    func close() {
        lock.lock()
        cancelled = true
        let input = _inputStream
        let output = _outputStream
        let hadConnection = readFd >= 0
        _inputStream = nil
        _outputStream = nil
        readFd = -1
        lock.unlock()
        input?.close()
        output?.close()
        if hadConnection {
            Self.usbQueue.async { aoa_usb_close() }
        }
    }
}

private final class FdInputStream: InputStream {
    private let fd: Int32
    private let statusLock = NSLock()
    private var _status: Stream.Status = .notOpen

    init(fd: Int32) {
        self.fd = fd
        super.init(data: Data())
    }

    override var streamStatus: Stream.Status {
        statusLock.lock()
        defer { statusLock.unlock() }
        return _status
    }
    override var hasBytesAvailable: Bool { true }

    override func open() {
        statusLock.lock()
        _status = .open
        statusLock.unlock()
    }
    override func close() {
        statusLock.lock()
        _status = .closed
        statusLock.unlock()
    }

    override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength len: Int) -> Int {
        guard streamStatus == .open else { return -1 }
        let n = aoa_usb_read(fd, buffer, len)
        if n < 0 { return -1 }
        return Int(n)
    }
}

private final class FdOutputStream: OutputStream {
    private let statusLock = NSLock()
    private var _status: Stream.Status = .notOpen

    override var streamStatus: Stream.Status {
        statusLock.lock()
        defer { statusLock.unlock() }
        return _status
    }
    override var hasSpaceAvailable: Bool { true }

    override func open() {
        statusLock.lock()
        _status = .open
        statusLock.unlock()
    }
    override func close() {
        statusLock.lock()
        _status = .closed
        statusLock.unlock()
    }

    override func write(_ buffer: UnsafePointer<UInt8>, maxLength len: Int) -> Int {
        guard streamStatus == .open else { return -1 }
        let n = aoa_usb_write(buffer, len)
        return n < 0 ? -1 : Int(n)
    }
}

@_silgen_name("aoa_usb_connect")
func aoa_usb_connect(_ timeoutSeconds: Int32) -> Int32

@_silgen_name("aoa_usb_read")
func aoa_usb_read(_ fd: Int32, _ buffer: UnsafeMutableRawPointer, _ length: Int) -> Int

@_silgen_name("aoa_usb_write")
func aoa_usb_write(_ buffer: UnsafeRawPointer, _ length: Int) -> Int

@_silgen_name("aoa_usb_close")
func aoa_usb_close()
