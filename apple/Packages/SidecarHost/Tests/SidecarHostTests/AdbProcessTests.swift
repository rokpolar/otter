import Foundation
import XCTest

@testable import SidecarHost

/// The session thread polls adb every second for as long as no tablet is connected.
final class AdbProcessTests: XCTestCase {
    private func openFiles() -> Int {
        (0..<4096).filter { fcntl(Int32($0), F_GETFD) != -1 }.count
    }

    func testPollingFromAThreadLeavesNoPipesOpen() {
        let finished = expectation(description: "polling thread")
        var before = 0
        var after = 0
        var output = ""
        // A Thread has no autorelease pool that drains between calls, like the session thread.
        let thread = Thread {
            before = self.openFiles()
            for _ in 0..<50 {
                output = AdbTransport.run(adbPath: "/bin/echo", ["devices"]).output
            }
            after = self.openFiles()
            finished.fulfill()
        }
        thread.start()
        wait(for: [finished], timeout: 30)
        XCTAssertEqual(output, "devices\n")
        XCTAssertLessThanOrEqual(after, before + 2)
    }

    func testMissingAdbReportsThatItCouldNotStart() {
        XCTAssertEqual(AdbTransport.run(adbPath: "/nonexistent/adb", ["devices"]).status, -1)
    }
}
