import CoreGraphics
import Foundation
import SidecarHostC

/// Retains a CoreGraphics virtual display for the duration of a USB session.
final class VirtualDisplay {
    private var display: UnsafeMutableRawPointer?
    private(set) var displayID: CGDirectDisplayID = 0
    private let logicalWidth: Int
    private let logicalHeight: Int
    private let backingScale: Int

    private init(width: Int, height: Int, scale: DisplayScale) {
        logicalWidth = scale.logicalDimension(for: width)
        logicalHeight = scale.logicalDimension(for: height)
        backingScale = scale == .standard ? 1 : 2
        display = "Otter Sidecar".withCString {
            otter_virtual_display_create(
                UInt32(width), UInt32(height),
                UInt32(logicalWidth), UInt32(logicalHeight),
                scale != .standard, $0)
        }
        displayID = otter_virtual_display_id(display)
    }

    /// False when this macOS has no CGVirtualDisplay (a private API): waiting would not help.
    static var isSupported: Bool { otter_virtual_display_supported() }

    /// The vendor ID that virtual_display.m gives Otter's displays.
    static func isOurs(_ id: CGDirectDisplayID) -> Bool { CGDisplayVendorNumber(id) == 0xFACE }

    static func create(
        width: Int, height: Int, scale: DisplayScale, isCancelled: () -> Bool
    ) throws -> VirtualDisplay {
        guard isSupported else { throw CaptureError.displayNotFound }
        let deadline = ProcessInfo.processInfo.systemUptime + 5
        repeat {
            guard !isCancelled() else { throw CancellationError() }
            let candidate = VirtualDisplay(width: width, height: height, scale: scale)
            if candidate.displayID != 0 {
                fputs("Otter: virtual display \(candidate.displayID) \(width)x\(height)\n", stderr)
                return candidate
            }
            // WindowServer may still be deregistering this display after a session restart.
            Thread.sleep(forTimeInterval: 0.1)
        } while ProcessInfo.processInfo.systemUptime < deadline
        throw CaptureError.displayNotFound
    }

    func waitForRegistration(isCancelled: () -> Bool) throws {
        let deadline = ProcessInfo.processInfo.systemUptime + 5
        while CGDisplayBounds(displayID).width <= 1 || CGDisplayIsActive(displayID) == 0 {
            guard !isCancelled() else { throw CancellationError() }
            guard ProcessInfo.processInfo.systemUptime < deadline else {
                throw CaptureError.displayNotFound
            }
            Thread.sleep(forTimeInterval: 0.05)
        }
    }

    // WindowServer can restore a previously used mode when it recognizes this display.
    func applyScale() throws {
        if selectMode(backingScale: backingScale) { return }
        // Some small workspaces are available at 1× even when macOS rejects their HiDPI mode.
        guard let display, backingScale == 2,
            otter_virtual_display_configure(
                display, UInt32(logicalWidth), UInt32(logicalHeight), false),
            selectMode(backingScale: 1)
        else { throw CaptureError.scaleUnavailable }
    }

    private func selectMode(backingScale: Int) -> Bool {
        func matches(_ mode: CGDisplayMode) -> Bool {
            mode.width == logicalWidth && mode.height == logicalHeight
                && mode.pixelWidth == logicalWidth * backingScale
                && mode.pixelHeight == logicalHeight * backingScale
        }
        if let current = CGDisplayCopyDisplayMode(displayID), matches(current) { return true }
        let options = [kCGDisplayShowDuplicateLowResolutionModes as String: true] as CFDictionary
        guard let modes = CGDisplayCopyAllDisplayModes(displayID, options) as? [CGDisplayMode]
        else { return false }
        return modes.contains { mode in
            matches(mode) && CGDisplaySetDisplayMode(displayID, mode, nil) == .success
        }
    }

    deinit { destroy() }

    func destroy() {
        if let display {
            otter_virtual_display_destroy(display)
            self.display = nil
            displayID = 0
        }
    }
}
