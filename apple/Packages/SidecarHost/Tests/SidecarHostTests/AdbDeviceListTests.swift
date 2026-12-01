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
