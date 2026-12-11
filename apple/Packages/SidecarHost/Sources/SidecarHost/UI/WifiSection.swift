import SwiftUI

/// Wi-Fi sharing controls: the on/off switch, the pairing invitation and its approval prompt,
/// and the list of paired tablets. Shown only in Wi-Fi mode.
struct WifiSection: View {
    @ObservedObject var wifi: WifiService
    let sharingEnabled: Bool
    var onSharingChange: (Bool) -> Void
    @State private var copied = false
    @State private var tabletToRevoke: PairedTablet?

    var body: some View {
        Section {
            Toggle(
                L("Wi-Fi sharing"),
                isOn: Binding(get: { sharingEnabled }, set: onSharingChange))
            Text(
                sharingEnabled
                    ? L("Paired tablets on this network can connect. Pause or turn this off to stop.")
                    : L("Turn this on to pair a tablet or let paired tablets connect.")
            )
            .font(.callout).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)

            if let problem = wifi.problem {
                Label(problem, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if wifi.isSharing && wifi.port != 0 {
                LabeledContent(L("Addresses"), value: wifi.addresses.joined(separator: "\n"))
                    .textSelection(.enabled)
                invitationControls
            }
            if wifi.activePeer != nil {
                Button(L("Disconnect Tablet"), systemImage: "xmark.circle") { wifi.disconnectActive() }
                    .buttonStyle(.bordered)
            }
            tabletList
        } header: {
            Text(L("Wi-Fi"))
        }
        .confirmationDialog(
            L("Remove this tablet?"),
            isPresented: Binding(get: { tabletToRevoke != nil }, set: { if !$0 { tabletToRevoke = nil } }),
            presenting: tabletToRevoke
        ) { tablet in
            Button(L("Remove"), role: .destructive) { wifi.revoke(tablet) }
        } message: { tablet in
            Text(String(format: L("%@ will be disconnected and must be paired again."), tablet.label))
        }
    }

    @ViewBuilder
    private var invitationControls: some View {
        if let invitation = wifi.invitation {
            if let pending = invitation.pending {
                VStack(alignment: .leading, spacing: 8) {
                    Text(String(format: L("Allow %@ to connect to this Mac?"), pending.label)).font(.headline)
                    Text(L("Approve only a tablet you're holding. It can show this Mac's screen and control it."))
                        .font(.callout).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack {
                        Button(L("Decline")) { wifi.decide(approve: false) }
                        Button(L("Allow")) { wifi.decide(approve: true) }.buttonStyle(.borderedProminent)
                    }
                }
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    Text(L("Copy this pairing code and paste it in Otter on the tablet."))
                        .font(.callout)
                    Text(invitation.text)
                        .font(.caption.monospaced())
                        .textSelection(.enabled)
                        .lineLimit(3)
                        .truncationMode(.middle)
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        let seconds = max(0, Int(invitation.expires.timeIntervalSince(context.date).rounded(.up)))
                        Text(String(format: L("Expires in %@ s"), "\(seconds)"))
                            .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                    }
                    HStack {
                        Button(copied ? L("Copied") : L("Copy Pairing Code"), systemImage: "doc.on.clipboard") {
                            wifi.copyInvitation()
                            copied = true
                        }
                        .buttonStyle(.borderedProminent)
                        Button(L("Cancel")) { wifi.cancelInvitation() }
                    }
                }
            }
        } else {
            Button(L("Pair a Tablet…"), systemImage: "plus.circle") {
                copied = false
                wifi.createInvitation()
            }
            .buttonStyle(.bordered)
            .help(L("Creates a pairing code that works once, for two minutes."))
        }
    }

    @ViewBuilder
    private var tabletList: some View {
        if wifi.tablets.isEmpty {
            Text(L("No paired tablets yet.")).font(.callout).foregroundStyle(.secondary)
        } else {
            ForEach(wifi.tablets) { tablet in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(tablet.label)
                        Text(
                            tablet.lastConnectedAt.map {
                                String(format: L("Last connected %@"), $0.formatted(date: .abbreviated, time: .shortened))
                            } ?? L("Not connected yet")
                        )
                        .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button(L("Remove…"), role: .destructive) { tabletToRevoke = tablet }
                        .accessibilityLabel(String(format: L("Remove %@"), tablet.label))
                }
            }
        }
    }
}
