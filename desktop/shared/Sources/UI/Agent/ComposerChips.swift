import SwiftUI

/// The quick-button row under the composer on iPhone and iPad:
/// `+` (reserved), CLI, effort, and History. Native menus and buttons in a matte capsule
/// look (flat fills, no blur) so the keyboard animation stays smooth.
struct ComposerChips: View {
    @Bindable var model: AppModel

    var body: some View {
        // One row when it fits. At large Dynamic Type sizes the same row scrolls instead of truncating.
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 6) {
                leading
                Spacer(minLength: 2)
                HistoryChip(model: model)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) { leading; HistoryChip(model: model) }
            }
        }
        .frame(minHeight: 44)
    }

    @ViewBuilder
    private var leading: some View {
        AttachChip()
        CLIChip(model: model)
        EffortChip(model: model)
    }
}

/// The flat capsule every chip shares: a 32 pt visual inside a 44 pt target.
private struct ChipLabel<Content: View>: View {
    var tinted = false
    var dashed = false
    @ViewBuilder var content: Content

    var body: some View {
        content
            .font(.subheadline.weight(.medium))
            .lineLimit(1)
            .padding(.horizontal, 12)
            .frame(minHeight: 32)
            .background(tinted ? AnyShapeStyle(Color.accentColor.opacity(0.18)) : AnyShapeStyle(.quaternary.opacity(0.7)), in: Capsule())
            .overlay(Capsule().strokeBorder(tinted ? Color.accentColor.opacity(0.5) : Color.primary.opacity(0.12),
                                            style: StrokeStyle(lineWidth: 0.8, dash: dashed ? [3, 3] : [])))
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
    }
}

/// Reserved for attachments; tappable, and says so.
struct AttachChip: View {
    @State private var showing = false

    var body: some View {
        Button { showing = true } label: {
            ChipLabel(dashed: true) { Image(systemName: "plus").opacity(0.62) }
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
                ChipLabel {
                    HStack(spacing: 6) {
                        Circle().fill(Brand.cli(snapshot.selectedProvider)).frame(width: 8, height: 8)
                        Text(snapshot.selectedProvider.map(Brand.displayName) ?? "No CLI")
                        Image(systemName: "chevron.down").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                    }
                }
            }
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
                ChipLabel {
                    HStack(spacing: 6) {
                        Image(systemName: "gauge.with.dots.needle.67percent")
                        Text(current.map(Self.short) ?? "Auto")
                        Image(systemName: "chevron.down").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                    }
                }
            }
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

private struct HistoryChip: View {
    @Bindable var model: AppModel

    var body: some View {
        Button { model.showHistory.toggle() } label: {
            ChipLabel(tinted: model.showHistory) {
                HStack(spacing: 6) {
                    Image(systemName: "clock")
                    Text("History")
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("History")
    }
}
