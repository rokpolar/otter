import CoreGraphics
import Foundation

final class SessionDisplay {
    typealias Factory = (Int, Int, DisplayScale, () -> Bool) throws -> VirtualDisplay

    private let preferences: StreamPreferences
    private let makeVirtualDisplay: Factory
    private let lock = NSLock()
    private var virtualDisplay: VirtualDisplay?

    init(preferences: StreamPreferences, makeVirtualDisplay: @escaping Factory = VirtualDisplay.create) {
        self.preferences = preferences
        self.makeVirtualDisplay = makeVirtualDisplay
    }

    var virtualID: CGDirectDisplayID {
        lock.withLock { virtualDisplay?.displayID ?? 0 }
    }

    var mode: DisplayMode { virtualID == 0 ? .mirror : .extend }
    var mirrorFallback: Bool { preferences.mode == .extend && mode == .mirror }

    func prepare(
        video: VideoSettings, isCancelled: () -> Bool, progress: (String, VideoSettings) -> Void
    ) throws -> (id: CGDirectDisplayID, video: VideoSettings) {
        if preferences.mode == .extend {
            do {
                progress(L("Creating the extended display…"), video)
                let display = try makeVirtualDisplay(
                    video.width, video.height, preferences.displayScale, isCancelled)
                try display.waitForRegistration(isCancelled: isCancelled)
                try display.applyScale()
                lock.withLock { virtualDisplay = display }
                progress(L("Positioning the extended display…"), video)
                if !applyPlacement(.load(), expectedID: display.displayID) {
                    fputs("Otter: could not restore tablet placement\n", stderr)
                }
                return (display.displayID, video)
            } catch CaptureError.displayNotFound {
                fputs("Otter: extended display unavailable; mirroring this session\n", stderr)
            }
        }

        let mainID = CGMainDisplayID()
        let fitted = video.fitting(CGDisplayBounds(mainID).size)
        progress(
            mirrorFallback
                ? L("Couldn't create the extended display. Mirroring the Mac's screen instead…")
                : L("Preparing the Mac screen…"), fitted)
        return (mainID, fitted)
    }

    func applyPlacement(_ placement: TabletPlacement, expectedID: CGDirectDisplayID) -> Bool {
        lock.withLock {
            guard expectedID != 0, virtualDisplay?.displayID == expectedID else { return false }
            return DisplayArranger.place(virtualID: expectedID, placement: placement)
        }
    }

    func close() {
        let display = lock.withLock {
            defer { virtualDisplay = nil }
            return virtualDisplay
        }
        display?.destroy()
    }
}
