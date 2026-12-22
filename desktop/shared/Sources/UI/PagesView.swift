import SwiftUI

struct HistoryView: View {
    let model: AppModel
    private var history: HistoryModel { model.history }

    var body: some View {
        List {
            ForEach(Array(history.exchanges.enumerated()), id: \.offset) { _, exchange in
                DisclosureGroup {
                    RichTextView(source: exchange.response).padding(.vertical, 6)
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(exchange.prompt).lineLimit(2)
                        Text(Self.date(exchange.completedAt)).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if history.hasMore {
                Button("Load older") { Task { await history.more() } }
                    .disabled(history.loading)
            }
        }
        .overlay {
            if history.exchanges.isEmpty && !history.loading {
                ContentUnavailableView(history.failure ?? "No saved exchanges yet.", systemImage: "clock")
            }
        }
        .task { await history.reload() }
        .toolbar {
            ToolbarItem {
                Button { Task { await history.reload() } } label: { Label("Reload", systemImage: "arrow.clockwise") }
                    .help("Reload history")
            }
        }
    }

    static func date(_ stamp: String) -> String {
        guard let date = ISO8601DateFormatter().date(from: stamp) else { return stamp }
        return date.formatted(date: .abbreviated, time: .shortened)
    }
}

struct UsageView: View {
    let model: AppModel

    var body: some View {
        Form {
            if let usage = model.usage {
                if let last = usage.lastRun {
                    Section("Last run") { UsageRows(run: last) }
                }
                ForEach(Array(usage.totals.enumerated()), id: \.offset) { _, entry in
                    Section("Session totals · \(entry.0)") {
                        ForEach(Array(entry.1.enumerated()), id: \.offset) { _, counter in
                            LabeledContent(UsageRows.name(counter.0), value: UsageRows.number(counter.1))
                        }
                    }
                }
                if usage.lastRun == nil && usage.totals.isEmpty {
                    Text("No usage recorded since this client started.").foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
        .task { await model.refreshUsage() }
        .toolbar {
            ToolbarItem {
                Button { Task { await model.refreshUsage() } } label: { Label("Refresh", systemImage: "arrow.clockwise") }
            }
        }
    }
}

/// Read-only host facts from the agent's capabilities.
struct HostView: View {
    let model: AppModel

    var body: some View {
        Form {
            if let snapshot = model.chat.snapshot {
                let settings = snapshot.settings
                Section("Session") {
                    LabeledContent("Server", value: model.host)
                    LabeledContent("Session", value: snapshot.startupSession)
                    LabeledContent("Default CLI", value: snapshot.defaultProvider)
                    if !settings.startupProfile.isEmpty { LabeledContent("Profile", value: settings.startupProfile) }
                }
                Section("Host settings") {
                    flag("Local endpoint", settings.localEndpoint)
                    flag("MCP injection", settings.mcpInjection)
                    flag("Skip permissions", settings.skipPermissions)
                    flag("Capture", settings.capture)
                    flag("Idle compaction", settings.idleCompaction)
                    LabeledContent("Management groups", value: settings.managementGroups.isEmpty ? "none" : settings.managementGroups.joined(separator: ", "))
                }
                Section("CLIs") {
                    ForEach(snapshot.providers, id: \.name) { provider in
                        LabeledContent(provider.name) {
                            if provider.installed && provider.available {
                                Label("Available", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                            } else {
                                Text(provider.reason?.replacingOccurrences(of: "_", with: " ") ?? "Unavailable").foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                Section("Memory limits") {
                    let limits = snapshot.historyLimits
                    LabeledContent("Turns", value: "default \(limits.turnsDefault), up to \(limits.turnsMax)")
                    LabeledContent("Budget", value: "default \(limits.budgetBytesDefault) B, up to \(limits.budgetBytesMax) B")
                }
            }
        }
        .formStyle(.grouped)
    }

    private func flag(_ title: String, _ value: Bool) -> some View {
        LabeledContent(title, value: value ? "Yes" : "No")
    }
}
