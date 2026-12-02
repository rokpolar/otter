import Darwin
import Foundation
import XCTest

@testable import SidecarHost

final class AdbTransportForwardTests: XCTestCase {
    func testParsesThePortAdbAllocated() {
        XCTAssertEqual(AdbTransport.parseForwardPort("54321\n"), 54321)
        XCTAssertNil(AdbTransport.parseForwardPort(""))
        XCTAssertNil(AdbTransport.parseForwardPort("0\n"))
        XCTAssertNil(AdbTransport.parseForwardPort("70000\n"))
        XCTAssertNil(AdbTransport.parseForwardPort("error: cannot bind\n"))
    }

    /// A fake adb hands out the port of a local listener: the transport must connect there
    /// (not to 27183) and remove exactly that forward on close. A forward to this tablet's Otter
    /// port left by a killed host goes first; other devices' and other ports' forwards stay.
    func testConnectsToTheAllocatedPortAndRemovesThatForward() throws {
        let listener = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        XCTAssertGreaterThanOrEqual(listener, 0)
        defer { Darwin.close(listener) }
        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        address.sin_port = 0
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        withUnsafeMutablePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                XCTAssertEqual(Darwin.bind(listener, $0, length), 0)
                XCTAssertEqual(Darwin.getsockname(listener, $0, &length), 0)
            }
        }
        XCTAssertEqual(Darwin.listen(listener, 1), 0)
        let port = Int(UInt16(bigEndian: address.sin_port))
        XCTAssertNotEqual(port, AdbTransport.tabletPort)

        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("otter-adb-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let log = directory.appendingPathComponent("calls.log")
        let adb = directory.appendingPathComponent("adb")
        try """
            #!/bin/sh
            echo "$*" >> '\(log.path)'
            case "$*" in
              "devices -l") printf 'List of devices attached\\nUSB123\\tdevice usb:1-2 transport_id:1\\n' ;;
              "-s USB123 shell "*) printf 'package:com.rokpolar.otter uid:10251\\n   0: 0100007F:6A2F 00000000:0000 0A 00000000:00000000 00:00000000 00000000 10251 0 1 1\\n' ;;
              "-s USB123 forward --list") printf 'USB123 tcp:40000 tcp:27183\\nOTHER tcp:40001 tcp:27183\\nUSB123 tcp:5000 tcp:8080\\n' ;;
              "-s USB123 forward tcp:0 tcp:27183") echo \(port) ;;
            esac
            """.write(to: adb, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: adb.path)

        let transport = AdbTransport(adbPath: adb.path)
        let (input, output) = try transport.connect(timeout: 5)
        XCTAssertEqual(input.streamStatus, .open)
        XCTAssertEqual(output.streamStatus, .open)
        transport.close()

        let calls = try String(contentsOf: log, encoding: .utf8).split(separator: "\n").map(String.init)
        XCTAssertEqual(
            calls.filter { $0.contains("forward") },
            [
                "-s USB123 forward --list", "-s USB123 forward --remove tcp:40000",
                "-s USB123 forward tcp:0 tcp:27183", "-s USB123 forward --remove tcp:\(port)",
            ])
    }
}
