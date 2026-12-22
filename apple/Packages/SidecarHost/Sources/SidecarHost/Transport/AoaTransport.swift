import Darwin
import Foundation
import SidecarHostC

final class AoaTransport: StreamTransport {
    private static let usbQueue = DispatchQueue(label: "com.rokpolar.otter.aoa", qos: .utility)
    private let lock = NSLock()
    private var cancelled = false
    private var readFd: Int32 = -1
    private var stream: FoundationByteStream?
    /// Read by the C search loop from the USB queue; set from any thread by close().
    private let cancelFlag: UnsafeMutablePointer<Int32> = {
        let flag = UnsafeMutablePointer<Int32>.allocate(capacity: 1)
        flag.initialize(to: 0)
        return flag
    }()

    deinit {
        cancelFlag.deallocate()
    }

    func connect(timeout: TimeInterval = 30) throws -> any ByteStream {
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
        input.open()
        output.open()
        let opened = FoundationByteStream(input: input, output: output)
        stream = opened
        return opened
    }

    /// Android hands the accessory only to the app whose filter matches and the user allowed.
    func verifySession() throws {}

    func usbLinkInfo() -> USBLinkInfo? { USBLinkInfo.read(accessory: true) }

    var tabletName: String? { USBLinkInfo.productName(accessory: true) }

    func close() {
        lock.lock()
        cancelled = true
        aoa_usb_cancel(cancelFlag)
        let active = stream
        let hadConnection = readFd >= 0
        stream = nil
        readFd = -1
        lock.unlock()
        active?.close()
        if hadConnection {
            Self.usbQueue.async { aoa_usb_close() }
        }
    }
}

private final class FdInputStream: InputStream, DescriptorInput {
    private let fd: Int32
    var descriptor: Int32 { fd }
    private let statusLock = NSLock()
    private var status: Stream.Status = .notOpen

    init(fd: Int32) {
        self.fd = fd
        super.init(data: Data())
    }

    override var streamStatus: Stream.Status {
        statusLock.lock()
        defer { statusLock.unlock() }
        return status
    }

    /// True when a read will not block, so readExact can check its deadline between reads. A hang-up
    /// also counts, so the next read sees the end of the stream. A failed poll does not.
    override var hasBytesAvailable: Bool {
        var descriptor = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        return poll(&descriptor, 1, 0) > 0
    }

    override func open() {
        statusLock.lock()
        status = .open
        statusLock.unlock()
    }

    override func close() {
        statusLock.lock()
        status = .closed
        statusLock.unlock()
    }

    override func read(_ buffer: UnsafeMutablePointer<UInt8>, maxLength len: Int) -> Int {
        guard streamStatus == .open else { return -1 }
        let n = aoa_usb_read(fd, buffer, len)
        return n < 0 ? -1 : Int(n)
    }
}

private final class FdOutputStream: OutputStream {
    private let statusLock = NSLock()
    private var status: Stream.Status = .notOpen

    override var streamStatus: Stream.Status {
        statusLock.lock()
        defer { statusLock.unlock() }
        return status
    }

    override var hasSpaceAvailable: Bool { true }

    override func open() {
        statusLock.lock()
        status = .open
        statusLock.unlock()
    }

    override func close() {
        statusLock.lock()
        status = .closed
        statusLock.unlock()
    }

    override func write(_ buffer: UnsafePointer<UInt8>, maxLength len: Int) -> Int {
        guard streamStatus == .open else { return -1 }
        let n = aoa_usb_write(buffer, len)
        return n < 0 ? -1 : Int(n)
    }
}
