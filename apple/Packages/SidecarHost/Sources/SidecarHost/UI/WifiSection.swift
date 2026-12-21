import SwiftUI

/// Wi-Fi sharing controls rendered as Otter Studio cards.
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
        VStack(alignment: .leading, spacing: 16) {
            OtterCard(title: L("Wi-Fi"), icon: "wifi") {
                HStack(alignment: .center) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(L("Wi-Fi sharing"))
                            .font(.callout.weight(.semibold))
                            .foregroundStyle(OtterTheme.textPrimary)
                        Text(
                            settings.sharingEnabled
                                ? L("Paired tablets on this network can connect. Pause or turn this off to stop.")
                                : L("Turn this on to pair a tablet or let paired tablets connect.")
                        )
                        .font(.caption)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer()
                    Toggle(
                        L("Wi-Fi sharing"),
                        isOn: Binding(get: { settings.sharingEnabled }, set: actions.setSharing)
                    )
                    .labelsHidden()
                    .toggleStyle(.switch)
                }

                if let problem = wifi.problem {
                    Label(problem, systemImage: "exclamationmark.triangle.fill")
                        .font(.callout)
                        .foregroundStyle(OtterTheme.statusError)
                        .fixedSize(horizontal: false, vertical: true)
                }

                usbPairingControls

                Divider().overlay(OtterTheme.border.opacity(0.6))

                Toggle(
                    L("Auto-pair USB tablets for Wi-Fi"),
                    isOn: Binding(get: { settings.autoPairUSB }, set: actions.setAutoPairUSB)
                )
                .font(.callout)
                .help(L("While Wi-Fi sharing is on, a tablet connected by USB gets Wi-Fi access without a pairing code."))

                if wifi.activePeer != nil {
                    Button {
                        wifi.disconnectActive()
                    } label: {
                        Label(L("Disconnect Tablet"), systemImage: "xmark.circle")
                    }
                    .buttonStyle(OtterSecondaryButtonStyle())
                }
            }

            if wifi.isSharing && wifi.port != 0 {
                OtterCard(title: L("Addresses"), icon: "network") {
                    addressList
                    Divider().overlay(OtterTheme.border.opacity(0.6))
                    interfacePicker
                }

                OtterCard(title: L("Pair a Tablet…"), icon: "qrcode") {
                    invitationControls
                }
            }

            OtterCard(title: L("Tablet"), icon: "ipad.landscape") {
                tabletList
                if settings.sharingEnabled {
                    Text(L("Tablet can't find this Mac? Allow Otter in System Settings > Privacy & Security > Local Network, and let the firewall accept incoming connections for Otter. Then type the #number shown above on the tablet."))
                        .font(.caption)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 4)
                }
            }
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
                    Text(String(format: L("%@ is connected by USB."), pairing.tabletLabel))
                        .font(.callout.weight(.semibold))
                        .foregroundStyle(OtterTheme.textPrimary)
                    if case .failed(let reason) = pairing.phase {
                        Label(reason, systemImage: "exclamationmark.triangle")
                            .font(.caption)
                            .foregroundStyle(OtterTheme.statusError)
                            .fixedSize(horizontal: false, vertical: true)
                    } else if pairing.alreadyPaired {
                        Text(L("A tablet with this name is already paired. Enabling again gives it a new Wi-Fi key."))
                            .font(.caption)
                            .foregroundStyle(OtterTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Button {
                        actions.enableForUSBTablet()
                    } label: {
                        Label(L("Enable Wi-Fi for This Tablet"), systemImage: "wifi")
                    }
                    .buttonStyle(OtterPrimaryButtonStyle())
                    .help(L("Saves this Mac on the tablet so it can connect over Wi-Fi. Turns on Wi-Fi sharing."))
                case .waitingForSharing, .sending:
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text(String(format: L("Enabling Wi-Fi for %@…"), pairing.tabletLabel))
                            .font(.callout)
                    }
                case .stored:
                    Label(
                        String(format: L("%@ can now connect over Wi-Fi. Unplug the cable and choose Wi-Fi on the tablet."), pairing.tabletLabel),
                        systemImage: "checkmark.circle.fill"
                    )
                    .font(.callout)
                    .foregroundStyle(OtterTheme.statusStreaming)
                    .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(OtterTheme.accentSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(OtterTheme.accentBorder, lineWidth: 1)
            )
        }
    }

    @ViewBuilder
    private var addressList: some View {
        let rows = wifi.addresses
        if rows.isEmpty {
            Text(settings.interface.isEmpty
                ? L("This Mac has no local network address. Connect it to Wi-Fi or Ethernet, or turn on Internet Sharing.")
                : L("The selected network interface isn't active. Choose Automatic or another interface."))
                .font(.callout)
                .foregroundStyle(OtterTheme.statusError)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(rows) { row in
                    HStack(spacing: 10) {
                        if let shorthand = row.shorthand {
                            Text(shorthand)
                                .font(.title3.weight(.bold).monospacedDigit())
                                .foregroundStyle(OtterTheme.accent)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 4)
                                .background(OtterTheme.accentSoft, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .strokeBorder(OtterTheme.accentBorder, lineWidth: 1)
                                )
                        }
                        Text(row.full)
                            .font(.callout.monospacedDigit())
                            .foregroundStyle(OtterTheme.textPrimary)
                        Spacer()
                    }
                    .textSelection(.enabled)
                }
            }
            .help(L("On the tablet, type the #number or the full address to find this Mac."))
        }
    }

    private var interfacePicker: some View {
        HStack {
            Text(L("Network interface"))
                .font(.callout.weight(.medium))
                .foregroundStyle(OtterTheme.textPrimary)
            Spacer()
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
            .labelsHidden()
            .frame(maxWidth: 260)
        }
        .help(L("On a Mac with several networks, choose the one the tablet uses. Automatic skips VPN and virtual machine networks."))
        .onAppear { interfaceChoices = LocalNetworkPolicy.choices() }
        .onChange(of: wifi.port) { interfaceChoices = LocalNetworkPolicy.choices() }
    }

    @ViewBuilder
    private var invitationControls: some View {
        if let invitation = wifi.invitation {
            if let pending = invitation.pending {
                VStack(alignment: .leading, spacing: 10) {
                    Text(String(format: L("Allow %@ to connect to this Mac?"), pending.label))
                        .font(.headline)
                        .foregroundStyle(OtterTheme.textPrimary)
                    Text(L("Approve only a tablet you're holding. It can show this Mac's screen and control it."))
                        .font(.callout)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 10) {
                        Button(L("Decline")) { wifi.decide(approve: false) }
                            .buttonStyle(OtterSecondaryButtonStyle())
                        Button(L("Allow")) { wifi.decide(approve: true) }
                            .buttonStyle(OtterPrimaryButtonStyle())
                    }
                }
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(OtterTheme.accentSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(OtterTheme.accent, lineWidth: 1.5)
                )
            } else {
                VStack(alignment: .leading, spacing: 12) {
                    Text(L("Enter these six digits on the tablet on the same network."))
                        .font(.callout)
                        .foregroundStyle(OtterTheme.textSecondary)
                    HStack {
                        Text(verbatim: invitation.formattedCode)
                            .font(.system(size: 38, weight: .bold, design: .monospaced))
                            .foregroundStyle(OtterTheme.accent)
                            .privacySensitive()
                        Spacer()
                        TimelineView(.periodic(from: .now, by: 1)) { context in
                            let seconds = max(0, Int(invitation.expires.timeIntervalSince(context.date).rounded(.up)))
                            Text(String(format: L("Expires in %@ s"), "\(seconds)"))
                                .font(.caption.weight(.semibold).monospacedDigit())
                                .foregroundStyle(OtterTheme.textSecondary)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(OtterTheme.surface, in: Capsule())
                                .overlay(Capsule().strokeBorder(OtterTheme.border, lineWidth: 1))
                        }
                    }
                    .padding(14)
                    .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .strokeBorder(OtterTheme.accentBorder, lineWidth: 1)
                    )

                    Text(L("Scan this code with Otter on the tablet, or copy the pairing code and paste it there."))
                        .font(.caption)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)

                    HStack(alignment: .top, spacing: 16) {
                        if let qr = wifi.invitationQR {
                            Image(decorative: qr, scale: 1)
                                .interpolation(.none)
                                .resizable()
                                .frame(width: 196, height: 196)
                                .padding(10)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                                        .strokeBorder(OtterTheme.border, lineWidth: 1)
                                )
                                .accessibilityLabel(L("Pairing QR code"))
                        }
                        VStack(alignment: .leading, spacing: 10) {
                            Text(invitation.text)
                                .font(.caption.monospaced())
                                .foregroundStyle(OtterTheme.textSecondary)
                                .textSelection(.enabled)
                                .lineLimit(4)
                                .truncationMode(.middle)
                                .padding(10)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                            HStack(spacing: 8) {
                                Button {
                                    wifi.copyInvitation()
                                    copied = true
                                } label: {
                                    Label(copied ? L("Copied") : L("Copy Pairing Code"), systemImage: "doc.on.clipboard")
                                }
                                .buttonStyle(OtterPrimaryButtonStyle())
                                Button(L("Cancel")) { wifi.cancelInvitation() }
                                    .buttonStyle(OtterSecondaryButtonStyle())
                            }
                        }
                    }
                }
            }
        } else {
            Button {
                copied = false
                wifi.createInvitation()
            } label: {
                Label(L("Pair a Tablet…"), systemImage: "plus.circle.fill")
            }
            .buttonStyle(OtterPrimaryButtonStyle())
            .help(L("Creates a pairing code that works once, for two minutes."))
        }
    }

    @ViewBuilder
    private var tabletList: some View {
        if wifi.tablets.isEmpty {
            Text(L("No paired tablets yet."))
                .font(.callout)
                .foregroundStyle(OtterTheme.textSecondary)
        } else {
            VStack(spacing: 8) {
                ForEach(wifi.tablets) { tablet in
                    HStack(spacing: 12) {
                        Image(systemName: "ipad.landscape")
                            .font(.title3)
                            .foregroundStyle(OtterTheme.accent)
                            .frame(width: 28)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(tablet.label)
                                .font(.callout.weight(.semibold))
                                .foregroundStyle(OtterTheme.textPrimary)
                            Text(
                                tablet.lastConnectedAt.map {
                                    String(format: L("Last connected %@"), $0.formatted(date: .abbreviated, time: .shortened))
                                } ?? L("Not connected yet")
                            )
                            .font(.caption)
                            .foregroundStyle(OtterTheme.textSecondary)
                        }
                        Spacer()
                        Button(L("Remove…"), role: .destructive) { tabletToRevoke = tablet }
                            .buttonStyle(OtterSecondaryButtonStyle())
                            .accessibilityLabel(String(format: L("Remove %@"), tablet.label))
                    }
                    .padding(10)
                    .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
            }
        }
    }
}
