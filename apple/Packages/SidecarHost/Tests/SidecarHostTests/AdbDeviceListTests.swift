import XCTest

@testable import SidecarHost

final class AdbDeviceListTests: XCTestCase {
    func testSelectsTheOnlyAuthorizedUsbTablet() {
        let output = """
            List of devices attached
            * daemon started successfully
            HA1B2C3\tdevice
            emulator-5554\tdevice
            192.168.0.7:5555\tdevice

            """
        XCTAssertEqual(AdbDeviceList(output).select(), .single("HA1B2C3"))
    }

    func testIgnoresUnauthorizedAndOfflineDevices() {
        let output = "List of devices attached\nA1\tunauthorized\nB2\toffline\n"
        XCTAssertEqual(AdbDeviceList(output).select(), .none)
    }

    func testRefusesToGuessBetweenTwoTablets() {
        let output = "List of devices attached\nA1\tdevice\nB2 device usb:1-1 product:x\n"
        XCTAssertEqual(AdbDeviceList(output).select(), .multiple)
    }
}
