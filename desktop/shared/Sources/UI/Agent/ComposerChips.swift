import SwiftUI

/// The left side of the composer toolbar: `+` (reserved, greyed), then for one h-agent the CLI and effort
/// menus, and for an office colleague its port type and its open tickets.
struct ComposerChips: View {
    @Bindable var model: AppModel

    var body: some View {
        HStack(spacing: 6) {
            AttachChip()
            if model.office != nil {
                PortChip(model: model)
                TicketsChip(model: model)
            } else {
                CLIChip(model: model)
                EffortChip(model: model)
            }
        }
    }
}

/// Reserved for attachments; tappable, and says so.
struct AttachChip: View {
    @State private var showing = false

    var body: some View {
        Button { showing = true } label: {
            MatteChip(circle: true, dashed: true) { Image(systemName: "plus").foregroundStyle(Tokens.textDim) }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Attach")
        .help("Attachments coming soon")
        .popover(isPresented: $showing) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Attachments coming soon").font(.headline)
                Text("Attach files, screenshots or logs from this slot once the gateway supports uploads.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            .padding(14)
            .frame(width: 260, alignment: .leading)
            .presentationCompactAdaptation(.popover)
        }
    }
}

/// An office colleague's port type (tmux, headless, openshell). Fixed by the office, so it is shown, not changed.
private struct PortChip: View {
    let model: AppModel

    var body: some View {
        if let port = model.agentPortType {
            MatteChip {
                HStack(spacing: 5) {
                    Image(systemName: "lock.fill").font(.system(size: 9))
                    Text(port)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Port type \(port), set by the office")
        }
    }
}

/// The colleague's open tickets; opens the board on that colleague.
private struct TicketsChip: View {
    let model: AppModel

    var body: some View {
        if model.offers(.board) {
            Button { model.openTickets() } label: {
                MatteChip {
                    HStack(spacing: 5) {
                        Text("Tickets")
                        if let count = model.openTicketCount { Text("(\(count))").monospacedDigit() }
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Tickets, \(model.openTicketCount.map(String.init) ?? "unknown") open")
            .accessibilityHint("Opens the ticket board for \(model.agentName)")
        }
    }
}

private struct CLIChip: View {
    let model: AppModel

    var body: some View {
        if let snapshot = model.chat.snapshot {
            Menu {
                Section("Applies on next prompt") {
                    ForEach(snapshot.providers, id: \.name) { provider in
                        let usable = provider.installed && provider.available
                        Button {
                            model.change("cli", .string(provider.name))
                        } label: {
                            if snapshot.selectedProvider == provider.name { Label(Brand.displayName(provider.name), systemImage: "checkmark") }
                            else { Text(Brand.displayName(provider.name)) }
                            Text(subtitle(provider, usable: usable, selected: snapshot.selectedProvider == provider.name))
                        }
                        .disabled(!usable)
                    }
                }
            } label: {
                MatteChip {
                    HStack(spacing: 6) {
                        Circle().fill(Brand.cli(snapshot.selectedProvider)).frame(width: 8, height: 8)
                        Text(snapshot.selectedProvider.map(Brand.displayName) ?? "No CLI")
                        Image(systemName: "chevron.down").font(.system(size: 8, weight: .bold)).foregroundStyle(Tokens.textDim)
                    }
                }
            }
            .menuStyle(.button)
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .disabled(!model.actions.contains("cli"))
            .opacity(model.actions.contains("cli") ? 1 : 0.55)
            .accessibilityLabel("CLI, \(snapshot.selectedProvider ?? "none")")
        }
    }

    private func subtitle(_ provider: ProviderInfo, usable: Bool, selected: Bool) -> String {
        if !usable { return provider.reason?.replacingOccurrences(of: "_", with: " ").capitalized ?? "Not installed on host" }
        if selected { return "\(model.modelTitle) · Available" }
        return "Available"
    }
}

private struct EffortChip: View {
    let model: AppModel

    private var levels: [String] { (model.selectedProvider?.efforts ?? []).filter { !$0.isEmpty } }

    var body: some View {
        if let snapshot = model.chat.snapshot {
            let current = snapshot.tuning.effort
            Menu {
                Section("Applies on next prompt") {
                    Button { model.change("effort", .null) } label: {
                        if current == nil { Label("Auto", systemImage: "checkmark") } else { Text("Auto") }
                    }
                    ForEach(levels, id: \.self) { level in
                        Button { model.change("effort", .string(level)) } label: {
                            if current == level { Label(Self.long(level), systemImage: "checkmark") } else { Text(Self.long(level)) }
                        }
                    }
                }
            } label: {
                MatteChip {
                    HStack(spacing: 6) {
                        Text(current.map(Self.short) ?? "Auto")
                        Image(systemName: "chevron.down").font(.system(size: 8, weight: .bold)).foregroundStyle(Tokens.textDim)
                    }
                }
            }
            .menuStyle(.button)
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .disabled(levels.isEmpty || !model.actions.contains("effort"))
            .opacity(levels.isEmpty || !model.actions.contains("effort") ? 0.55 : 1)
            .accessibilityLabel("Effort, \(current ?? "auto")")
        }
    }

    static func short(_ level: String) -> String {
        switch level.lowercased() {
        case "medium": return "Med"
        case "xhigh": return "XHigh"
        default: return level.capitalized
        }
    }

    static func long(_ level: String) -> String {
        level.lowercased() == "xhigh" ? "XHigh" : level.capitalized
    }
}

/// Icon-only History, at the right of the toolbar.
struct HistoryChip: View {
    @Bindable var model: AppModel

    var body: some View {
        Button { model.showHistory.toggle() } label: {
            MatteChip(circle: true, tinted: model.showHistory) { Image(systemName: "clock") }
        }
        .buttonStyle(.plain)
        .help("History (⇧⌘H)")
        .accessibilityLabel("History")
    }
}
