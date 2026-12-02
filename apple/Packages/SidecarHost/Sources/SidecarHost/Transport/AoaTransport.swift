import Foundation

final class AoaTransport: StreamTransport {
    private static let usbQueue = DispatchQueue(label: "Otter.AOA.Lifecycle", qos: .utility)
    private let lock = NSLock()
    private var cancelled = false
    private var readFd: Int32 = -1
    private var _inputStream: FdInputStream?
    private var _outputStream: FdOutputStream?
    /// Read by the C search loop from the USB queue; set from any thread by close().
    private let cancelFlag: UnsafeMutablePointer<Int32> = {
        let flag = UnsafeMutablePointer<Int32>.allocate(capacity: 1)
        flag.initialize(to: 0)
        return flag
    }()

    deinit {
        cancelFlag.deallocate()
    }

    func connect(timeout: TimeInterval = 30) throws -> (InputStream, OutputStream) {
        lock.lock()
        let wasCancelled = cancelled
        lock.unlock()
        guard !wasCancelled else { throw CancellationError() }
        let fd = Self.usbQueue.sync { aoa_usb_connect(Int32(timeout), cancelFlag) }
        guard fd >= 0 else {
            lock.lock()
            defer { lock.unlock() }
            throw cancelled ? CancellationError() : TransportError.accessoryNotFound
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

    /// Android hands the accessory only to the app whose filter matches and the user allowed.
    func verifySession() throws {}

    func usbLinkInfo() -> USBLinkInfo? { USBLinkInfo.read(accessory: true) }

    func close() {
        lock.lock()
        cancelled = true
        aoa_usb_cancel(cancelFlag)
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
    /// True when a read will not block, so readExact can check its deadline between reads.
    override var hasBytesAvailable: Bool {
        var descriptor = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        return poll(&descriptor, 1, 0) != 0
    }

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
func aoa_usb_connect(_ timeoutSeconds: Int32, _ cancel: UnsafePointer<Int32>) -> Int32

@_silgen_name("aoa_usb_cancel")
func aoa_usb_cancel(_ cancel: UnsafeMutablePointer<Int32>)

@_silgen_name("aoa_usb_read")
func aoa_usb_read(_ fd: Int32, _ buffer: UnsafeMutableRawPointer, _ length: Int) -> Int

@_silgen_name("aoa_usb_write")
func aoa_usb_write(_ buffer: UnsafeRawPointer, _ length: Int) -> Int

@_silgen_name("aoa_usb_close")
func aoa_usb_close()
