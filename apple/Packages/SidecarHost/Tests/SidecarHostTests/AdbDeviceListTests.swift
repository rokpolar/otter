import XCTest

@testable import SidecarHost

final class AdbDeviceListTests: XCTestCase {
    private let wireless = "adb-HA1B2C3-AbCdEf._adb-tls-connect._tcp device product:x model:y transport_id:3"

    func testSelectsTheOnlyAuthorizedUsbTablet() {
        let output = """
            List of devices attached
            * daemon started successfully
            HA1B2C3                device usb:1-2 product:TB710FU model:TB710FU device:TB710FU transport_id:10
            emulator-5554          device product:sdk model:sdk device:emu transport_id:1
            192.168.0.7:5555       device product:x model:y device:z transport_id:2

            """
        XCTAssertEqual(AdbDeviceList(output).select(), .single("HA1B2C3"))
    }

    func testWirelessDebuggingAloneIsNotATarget() {
        XCTAssertEqual(AdbDeviceList("List of devices attached\n\(wireless)\n").select(), .none)
    }

    func testUsbTabletIsChosenOverItsWirelessTwin() {
        let output = "List of devices attached\nHA1B2C3 device usb:1-2 transport_id:10\n\(wireless)\n"
        XCTAssertEqual(AdbDeviceList(output).select(), .single("HA1B2C3"))
    }

    func testIgnoresUnauthorizedAndOfflineDevices() {
        let output = "List of devices attached\nA1 unauthorized usb:1-1\nB2 offline usb:1-2\n"
        XCTAssertEqual(AdbDeviceList(output).select(), .none)
    }

    func testRefusesToGuessBetweenTwoTablets() {
        let output = "List of devices attached\nA1 device usb:1-1\nB2 device usb:1-2 product:x\n"
        XCTAssertEqual(AdbDeviceList(output).select(), .multiple)
    }
}

/// The ADB host forwards only to the installed Otter app listening on the tablet's port.
final class AdbReceiverTests: XCTestCase {
    private let header = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"

    private func row(_ address: String, _ state: String, _ uid: String) -> String {
        "   0: \(address) 00000000000000000000000000000000:0000 \(state) 00000000:00000000 00:00000000 00000000 \(uid) 0 1 1\n"
    }

    /// Real Android 16 shape: Otter (uid 10251) on [::ffff:127.0.0.1]:27183 (0x6A2F).
    private func listing(package: String = "package:com.rokpolar.otter uid:10251\n", listenerUid: String = "10251")
        -> String
    {
        package + header + row("0100007F:9609", "01", "2000") + header
            + row("0000000000000000FFFF00000100007F:6A2F", "0A", listenerUid)
    }

    func testOtterListeningIsTrusted() {
        XCTAssertEqual(AdbTransport.receiver(listing()), .otter)
        XCTAssertEqual(
            AdbTransport.receiver(listing(package: "package:com.rokpolar.otter uid:10251,1010251\n", listenerUid: "1010251")),
            .otter)
    }

    func testAnotherAppOnThePortIsNot() {
        XCTAssertEqual(AdbTransport.receiver(listing(listenerUid: "10172")), .other)
        XCTAssertEqual(AdbTransport.receiver(listing() + row("0100007F:6A2F", "0A", "10172")), .other)
        XCTAssertEqual(AdbTransport.receiver(listing(package: "")), .other)
    }

    /// Real Android 16 shape of a live session: adbd (uid 2000) connected to 27183, and the socket
    /// the app accepted on [::ffff:127.0.0.1]:27183.
    private func session(acceptedUid: String) -> String {
        "package:com.rokpolar.otter uid:10251\n" + header + row("0100007F:996D", "01", "2000") + header
            + row("0000000000000000FFFF00000100007F:6A2F", "0A", "10251")
            + row("0000000000000000FFFF00000100007F:6A2F", "01", acceptedUid)
    }

    func testSessionOwner() {
        XCTAssertEqual(AdbTransport.receiver(session(acceptedUid: "10251"), state: AdbTransport.established), .otter)
        XCTAssertEqual(AdbTransport.receiver(session(acceptedUid: "10172"), state: AdbTransport.established), .other)
        // Otter still listening does not vouch for a connection another app accepted.
        XCTAssertEqual(AdbTransport.receiver(session(acceptedUid: "10172")), .otter)
        // adbd's side has 27183 as its remote port, so it never counts.
        XCTAssertNil(AdbTransport.receiver(listing(), state: AdbTransport.established))
    }

    func testNothingListeningYet() {
        XCTAssertNil(AdbTransport.receiver("package:com.rokpolar.otter uid:10251\n" + header))
        XCTAssertNil(AdbTransport.receiver(listing().replacingOccurrences(of: ":6A2F", with: ":6A30")))
    }
}
