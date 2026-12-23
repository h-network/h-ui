import SwiftUI

struct RootView: View {
    @Bindable var model: AppModel

    var body: some View {
        Group {
            switch model.phase {
            case .ready:
                #if os(iOS)
                AdaptiveMain(model: model)
                #else
                MainView(model: model)
                #endif
            default:
                StatusPane(model: model)
            }
        }
        .sheet(isPresented: $model.showConnect) { ConnectView(model: model) }
        .sheet(isPresented: $model.showHost) { HostView(model: model) }
        .task { model.start() }
    }
}

#if os(iOS)
/// iPhone gets the stack shell; iPad (regular width) the split view.
struct AdaptiveMain: View {
    @Bindable var model: AppModel
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        if sizeClass == .compact {
            if model.office != nil {
                TabView(selection: $model.section) {
                    PhoneMainView(model: model).tabItem { Label("Chat", systemImage: "bubble.left.and.bubble.right") }.tag(OfficeSection.chat)
                    if let feed = model.officeFeed, model.offers(.conversations) {
                        ConversationsView(feed: feed)
                            .tabItem { Label("Feed", systemImage: "text.bubble") }.tag(OfficeSection.conversations)
                    }
                    if let feed = model.officeFeed, model.offers(.alerts) {
                        NavigationStack { AlertsView(feed: feed).navigationTitle("Alerts").navigationBarTitleDisplayMode(.inline) }
                            .tabItem { Label("Alerts", systemImage: "bell.badge") }.tag(OfficeSection.alerts)
                            .badge(feed.unreadAlerts)
                    }
                    if let board = model.board, model.offers(.board) {
                        NavigationStack {
                            BoardView(board: board).navigationTitle("Ticket Board").navigationBarTitleDisplayMode(.inline)
                        }
                        .tabItem { Label("Board", systemImage: "rectangle.split.3x1") }.tag(OfficeSection.board)
                    }
                }
            } else {
                PhoneMainView(model: model)
            }
        } else {
            MainView(model: model)
        }
    }
}
#endif

struct MainView: View {
    @Bindable var model: AppModel
    @State private var quickControls = false
    @State private var compactColumn = NavigationSplitViewColumn.detail
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    #endif

    var body: some View {
        NavigationSplitView(preferredCompactColumn: $compactColumn) {
            StatusSidebar(model: model)
                .navigationSplitViewColumnWidth(min: 240, ideal: 270, max: 340)
        } detail: {
            Group {
                if model.office != nil, model.section == .board, model.offers(.board), let board = model.board {
                    BoardView(board: board)
                } else if model.office != nil, model.section == .conversations, model.offers(.conversations), let feed = model.officeFeed {
                    ConversationsView(feed: feed)
                } else if model.office != nil, model.section == .alerts, model.offers(.alerts), let feed = model.officeFeed {
                    AlertsView(feed: feed)
                } else {
                    ConversationView(model: model)
                }
            }
            .navigationTitle(model.section == .chat || model.office == nil ? model.agentName : model.section.title)
            .subtitle(model.section == .chat || model.office == nil ? model.statusLine : (model.office?.name ?? ""))
            .toolbar { if model.section == .chat || model.office == nil { toolbar } }
        }
        .inspector(isPresented: $model.showHistory) {
            HistoryInspector(model: model)
        }
        #if os(iOS)
        .sheet(isPresented: $model.showStatus) {
            NavigationStack {
                StatusSidebar(model: model)
                    .navigationTitle("Status")
                    .toolbarTitleDisplayMode(.inline)
                    .toolbar { Button("Done") { model.showStatus = false } }
            }
            .presentationDetents([.medium, .large])
        }
        #endif
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        #if os(iOS)
        if sizeClass == .compact {
            ToolbarItem(placement: .topBarLeading) {
                Button { model.showStatus = true } label: { PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState, face: false).frame(width: 34) }
                    .accessibilityLabel("Status")
            }
        }
        #endif
        ToolbarItemGroup(placement: .primaryAction) {
            if let snapshot = model.chat.snapshot {
                #if os(macOS)
                Menu {
                    Section("Applies on next prompt") {
                    ForEach(snapshot.providers, id: \.name) { provider in
                        Toggle(isOn: Binding(
                            get: { snapshot.selectedProvider == provider.name },
                            set: { if $0 { model.change("cli", .string(provider.name)) } })) {
                            Text(Brand.displayName(provider.name))
                        }
                        .disabled(!(provider.installed && provider.available))
                    }
                    }
                } label: {
                    HStack(spacing: 5) {
                        Circle().fill(Brand.cli(snapshot.selectedProvider)).frame(width: 8, height: 8)
                        Text(snapshot.selectedProvider.map(Brand.displayName) ?? "No CLI")
                    }
                }
                .disabled(!model.actions.contains("cli"))
                .help("CLI for the next prompt")

                #endif

                Button { quickControls.toggle() } label: { Label("Quick Controls", systemImage: "slider.horizontal.3") }
                    .help("Model, effort, memory and activity")
                    .popover(isPresented: $quickControls, arrowEdge: .bottom) { QuickControls(model: model) }
            }
            if Dictation.available {
                Button { Dictation.start() } label: { Label("Dictate", systemImage: "mic") }
                    .help("Dictate (⌥Space)")
            }
            #if os(macOS)
            Button { model.showHistory.toggle() } label: { Label("History", systemImage: "clock") }
                .help("Show or hide history (⇧⌘H)")
            #endif
            if model.isWorking {
                Button { model.stop() } label: { Label("Stop", systemImage: "stop.fill") }
                    .labelStyle(.titleAndIcon)
                    .buttonStyle(.borderedProminent)
                    .tint(.red)
                    .help("Stop the run (⌘.)")
            }
        }
    }
}

extension AppModel {
    /// "Connected · claude-opus-4 · High effort"
    var statusLine: String {
        guard case .ready = phase else { return host }
        return "Connected · \(modelTitle) · \(effortTitle)"
    }
}

/// Native page for what is not a conversation yet: set-up, connecting, and failures.
struct StatusPane: View {
    @Bindable var model: AppModel

    var body: some View {
        VStack(spacing: 16) {
            switch model.phase {
            case .connecting(let host):
                PillMascot(cli: nil, state: .working).frame(width: 84)
                ProgressView()
                Text("Connecting to \(host)…").font(.title3)
            case .needsSetup:
                ContentUnavailableView {
                    Label(ConnectionState.needsSetup.title, systemImage: "capsule.lefthalf.filled")
                } description: {
                    Text(ConnectionState.needsSetup.detail)
                } actions: {
                    Button("Connect…") { model.showConnect = true }.keyboardShortcut(.defaultAction)
                }
            case .failed(let state):
                ContentUnavailableView {
                    Label(state.title, systemImage: symbol(state))
                } description: {
                    Text(state.detail)
                } actions: {
                    if state != .unauthorised, state != .revoked { Button("Retry") { model.connect() }.keyboardShortcut(.defaultAction) }
                    Button(state == .revoked ? "Connect…" : "Edit Connection…") { model.openConnect() }
                    Button("Disconnect", role: .destructive) { model.forget() }
                }
            case .ready:
                EmptyView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func symbol(_ state: ConnectionState) -> String {
        switch state {
        case .untrustedCertificate, .pinMismatch: return "lock.trianglebadge.exclamationmark"
        case .unauthorised: return "key"
        case .revoked: return "key.slash"
        case .unreachable: return "wifi.exclamationmark"
        default: return "exclamationmark.triangle"
        }
    }
}

struct ConnectView: View {
    @Bindable var model: AppModel
    @State private var server = ""
    @State private var token = ""
    @State private var pin = ""
    @State private var code = ""
    @State private var pasted = ""
    @State private var mode = Mode.pair
    @State private var scanning = false
    @State private var working = false
    @State private var problem: String?
    @Environment(\.dismiss) private var dismiss

    private enum Mode: String, CaseIterable { case pair = "Pair with code", token = "Use a token" }

    private var canSubmit: Bool {
        if working { return false }
        return mode == .pair ? (!server.isEmpty && CertificatePin.normalize(pin) != nil && PairingCode.normalize(code) != nil)
                             : (!server.isEmpty && !token.isEmpty)
    }

    private var secure: Bool { server.lowercased().hasPrefix("https://") || (!server.contains("://") && !server.isEmpty) }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                IconTile(size: 52)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Connect to h-agent").font(.headline)
                    Text("One agent, one session. Credentials are stored in the system Keychain.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .padding(18)
            Divider()

            Picker("Method", selection: $mode) {
                ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding(.horizontal, 18).padding(.top, 14)

            VStack(alignment: .leading, spacing: 12) {
                if mode == .pair {
                    if QRScanner.isAvailable {
                        Button { scanning = true } label: { Label("Scan QR code", systemImage: "qrcode.viewfinder").frame(maxWidth: .infinity) }
                            .buttonStyle(.bordered).controlSize(.large)
                    }
                    labeled("Pairing") {
                        TextField("Paste the pairing JSON (optional)", text: $pasted, axis: .vertical)
                            .labelsHidden().textFieldStyle(.plain).font(.system(.caption, design: .monospaced)).lineLimit(1...3)
                            .autocorrectionDisabled()
                            .fieldSurface()
                            .onChange(of: pasted) { fillFromPasted() }
                    }
                }
                labeled("Server URL") {
                    HStack {
                        TextField("Server URL", text: $server, prompt: Text("https://agent.local:8443"))
                            .labelsHidden().textFieldStyle(.plain).font(.system(.body, design: .monospaced)).autocorrectionDisabled()
                        if secure { Text("TLS").font(.caption2.weight(.semibold)).foregroundStyle(.green) }
                    }
                    .fieldSurface()
                }
                if mode == .token {
                labeled("Token") {
                    HStack {
                        SecureField("Token", text: $token).labelsHidden().textFieldStyle(.plain)
                        Text("Keychain").font(.caption).foregroundStyle(.tertiary)
                    }
                    .fieldSurface()
                }
                }
                if mode == .pair {
                    labeled("Code") {
                        HStack {
                            TextField("ABCDE-FGHJK", text: $code).labelsHidden().textFieldStyle(.plain)
                                .font(.system(.body, design: .monospaced)).autocorrectionDisabled()
                                #if os(iOS)
                                .textInputAutocapitalization(.characters)
                                #endif
                            if !code.isEmpty {
                                Text(PairingCode.normalize(code) == nil ? "10 characters" : "ok").font(.caption2.weight(.semibold))
                                    .foregroundStyle(PairingCode.normalize(code) == nil ? Color.orange : Color.green)
                            }
                        }
                        .fieldSurface()
                    }
                }
                if secure || mode == .pair {
                    labeled("Pin") {
                        HStack {
                            TextField(mode == .pair ? "Certificate SHA-256 (required)" : "Certificate SHA-256 (optional)", text: $pin)
                                .labelsHidden().textFieldStyle(.plain).font(.system(.caption, design: .monospaced)).autocorrectionDisabled()
                            if !pin.isEmpty { Text(CertificatePin.normalize(pin) == nil ? "invalid" : "pinned")
                                .font(.caption2.weight(.semibold)).foregroundStyle(CertificatePin.normalize(pin) == nil ? Color.red : Color.green) }
                        }
                        .fieldSurface()
                    }
                }
                labeled("Notifications") {
                    VStack(alignment: .leading, spacing: 6) {
                        Toggle("Notify when the agent finishes or needs input", isOn: $model.notificationsEnabled)
                        Toggle("Show a short preview of the reply", isOn: $model.notificationPreview)
                            .disabled(!model.notificationsEnabled)
                    }
                }
                Label {
                    Text("The app connects to the agent directly over URLSession and shows replies with native views. No web content is loaded.")
                        .font(.caption).foregroundStyle(.secondary)
                } icon: {
                    Image(systemName: "info.circle").foregroundStyle(.secondary)
                }
                .padding(10)
                .background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                if let text = problem ?? model.connectMessage {
                    Label(text, systemImage: "exclamationmark.circle").foregroundStyle(.red).font(.callout)
                }
            }
            .padding(18)

            Divider()
            HStack {
                BrandWordmark()
                Spacer()
                if model.profile != nil || model.phase != .needsSetup {
                    Button("Cancel", role: .cancel) { model.showConnect = false; dismiss() }.keyboardShortcut(.cancelAction)
                }
                Button { submit() } label: {
                    if working { ProgressView().controlSize(.small) } else { Label(mode == .pair ? "Pair" : "Connect", systemImage: "return") }
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(.borderedProminent)
                .disabled(!canSubmit)
            }
            .padding(14)
        }
        #if os(macOS)
        .frame(width: 480)
        #else
        .frame(maxHeight: .infinity, alignment: .top)
        .presentationDetents([.large])
        #endif
        .interactiveDismissDisabled(model.profile == nil)
        #if os(iOS)
        .fullScreenCover(isPresented: $scanning) {
            ZStack(alignment: .topTrailing) {
                QRScanner { text in
                    scanning = false
                    pasted = text
                    fillFromPasted()
                    if canSubmit { submit() }
                }
                .ignoresSafeArea()
                Button("Cancel") { scanning = false }.buttonStyle(.borderedProminent).padding()
            }
        }
        #endif
        .onAppear {
            server = model.profile?.server.absoluteString ?? Preferences.lastServer
            pin = model.profile?.pin ?? Preferences.lastPin
        }
        .onDisappear { model.connectMessage = nil }
    }

    /// Fills the fields from a pasted or scanned pairing JSON. The text is cleared once it is read.
    private func fillFromPasted() {
        guard !pasted.isEmpty else { return }
        do {
            let invite = try Pairing.parseQR(pasted)
            server = invite.server.absoluteString
            pin = invite.pin
            code = invite.code
            problem = nil
            pasted = ""
        } catch let failure as PairingError {
            if pasted.contains("}") { problem = failure.message }
        } catch {}
    }

    private func submit() {
        problem = nil
        if mode == .token {
            working = true
            Task {
                defer { working = false }
                problem = await model.saveConnection(server: server, token: token, pin: pin)
                if problem == nil { token = ""; pin = "" }
            }
            return
        }
        working = true
        Task {
            defer { working = false }
            do {
                let invite = PairingInvite(server: try Pairing.origin(server), pin: CertificatePin.normalize(pin) ?? "",
                                           code: PairingCode.normalize(code) ?? "")
                problem = await model.pair(invite)
                if problem == nil { code = ""; pin = "" }
            } catch let failure as PairingError {
                problem = failure.message
            } catch {
                problem = "Pairing failed."
            }
        }
    }

    private func labeled<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        HStack(alignment: .center, spacing: 12) {
            Text(title).foregroundStyle(.secondary).frame(width: 96, alignment: .trailing)
            content()
        }
    }
}

private extension View {
    func fieldSurface() -> some View {
        padding(.horizontal, 8).padding(.vertical, 5)
            .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).stroke(.quaternary))
    }
}
