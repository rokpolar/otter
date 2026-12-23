import Foundation

/// What the session has been through, beyond its latest snapshot. The session retries by itself,
/// so a dropped tablet shows as `.waiting` a moment later; without this the window would forget
/// that a connection was lost.
struct ConnectionMemory: Equatable {
    /// The link a streaming tablet dropped from, until it returns or the user moves on.
    private(set) var lostLink: TransportMode?
    /// Why the last attempt failed, until one gets through.
    private(set) var problem: String?
    /// A settings change is restarting a live session.
    private(set) var isRestarting = false

    mutating func observe(from old: SessionSnapshot, to new: SessionSnapshot) {
        switch new.state {
        case .connected:
            self = Self(isRestarting: isRestarting)
        case .streaming:
            self = Self()
        case .waiting, .error:
            if old.state == .streaming { lostLink = old.link ?? .aoa }
            if new.state == .error {
                problem = new.detail
                isRestarting = false
            }
        }
    }

    mutating func restart(from state: ConnectionState) {
        self = Self(isRestarting: state == .connected || state == .streaming)
    }

    mutating func translateProblem(_ translate: (String) -> String) { problem = problem.map(translate) }
    mutating func forgetLost() { lostLink = nil }
    mutating func restartTookTooLong() { isRestarting = false }
    mutating func reset() { self = Self() }

    private init(isRestarting: Bool) { self.isRestarting = isRestarting }
    init() {}
}

/// The step the main window and the menu bar show, and the sentence that says it.
struct HostStatus: Equatable {
    enum Step: Equatable {
        case permission
        case waiting
        case pairing(InvitationBook.Open)
        case asking(String)
        case connecting
        case live
        case paused
        case lost(TransportMode)
        /// Otter stopped and needs the user before it can go on.
        case failed
    }

    struct Input {
        var snapshot = SessionSnapshot()
        var memory = ConnectionMemory()
        var isRunning = true
        var screenAllowed = true
        /// The permission was asked for, but macOS hasn't given it to this process.
        var askedForScreen = false
        var inputAllowed = true
        var invitation: InvitationBook.Open?
        var wifiProblem: String?
        var mode = DisplayMode.extend
        var side = DisplayPosition.right
        /// The screen the tablet sits next to.
        var neighbor = "Mac"
    }

    let step: Step
    let title: String
    /// Only something to do, or what allowing means.
    var hint: String?
    /// The link and the picture being sent, while live.
    var facts: String?
    /// What the tablet really shows: mirroring when the extended display couldn't be created.
    var mode: DisplayMode
    var needsInputPermission = false
    var isCongested = false

    init(_ input: Input) {
        let snapshot = input.snapshot
        let isLive = input.isRunning && snapshot.state == .streaming
        mode = isLive ? (snapshot.displayID == 0 ? .mirror : .extend) : input.mode

        guard input.screenAllowed else {
            step = .permission
            title = L("Allow screen recording")
            hint = input.askedForScreen ? L("Already allowed? Quit Otter and open it again.") : nil
            return
        }
        if let pending = input.invitation?.pending {
            step = .asking(pending.label)
            title = String(format: L("Connect “%@”?"), pending.label)
            hint = L("It will be able to see and control this Mac.")
            return
        }
        guard input.isRunning else {
            if snapshot.state == .error {
                step = .failed
                title = L("Check the connection")
                hint = snapshot.detail
            } else {
                step = .paused
                title = L("Paused")
            }
            return
        }
        if isLive {
            step = .live
            facts = Self.facts(snapshot)
            if snapshot.wifiCongested, (snapshot.video?.bitrateMbps ?? 0) > 4 {
                isCongested = true
                title = L("Wi-Fi is slow")
                return
            }
            let trimmedName = snapshot.tabletName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            title = trimmedName.isEmpty ? L("Tablet") : trimmedName
            if input.mode == .extend, mode == .mirror {
                hint = L("Couldn't create an extended display, so the tablet is mirroring.")
            } else if !input.inputAllowed {
                needsInputPermission = true
                hint = L("Touch and pen need Accessibility permission.")
            }
            return
        }
        if snapshot.state == .connected || (snapshot.state == .waiting && input.memory.isRestarting) {
            step = .connecting
            title = L("Sending the screen to the tablet")
            let openTablet = L("Open Otter on the tablet. If it asks which app to use, choose Otter…")
            hint = snapshot.detail == openTablet ? openTablet : nil
            return
        }
        if let invitation = input.invitation {
            step = .pairing(invitation)
            title = L("Enter these numbers on the tablet")
            return
        }
        if let link = input.memory.lostLink {
            step = .lost(link)
            title = L("Lost the connection to the tablet")
            hint = link == .wifi ? L("Check Wi-Fi on both devices.") : L("Check the cable.")
            return
        }
        step = .waiting
        title = L("Waiting for a tablet")
        hint = input.wifiProblem ?? input.memory.problem ?? L("Plug in a USB-C cable or create a code.")
    }

    static func sideTitle(_ side: DisplayPosition, of neighbor: String) -> String {
        let format: String
        switch side {
        case .left: format = L("The tablet is to the left of %@")
        case .right: format = L("The tablet is to the right of %@")
        case .above: format = L("The tablet is above %@")
        case .below: format = L("The tablet is below %@")
        }
        return String(format: format, neighbor)
    }

    static func factItems(_ snapshot: SessionSnapshot) -> [String] {
        [
            snapshot.link.map { $0 == .wifi ? L("Wi-Fi") : L("USB cable") },
            snapshot.video?.resolutionLabel,
            "\(snapshot.measuredFps) fps",
        ].compactMap { $0 }
    }

    static func facts(_ snapshot: SessionSnapshot) -> String {
        factItems(snapshot).joined(separator: "  ")
    }
}

/// The main window's three-way choice between low delay and a sharp picture. Each is a bitrate;
/// Settings shows the number.
enum StreamPriority: CaseIterable {
    case pen, balance, sharp

    var title: String {
        switch self {
        case .pen: return L("Fast writing")
        case .balance: return L("Balanced")
        case .sharp: return L("Sharp picture")
        }
    }

    var bitrate: BitrateChoice {
        switch self {
        case .pen: return .mbps8
        case .balance: return .mbps18
        case .sharp: return .mbps30
        }
    }

    /// The nearest choice to a bitrate. "Match the tablet" is what the tablet asked for once it is
    /// connected, and 18 Mbps, the tablet app's own default, before that.
    init(_ choice: BitrateChoice, streaming: Int?) {
        switch choice.value ?? streaming ?? 18 {
        case ..<13: self = .pen
        case ..<24: self = .balance
        default: self = .sharp
        }
    }
}
