import SwiftUI

/// Past exchanges from the agent, newest first, in a trailing inspector.
struct HistoryInspector: View {
    let model: AppModel
    @State private var query = ""
    @State private var open: Set<String> = []
    private var history: HistoryModel { model.history }

    private var sections: [HistoryGrouping.Section] {
        let all = history.exchanges
        let matching = query.isEmpty ? all : all.filter {
            $0.prompt.localizedCaseInsensitiveContains(query) || $0.response.localizedCaseInsensitiveContains(query)
        }
        return HistoryGrouping.sections(matching)
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search loaded history", text: $query).textFieldStyle(.plain)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
            .padding(10)
            Text("Single session \(model.chat.snapshot?.startupSession ?? "") · newest first (\(history.exchanges.count) loaded)")
                .font(.caption).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 12).padding(.bottom, 6)

            ScrollView {
                LazyVStack(spacing: 8) {
                    ForEach(sections, id: \.day) { section in
                        Text(section.day.rawValue)
                            .font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.top, 6).padding(.horizontal, 4)
                            .accessibilityAddTraits(.isHeader)
                        ForEach(section.items, id: \.exchange.runID) { item in
                            Row(exchange: item.exchange, expanded: open.contains(item.exchange.runID)) {
                                if open.contains(item.exchange.runID) { open.remove(item.exchange.runID) } else { open.insert(item.exchange.runID) }
                            }
                        }
                    }
                    if history.exchanges.isEmpty && !history.loading {
                        Text(history.failure ?? "No saved exchanges yet.").font(.callout).foregroundStyle(.secondary).padding(.top, 30)
                    }
                    if history.hasMore {
                        Button("Load older exchanges…") { Task { await history.more() } }
                            .disabled(history.loading)
                            .padding(.vertical, 8)
                    }
                    if !query.isEmpty {
                        Text("Search covers loaded pages only.").font(.caption2).foregroundStyle(.tertiary)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.bottom, 12)
            }
        }
        .task { await history.reload() }
        .inspectorColumnWidth(min: 260, ideal: 300, max: 400)
    }

    private struct Row: View {
        let exchange: Exchange
        let expanded: Bool
        let toggle: () -> Void

        var body: some View {
            VStack(alignment: .leading, spacing: 4) {
                Button(action: toggle) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(Self.when(exchange.completedAt)).font(.caption2).foregroundStyle(.tertiary)
                        Text(exchange.prompt).font(.callout.weight(.semibold)).lineLimit(expanded ? nil : 2).multilineTextAlignment(.leading)
                        if !expanded {
                            Text(Markdown.plain(exchange.response))
                                .font(.caption).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.leading)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                if expanded {
                    RichTextView(source: exchange.response).font(.callout).padding(.top, 4)
                }
            }
            .padding(10)
            .background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(.quaternary, lineWidth: 0.5))
        }

        static func when(_ stamp: String) -> String { HistoryGrouping.relative(stamp) }
    }
}

/// Read-only host facts from the agent's capabilities, as a sheet.
struct HostView: View {
    let model: AppModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            Form {
                if let snapshot = model.chat.snapshot {
                    let settings = snapshot.settings
                    Section("Session") {
                        LabeledContent("Server", value: model.authority)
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
                            LabeledContent(Brand.displayName(provider.name)) {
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
            HStack { Spacer(); Button("Done") { dismiss() }.keyboardShortcut(.defaultAction) }.padding(12)
        }
        .frame(width: 460, height: 520)
    }

    private func flag(_ title: String, _ value: Bool) -> some View {
        LabeledContent(title, value: value ? "Yes" : "No")
    }
}
