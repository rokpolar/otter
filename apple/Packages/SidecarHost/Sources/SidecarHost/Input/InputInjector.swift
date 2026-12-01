import ApplicationServices
import CoreGraphics
import Foundation

/// Turns TOUCH packets from the tablet into mouse/tablet events on the Mac,
/// mapped onto the display that is being streamed.
///
/// Pen strokes are posted as tablet-point events with pressure and tilt, and a
/// tablet-proximity event announces the pen (or its eraser end) before each
/// stroke — pressure-aware apps (Krita, GIMP, Photoshop, …) pick these up and
/// can auto-switch to the eraser tool.
///
/// Requires the Accessibility permission (prompted on first use).
final class InputInjector {
    private let targetDisplayID: CGDirectDisplayID
    private var isDown = false
    private var inProximity = false
    private var currentPointerType: Int64 = 0
    private var scroll = ScrollState()
    private let source = CGEventSource(stateID: .hidSystemState)

    private static var promptedForAccessibility = false

    // Arbitrary but stable identity so apps treat this as one tablet device.
    private static let deviceID: Int64 = 0x53_4D // "SM"
    /// NX_TABLET_CAPABILITY_* in IOKit's IOLLEvent.h: AbsX | AbsY | TiltX | TiltY | Pressure,
    /// exactly the axes the pen events carry.
    static let capabilityMask: Int64 = 0x0002 | 0x0004 | 0x0080 | 0x0100 | 0x0400

    init(targetDisplayID: CGDirectDisplayID) {
        self.targetDisplayID = targetDisplayID
    }

    func handle(_ touch: TouchMessage) {
        guard targetDisplayID != 0 else { return }
        ensureAccessibility()

        let bounds = CGDisplayBounds(targetDisplayID)
        guard !bounds.isEmpty else { return }
        let point = Self.displayPoint(x: touch.x, y: touch.y, in: bounds)
        let pressure = Double(touch.pressure) / 65535.0
        let isPen = touch.tool != .finger

        switch touch.action {
        case .down:
            if isPen {
                enterProximity(pointerType: touch.tool == .eraser ? 3 : 1, at: point)
            }
            isDown = true
            post(type: .leftMouseDown, at: point, touch: touch, pressure: pressure, isPen: isPen)
        case .move:
            if isDown {
                post(type: .leftMouseDragged, at: point, touch: touch, pressure: pressure, isPen: isPen)
            } else {
                post(type: .mouseMoved, at: point, touch: touch, pressure: 0, isPen: isPen)
            }
        case .up:
            isDown = false
            post(type: .leftMouseUp, at: point, touch: touch, pressure: 0, isPen: isPen)
            if isPen {
                exitProximity(at: point)
            }
        case .hover:
            if !isDown {
                post(type: .mouseMoved, at: point, touch: touch, pressure: 0, isPen: isPen)
            }
        }
    }

    /// Scrolls like a trackpad (continuous, with gesture and momentum phases) or right-clicks.
    func handle(_ gesture: GestureMessage) {
        guard targetDisplayID != 0 else { return }
        ensureAccessibility()
        let bounds = CGDisplayBounds(targetDisplayID)
        guard !bounds.isEmpty else { return }
        let point = Self.displayPoint(x: gesture.x, y: gesture.y, in: bounds)

        switch gesture.kind {
        case .secondaryClick:
            for type in [CGEventType.rightMouseDown, .rightMouseUp] {
                CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: .right)?
                    .post(tap: .cghidEventTap)
            }
        case .scroll:
            if gesture.phase == .began {
                // Scroll events go to the window under the cursor.
                CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?
                    .post(tap: .cghidEventTap)
            }
            guard let event = Self.scrollEvent(gesture, in: bounds, state: &scroll, source: source) else { return }
            event.location = point
            event.post(tap: .cghidEventTap)
        }
    }

    struct ScrollState {
        var restX = 0.0
        var restY = 0.0
        var inMomentum = false
    }

    // CGEventField raw values: kCGScrollWheelEventScrollPhase, kCGScrollWheelEventMomentumPhase
    static let scrollPhaseField = CGEventField(rawValue: 99)!
    static let momentumPhaseField = CGEventField(rawValue: 123)!

    /// Positive wheel values move the content down/right, so the content follows the finger.
    static func scrollEvent(
        _ gesture: GestureMessage, in bounds: CGRect, state: inout ScrollState, source: CGEventSource?
    ) -> CGEvent? {
        if gesture.phase == .began { state = ScrollState() }
        let x = Double(gesture.dx) * Double(bounds.width) / 65535 + state.restX
        let y = Double(gesture.dy) * Double(bounds.height) / 65535 + state.restY
        let wheelX = x.rounded(.towardZero)
        let wheelY = y.rounded(.towardZero)
        state.restX = x - wheelX
        state.restY = y - wheelY

        // CGScrollPhase: 1 began, 2 changed, 4 ended. CGMomentumScrollPhase: 1 begin, 2 continue, 3 end.
        let phases: (scroll: Int64, momentum: Int64)
        switch gesture.phase {
        case .began: phases = (1, 0)
        case .changed: phases = (2, 0)
        case .ended: phases = (4, 0)
        case .momentum:
            phases = (0, state.inMomentum ? 2 : 1)
            state.inMomentum = true
        case .momentumEnded:
            phases = (0, 3)
            state = ScrollState()
        }
        guard let event = CGEvent(
            scrollWheelEvent2Source: source, units: .pixel, wheelCount: 2,
            wheel1: Int32(wheelY), wheel2: Int32(wheelX), wheel3: 0
        ) else { return nil }
        event.setIntegerValueField(.scrollWheelEventIsContinuous, value: 1)
        event.setIntegerValueField(scrollPhaseField, value: phases.scroll)
        event.setIntegerValueField(momentumPhaseField, value: phases.momentum)
        return event
    }

    static func displayPoint(x: UInt16, y: UInt16, in bounds: CGRect) -> CGPoint {
        CGPoint(
            x: bounds.minX + max(0, bounds.width - 1) * CGFloat(x) / 65535,
            y: bounds.minY + max(0, bounds.height - 1) * CGFloat(y) / 65535
        )
    }

    /// Releases the button if the session ends mid-drag.
    func cancel() {
        if isDown {
            isDown = false
            let location = CGEvent(source: nil)?.location ?? .zero
            guard let event = CGEvent(
                mouseEventSource: source,
                mouseType: .leftMouseUp,
                mouseCursorPosition: location,
                mouseButton: .left
            ) else { return }
            event.post(tap: .cghidEventTap)
        }
        if inProximity {
            exitProximity(at: CGEvent(source: nil)?.location ?? .zero)
        }
    }

    // MARK: - Event posting

    private func post(type: CGEventType, at point: CGPoint, touch: TouchMessage, pressure: Double, isPen: Bool) {
        guard let event = CGEvent(
            mouseEventSource: source,
            mouseType: type,
            mouseCursorPosition: point,
            mouseButton: .left
        ) else { return }

        if isPen {
            // NSEvent.EventSubtype.tabletPoint = 1
            event.setIntegerValueField(.mouseEventSubtype, value: 1)
            event.setIntegerValueField(.tabletEventDeviceID, value: Self.deviceID)
            event.setDoubleValueField(.mouseEventPressure, value: pressure)
            event.setDoubleValueField(.tabletEventPointPressure, value: pressure)
            event.setDoubleValueField(.tabletEventTiltX, value: touch.tiltX)
            event.setDoubleValueField(.tabletEventTiltY, value: touch.tiltY)
            if isDown {
                event.setIntegerValueField(.tabletEventPointButtons, value: 1)
            }
        } else if pressure > 0 {
            event.setDoubleValueField(.mouseEventPressure, value: pressure)
        }
        event.post(tap: .cghidEventTap)
    }

    /// pointerType: 1 = pen tip, 3 = eraser (NX_TABLET_POINTER_*)
    private func enterProximity(pointerType: Int64, at point: CGPoint) {
        if inProximity && currentPointerType == pointerType { return }
        if inProximity {
            exitProximity(at: point) // tool flipped (pen <-> eraser)
        }
        postProximity(enter: 1, pointerType: pointerType, at: point)
        inProximity = true
        currentPointerType = pointerType
    }

    private func exitProximity(at point: CGPoint) {
        guard inProximity else { return }
        postProximity(enter: 0, pointerType: currentPointerType, at: point)
        inProximity = false
    }

    private func postProximity(enter: Int64, pointerType: Int64, at point: CGPoint) {
        Self.proximityEvent(enter: enter, pointerType: pointerType, at: point, source: source)?
            .post(tap: .cghidEventTap)
    }

    static func proximityEvent(
        enter: Int64, pointerType: Int64, at point: CGPoint, source: CGEventSource?
    ) -> CGEvent? {
        guard let event = CGEvent(
            mouseEventSource: source,
            mouseType: .mouseMoved,
            mouseCursorPosition: point,
            mouseButton: .left
        ) else { return nil }
        // NSEvent.EventSubtype.tabletProximity = 2
        event.setIntegerValueField(.mouseEventSubtype, value: 2)
        event.setIntegerValueField(.tabletProximityEventEnterProximity, value: enter)
        event.setIntegerValueField(.tabletProximityEventPointerType, value: pointerType)
        event.setIntegerValueField(.tabletProximityEventDeviceID, value: Self.deviceID)
        event.setIntegerValueField(.tabletProximityEventPointerID, value: 1)
        event.setIntegerValueField(.tabletProximityEventSystemTabletID, value: 0)
        event.setIntegerValueField(.tabletProximityEventCapabilityMask, value: Self.capabilityMask)
        return event
    }

    private func ensureAccessibility() {
        guard !Self.promptedForAccessibility else { return }
        Self.promptedForAccessibility = true
        if !AXIsProcessTrusted() {
            let options = ["AXTrustedCheckOptionPrompt": true] as CFDictionary
            _ = AXIsProcessTrustedWithOptions(options)
            fputs("SubMonitor: Accessibility permission needed for tablet input\n", stderr)
        }
    }
}
