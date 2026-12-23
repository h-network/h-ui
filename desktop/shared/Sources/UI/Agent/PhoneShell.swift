#if os(iOS)
import SwiftUI

/// iPhone: a navigation stack with the conversation, and sheets for status and
/// controls (the sidebar's content) and history.
struct PhoneMainView: View {
    @Bindable var model: AppModel
    @State private var confirmDisconnect = false

    var body: some View {
        NavigationStack {
            ConversationView(model: model)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button { model.showStatus = true } label: { Image(systemName: "sidebar.left") }
                            .accessibilityLabel("Status and controls")
                    }
                    ToolbarItem(placement: .principal) {
                        if let feed = model.officeFeed {
                            Menu {
                                ForEach(feed.colleagues, id: \.name) { agent in
                                    Button { model.openChat(with: agent.name) } label: {
                                        Label("\(agent.name) · \(agent.presenceWord)", systemImage: agent.name == model.agentName ? "checkmark" : "person")
                                    }
                                }
                            } label: { Title(model: model) }
                                .buttonStyle(.plain)
                                .accessibilityHint("Choose a colleague to talk to")
                        } else {
                            Title(model: model)
                        }
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            Button { model.openConnect() } label: { Label("Pair new device / Edit connection…", systemImage: "qrcode.viewfinder") }
                            Button { model.showHost = true } label: { Label("Host details", systemImage: "server.rack") }
                            Divider()
                            Button(role: .destructive) { confirmDisconnect = true } label: { Label("Disconnect…", systemImage: "xmark.circle") }
                        } label: { Image(systemName: "ellipsis.circle") }
                            .accessibilityLabel("Connection")
                    }
                }
        }
        .confirmationDialog("Remove this server and its saved token from this device?", isPresented: $confirmDisconnect, titleVisibility: .visible) {
            Button("Disconnect", role: .destructive) { model.forget() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("The host still lists this device until you revoke it there (h-agent pair --devices, then --revoke). The app cannot revoke itself.")
        }
        .sheet(isPresented: $model.showStatus) { PhoneStatusSheet(model: model) }
        .sheet(isPresented: $model.showHistory) { PhoneHistorySheet(model: model) }
    }

    private struct Title: View {
        let model: AppModel

        var body: some View {
            VStack(spacing: 1) {
                HStack(spacing: 6) {
                    PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState, face: false).frame(width: 28)
                    Text(model.agentName).font(.headline)
                }
                Text(subtitle).font(.caption2).foregroundStyle(.secondary)
            }
        }

        private var subtitle: String {
            var parts = [model.chat.snapshot?.startupSession ?? ""]
            parts.append(model.isWorking ? "Working \(model.bottleSteps.count)" : "Idle")
            return parts.filter { !$0.isEmpty }.joined(separator: " · ")
        }
    }
}

/// The sidebar's content as an iOS grouped sheet.
struct PhoneStatusSheet: View {
    @Bindable var model: AppModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    AgentCard(model: model)
                    OfficeRoster(model: model)
                    if model.chat.snapshot?.activityEnabled != false { ActivityBottle(model: model) }
                    UsageSection(model: model)
                    Controls(model: model)
                }
                .padding(16)
            }
            .background(Platform.groupedBackground)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 4) {
                    BrandWordmark()
                    Text("PolyForm Noncommercial · H-Network").font(.caption2).foregroundStyle(.tertiary)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .background(Platform.groupedBackground)
            }
            .navigationTitle("\(model.agentName) · \(model.chat.snapshot?.startupSession ?? "")")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .presentationDetents([.large])
    }

    private struct Controls: View {
        let model: AppModel

        var body: some View {
            VStack(alignment: .leading, spacing: 6) {
                Text("SESSION CONTROLS").font(.caption.weight(.semibold)).foregroundStyle(.tertiary).padding(.horizontal, 4)
                if let snapshot = model.chat.snapshot {
                    VStack(spacing: 0) {
                        row("CLI") {
                            Picker("CLI", selection: Binding(
                                get: { snapshot.selectedProvider ?? "" },
                                set: { model.change("cli", .string($0)) })) {
                                ForEach(snapshot.providers.filter { $0.installed && $0.available }, id: \.name) {
                                    Text(Brand.displayName($0.name)).tag($0.name)
                                }
                            }
                            .labelsHidden().disabled(!model.actions.contains("cli"))
                        }
                        Divider()
                        if let efforts = model.selectedProvider?.efforts, efforts.contains(where: { !$0.isEmpty }) {
                            row("Effort") {
                                Picker("Effort", selection: Binding<String?>(
                                    get: { snapshot.tuning.effort },
                                    set: { model.change("effort", .optional($0)) })) {
                                    Text("Auto").tag(String?.none)
                                    ForEach(efforts.filter { !$0.isEmpty }, id: \.self) { Text($0.capitalized).tag(String?.some($0)) }
                                }
                                .labelsHidden().disabled(!model.actions.contains("effort"))
                            }
                            Divider()
                        }
                        row("Memory Recall") {
                            Toggle("Memory Recall", isOn: Binding(
                                get: { snapshot.tuning.historyTurns != 0 },
                                set: { model.change("memory", $0 ? .null : .int(0)) }))
                                .labelsHidden().disabled(!model.actions.contains("memory"))
                        }
                        Divider()
                        row("Model") { Text(model.modelTitle).font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1) }
                        Divider()
                        row("Server") { Text(model.authority).font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1) }
                        Divider()
                        Button { model.showStatus = false; model.showHost = true } label: {
                            HStack { Text("Host details"); Spacer(); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary) }
                                .padding(.vertical, 10)
                        }
                        .buttonStyle(.plain)
                        ConnectionRows(model: model)
                    }
                    .padding(.horizontal, 12)
                    .background(Platform.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                }
            }
        }

        private func row<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
            HStack { Text(title); Spacer(); content() }.padding(.vertical, 8)
        }
    }
}

struct PhoneHistorySheet: View {
    let model: AppModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            HistoryInspector(model: model)
                .background(Platform.groupedBackground)
                .navigationTitle("History")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Refresh") { Task { await model.history.reload() } }
                    }
                    ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                }
        }
        .presentationDetents([.large])
    }
}
#endif
