import SwiftUI

struct RootView: View {
    @Bindable var model: AppModel

    var body: some View {
        Group {
            switch model.phase {
            case .ready:
                MainView(model: model)
            default:
                StatusPane(model: model)
            }
        }
        .sheet(isPresented: $model.showConnect) {
            ConnectView(model: model)
        }
        .task { model.start() }
    }
}

struct MainView: View {
    @Bindable var model: AppModel

    var body: some View {
        NavigationSplitView {
            List(SidebarItem.allCases, selection: $model.selection) { item in
                Label(item.title, systemImage: item.symbol).tag(item)
            }
            .navigationSplitViewColumnWidth(min: 150, ideal: 180, max: 240)
        } detail: {
            detail
                .navigationTitle(model.selection.title)
                .subtitle(model.subtitle)
                .toolbar { toolbar }
        }
        .inspector(isPresented: Binding(
            get: { model.showInspector && model.selection == .conversation },
            set: { model.showInspector = $0 })) {
            InspectorView(model: model)
        }
    }

    @ViewBuilder
    private var detail: some View {
        switch model.selection {
        case .conversation: ConversationView(model: model)
        case .history: HistoryView(model: model)
        case .usage: UsageView(model: model)
        case .host: HostView(model: model)
        }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            if model.isWorking {
                Button { model.stop() } label: { Label("Stop", systemImage: "stop.fill") }
                    .help("Stop the run")
            }
        }
        ToolbarItem(placement: .primaryAction) {
            if model.selection == .conversation {
                Button { model.showInspector.toggle() } label: { Label("Inspector", systemImage: "sidebar.trailing") }
                .help("Show or hide the inspector")
            }
        }
    }
}

/// Native page for what is not a conversation yet: set-up, connecting, and failures.
struct StatusPane: View {
    @Bindable var model: AppModel

    var body: some View {
        VStack(spacing: 16) {
            switch model.phase {
            case .connecting(let host):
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
                    if state != .unauthorised { Button("Retry") { model.connect() }.keyboardShortcut(.defaultAction) }
                    Button("Edit Connection…") { model.showConnect = true }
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
        case .untrustedCertificate: return "lock.trianglebadge.exclamationmark"
        case .unauthorised: return "key"
        case .unreachable: return "wifi.exclamationmark"
        default: return "exclamationmark.triangle"
        }
    }
}

struct ConnectView: View {
    @Bindable var model: AppModel
    @State private var server = ""
    @State private var token = ""
    @State private var problem: String?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Connect to an h-agent").font(.headline)
            Form {
                TextField("Server address", text: $server, prompt: Text("https://agent.example.org"))
                    .autocorrectionDisabled()
                SecureField("Access token", text: $token)
            }
            .formStyle(.columns)
            Text("The address and token are stored in the Keychain. The token is used only by the app.")
                .font(.caption).foregroundStyle(.secondary)
            if let text = problem ?? model.connectMessage {
                Label(text, systemImage: "exclamationmark.circle").foregroundStyle(.red).font(.callout)
            }
            HStack {
                Spacer()
                if model.profile != nil || model.phase != .needsSetup {
                    Button("Cancel", role: .cancel) { model.showConnect = false; dismiss() }
                        .keyboardShortcut(.cancelAction)
                }
                Button("Connect") {
                    problem = model.saveConnection(server: server, token: token)
                    if problem == nil { token = "" }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(server.isEmpty || token.isEmpty)
            }
        }
        .padding(20)
        .frame(width: 420)
        .interactiveDismissDisabled(model.profile == nil)
        .onAppear { server = model.profile?.server.absoluteString ?? "" }
        .onDisappear { model.connectMessage = nil }
    }
}
