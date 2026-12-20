import SwiftUI

/// Wi-Fi sharing controls: the on/off switch, USB-assisted pairing, served addresses with the
/// `#<last-octet>` shorthand, the interface override, the pairing invitation (QR and text) and
/// its approval prompt, and the list of paired tablets. Shown in every connection method.
struct WifiSection: View {
    struct Actions {
        var setSharing: (Bool) -> Void
        var setAutoPairUSB: (Bool) -> Void
        var setInterface: (String) -> Void
        var enableForUSBTablet: () -> Void
    }

    @ObservedObject var wifi: WifiService
    let settings: WifiSettings
    let actions: Actions
    @State private var copied = false
    @State private var tabletToRevoke: PairedTablet?
    @State private var interfaceChoices: [(name: String, address: String)] = []

    var body: some View {
        Section {
            Toggle(
                L("Wi-Fi sharing"),
                isOn: Binding(get: { settings.sharingEnabled }, set: actions.setSharing))
            Text(
                settings.sharingEnabled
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

            usbPairingControls
            Toggle(
                L("Auto-pair USB tablets for Wi-Fi"),
                isOn: Binding(get: { settings.autoPairUSB }, set: actions.setAutoPairUSB))
                .help(L("While Wi-Fi sharing is on, a tablet connected by USB gets Wi-Fi access without a pairing code."))

            if wifi.isSharing && wifi.port != 0 {
                addressList
                interfacePicker
                invitationControls
            }
            if wifi.activePeer != nil {
                Button(L("Disconnect Tablet"), systemImage: "xmark.circle") { wifi.disconnectActive() }
                    .buttonStyle(.bordered)
            }
            tabletList
            if settings.sharingEnabled {
                Text(L("Tablet can't find this Mac? Allow Otter in System Settings > Privacy & Security > Local Network, and let the firewall accept incoming connections for Otter. Then type the #number shown above on the tablet."))
                    .font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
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
    private var usbPairingControls: some View {
        if let pairing = wifi.usbPairing {
            VStack(alignment: .leading, spacing: 8) {
                switch pairing.phase {
                case .offered, .failed:
                    Text(String(format: L("%@ is connected by USB."), pairing.tabletLabel)).font(.headline)
                    if case .failed(let reason) = pairing.phase {
                        Label(reason, systemImage: "exclamationmark.triangle").foregroundStyle(.red)
                            .fixedSize(horizontal: false, vertical: true)
                    } else if pairing.alreadyPaired {
                        Text(L("A tablet with this name is already paired. Enabling again gives it a new Wi-Fi key."))
                            .font(.callout).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Button(L("Enable Wi-Fi for This Tablet"), systemImage: "wifi") { actions.enableForUSBTablet() }
                        .buttonStyle(.borderedProminent)
                        .help(L("Saves this Mac on the tablet so it can connect over Wi-Fi. Turns on Wi-Fi sharing."))
                case .waitingForSharing, .sending:
                    HStack {
                        ProgressView().controlSize(.small)
                        Text(String(format: L("Enabling Wi-Fi for %@…"), pairing.tabletLabel))
                    }
                case .stored:
                    Label(
                        String(format: L("%@ can now connect over Wi-Fi. Unplug the cable and choose Wi-Fi on the tablet."), pairing.tabletLabel),
                        systemImage: "checkmark.circle"
                    )
                    .foregroundStyle(.green)
                    .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    @ViewBuilder
    private var addressList: some View {
        let rows = wifi.addresses
        if rows.isEmpty {
            Text(settings.interface.isEmpty
                ? L("This Mac has no local network address. Connect it to Wi-Fi or Ethernet, or turn on Internet Sharing.")
                : L("The selected network interface isn't active. Choose Automatic or another interface."))
                .font(.callout).foregroundStyle(.red)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            LabeledContent(L("Addresses")) {
                VStack(alignment: .trailing, spacing: 2) {
                    ForEach(rows) { row in
                        HStack(spacing: 8) {
                            if let shorthand = row.shorthand {
                                Text(shorthand).font(.title3.monospacedDigit().bold())
                                    .foregroundStyle(Color.accentColor)
                            }
                            Text(row.full).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        .textSelection(.enabled)
                    }
                }
            }
            .help(L("On the tablet, type the #number or the full address to find this Mac."))
        }
    }

    private var interfacePicker: some View {
        Picker(
            L("Network interface"),
            selection: Binding(get: { settings.interface }, set: actions.setInterface)
        ) {
            Text(L("Automatic")).tag("")
            ForEach(interfaceChoices, id: \.name) { choice in
                Text("\(choice.name) · \(choice.address)").tag(choice.name)
            }
            if !settings.interface.isEmpty, !interfaceChoices.contains(where: { $0.name == settings.interface }) {
                Text(String(format: L("%@ (not active)"), settings.interface)).tag(settings.interface)
            }
        }
        .help(L("On a Mac with several networks, choose the one the tablet uses. Automatic skips VPN and virtual machine networks."))
        .onAppear { interfaceChoices = LocalNetworkPolicy.choices() }
        .onChange(of: wifi.port) { interfaceChoices = LocalNetworkPolicy.choices() }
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
                    Text(L("Enter these six digits on the tablet on the same network."))
                        .font(.callout)
                    Text(verbatim: invitation.formattedCode)
                        .font(.system(size: 38, weight: .bold, design: .monospaced))
                        .privacySensitive()
                    Text(L("Scan this code with Otter on the tablet, or copy the pairing code and paste it there."))
                        .font(.callout)
                        .fixedSize(horizontal: false, vertical: true)
                    if let qr = wifi.invitationQR {
                        Image(decorative: qr, scale: 1)
                            .interpolation(.none)
                            .resizable()
                            .frame(width: 220, height: 220)
                            .padding(8)
                            .background(Color.white)
                            .accessibilityLabel(L("Pairing QR code"))
                    }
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
