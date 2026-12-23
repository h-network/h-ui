import SwiftUI

/// The sidebar is the agent's status panel: who, what it is doing, what it
/// cost, and the settings for the next prompt. There is one agent and one
/// session, so there is no list to navigate.
struct StatusSidebar: View {
    @Bindable var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                AgentCard(model: model)
                OfficeSections(model: model)
                OfficeRoster(model: model)
                if model.showActivityBottle, model.chat.snapshot?.activityEnabled != false {
                    ActivityBottle(model: model)
                }
                UsageSection(model: model)
                SettingsSection(model: model)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
        }
        .scrollContentBackground(.hidden)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            HStack {
                BrandWordmark()
                Spacer()
                Button { model.showConnect = true } label: {
                    Text("Connect… ").font(.caption) + Text("⇧⌘K").font(.caption2).foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(.bar)
        }
    }
}

struct BrandWordmark: View {
    var body: some View {
        Text("H-NETWORK")
            .font(.system(size: 8, weight: .semibold, design: .monospaced))
            .tracking(0.6)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .overlay(Capsule().stroke(.secondary.opacity(0.6), lineWidth: 0.7))
    }
}

private struct SectionHeader: View {
    let title: String
    var trailing: String?
    var note: String?

    var body: some View {
        HStack {
            Text(title.uppercased()).font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
            Spacer()
            if let note { Text(note).font(.caption2).foregroundStyle(.tertiary) }
            if let trailing { Text(trailing).font(.caption.weight(.semibold)).foregroundStyle(.secondary).monospacedDigit() }
        }
        .padding(.horizontal, 4)
    }
}

struct AgentCard: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 12) {
            PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState)
                .frame(width: 54)
            VStack(alignment: .leading, spacing: 3) {
                Text(model.agentName).font(.headline)
                Text("Single session · \(model.chat.snapshot?.startupSession ?? "")")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                StateChip(model: model)
            }
            Spacer(minLength: 0)
        }
        .groupSurface()
    }
}

private struct StateChip: View {
    let model: AppModel

    var body: some View {
        let state = model.pillState
        HStack(spacing: 5) {
            Circle().fill(state.color).frame(width: 6, height: 6)
            Text(label).font(.caption2.weight(.semibold))
        }
        .foregroundStyle(state == .idle ? Color.secondary : state.color)
        .padding(.horizontal, 7)
        .padding(.vertical, 2)
        .background(state.color.opacity(0.15), in: Capsule())
    }

    private var label: String {
        switch model.pillState {
        case .working:
            let count = model.bottleSteps.count
            return "Working · \(count) pill\(count == 1 ? "" : "s")"
        case .idle, .done, .unknown: return "Idle"
        case .stalled: return "Check status"
        case .error:
            if case .failed(let state) = model.phase { return state.title }
            return "Check status"
        }
    }
}

struct ActivityBottle: View {
    let model: AppModel

    var body: some View {
        let steps = model.bottleSteps
        let falling = steps.filter(\.isRunning).count
        let failed = steps.filter { !$0.isRunning && $0.failed }.count
        let settled = steps.count - falling - failed
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(title: "Activity bottle", trailing: "\(steps.count) / \(ChatStore.maxSteps)")
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    count(.blue, falling, "falling")
                    count(.green, settled, "settled")
                    count(.red, failed, "failed")
                }
                .font(.caption2).foregroundStyle(.secondary)

                VStack(spacing: 3) {
                    Capsule().fill(.quaternary).frame(width: 44, height: 4).padding(.bottom, -2)
                    VStack(spacing: 4) {
                        if steps.isEmpty {
                            Text("Ready for capsules · 12-step window")
                                .font(.caption2).foregroundStyle(.tertiary).padding(.vertical, 10)
                        }
                        ForEach(Array(steps.enumerated().reversed()), id: \.element.id) { index, step in
                            BottleRow(number: index + 1, step: step, cli: model.chat.snapshot?.selectedProvider)
                        }
                    }
                    .padding(6)
                    .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(.quaternary))
                }
            }
            .groupSurface()
        }
    }

    private func count(_ color: Color, _ value: Int, _ label: String) -> some View {
        HStack(spacing: 3) {
            Circle().fill(color).frame(width: 6, height: 6)
            Text("\(value) \(label)")
        }
    }
}

private struct BottleRow: View {
    let number: Int
    let step: ActivityStep
    let cli: String?

    var body: some View {
        let state: PillState = step.isRunning ? .working : (step.failed ? .error : .idle)
        HStack(spacing: 6) {
            PillCap(cli: cli, state: state)
            Text(String(format: "%02d · ", number) + step.title)
                .font(.caption.weight(.medium)).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 4)
            if step.isRunning {
                Text("falling").font(.caption2.weight(.semibold)).foregroundStyle(.tint)
            } else if step.failed {
                Text("failed").font(.caption2).foregroundStyle(.red)
            } else {
                Image(systemName: "checkmark").font(.caption2).foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(step.isRunning ? AnyShapeStyle(Color.accentColor.opacity(0.18)) : step.failed ? AnyShapeStyle(Color.red.opacity(0.16)) : AnyShapeStyle(.quaternary.opacity(0.6)), in: Capsule())
        .overlay(Capsule().stroke(step.isRunning ? Color.accentColor.opacity(0.45) : step.failed ? Color.red.opacity(0.35) : Color.primary.opacity(0.08), lineWidth: 0.5))
    }
}

struct UsageSection: View {
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(title: "Usage", trailing: model.chat.snapshot?.selectedProvider.map(Brand.displayName))
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    tile("Last run", tokens)
                    tile("Duration", duration)
                }
                if (model.chat.snapshot?.historyLimits.turnsMax ?? 0) > 0 {
                VStack(spacing: 4) {
                    HStack {
                        Text("Recall depth")
                        Spacer()
                        Text("\(used) / \(maximum) pills").monospacedDigit()
                    }
                    .font(.caption).foregroundStyle(.secondary)
                    PillMeter(filled: filled, cli: model.chat.snapshot?.selectedProvider)
                }
                }
            }
            .groupSurface()
        }
    }

    private func tile(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(.caption2).foregroundStyle(.tertiary)
            Text(value).font(.callout.weight(.semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
    }

    private var run: RunUsage? { model.usage?.lastRun }

    private var tokens: String {
        guard let run, let input = UsageSummary.tokens(run, "input_tokens"), let output = UsageSummary.tokens(run, "output_tokens") else { return "—" }
        return "\(UsageSummary.short(input)) / \(UsageSummary.short(output))"
    }

    private var duration: String {
        guard let milliseconds = run?.durationMS else { return "—" }
        return (Double(milliseconds) / 1000).formatted(.number.precision(.fractionLength(2))) + " s"
    }

    private var used: Int { run?.historyTurnsIncluded ?? 0 }
    private var maximum: Int { max(model.chat.snapshot?.historyLimits.turnsMax ?? 0, 1) }
    private var filled: Int { used == 0 ? 0 : max(1, min(16, Int((Double(used) / Double(maximum) * 16).rounded()))) }
}

/// Up to four levels fit as a segmented control in the sidebar; more become a menu.
private struct EffortStyle: ViewModifier {
    let compact: Bool

    func body(content: Content) -> some View {
        if compact {
            content.pickerStyle(.menu)
        } else {
            content.pickerStyle(.segmented).controlSize(.small)
        }
    }
}

struct SettingsSection: View {
    let model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(title: "Session settings", note: "applies on next prompt")
            VStack(spacing: 0) {
                if let efforts = model.selectedProvider?.efforts, efforts.contains(where: { !$0.isEmpty }) {
                    row {
                        Text("Effort").lineLimit(1).fixedSize()
                        Spacer(minLength: 8)
                        Picker("Effort", selection: Binding<String?>(
                            get: { model.chat.snapshot?.tuning.effort },
                            set: { model.change("effort", .optional($0)) })) {
                            if efforts.contains("") { Text("Auto").tag(String?.none) }
                            ForEach(efforts.filter { !$0.isEmpty }, id: \.self) { Text(Self.short($0)).tag(String?.some($0)) }
                        }
                        .labelsHidden()
                        .modifier(EffortStyle(compact: efforts.count > 4))
                        .disabled(!model.actions.contains("effort"))
                    }
                    Divider()
                }
                if (model.chat.snapshot?.historyLimits.turnsMax ?? 0) > 0 {
                row {
                    Text("Memory Recall")
                    Spacer()
                    Toggle("Memory Recall", isOn: Binding(
                        get: { model.chat.snapshot?.tuning.historyTurns != 0 },
                        set: { model.change("memory", $0 ? .null : .int(0)) }))
                        .toggleStyle(.switch).labelsHidden()
                        .disabled(!model.actions.contains("memory"))
                }
                Divider()
                }
                row {
                    Text("Model")
                    Spacer()
                    Text(model.modelTitle).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1)
                }
                Divider()
                row {
                    Text("Server")
                    Spacer()
                    Text(model.authority).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1)
                }
                ConnectionRows(model: model)
            }
            .font(.callout)
            .groupSurface()
        }
    }

    private func row<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        HStack { content() }.padding(.vertical, 6)
    }

    private static func short(_ effort: String) -> String {
        switch effort.lowercased() {
        case "medium": return "Med"
        case "xhigh": return "XHigh"
        default: return effort.capitalized
        }
    }
}

/// Pinned fingerprint, paired device name and the Disconnect row. Shared by the sidebar and the phone sheet.
struct ConnectionRows: View {
    let model: AppModel
    @State private var confirming = false

    var body: some View {
        if let pin = model.profile?.pin {
            Divider()
            HStack {
                Text("Certificate").lineLimit(1)
                Spacer()
                Text(CertificatePin.short(pin)).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                    .accessibilityLabel("Pinned certificate \(pin.prefix(8))")
            }
            .padding(.vertical, 6)
        }
        if let name = model.officeIdentity?.deviceName ?? model.profile?.deviceName {
            Divider()
            HStack {
                Text("Paired as").lineLimit(1)
                Spacer()
                Text(name).font(.callout).foregroundStyle(.secondary).lineLimit(1)
            }
            .padding(.vertical, 6)
        }
        if model.officeIsDevice {
            Divider()
            HStack {
                Text("Access").lineLimit(1)
                Spacer()
                Text("Device · limited").font(.callout).foregroundStyle(.secondary).lineLimit(1)
            }
            .padding(.vertical, 6)
            .accessibilityElement(children: .combine)
        }
        Divider()
        Button {
            model.openConnect()
        } label: {
            HStack { Text("Pair new device / Edit connection…"); Spacer(); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary) }
                .padding(.vertical, 8).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .frame(minHeight: 44)
        .accessibilityHint("Opens the Connect sheet to pair with a code or enter a token")
        Divider()
        Button(role: .destructive) { confirming = true } label: {
            HStack { Text("Disconnect"); Spacer() }.padding(.vertical, 8).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(.red)
        .frame(minHeight: 44)
        .accessibilityHint("Removes this server and its saved token from this device")
        .confirmationDialog("Remove this server and its saved token from this device?", isPresented: $confirming, titleVisibility: .visible) {
            Button("Disconnect", role: .destructive) { model.forget() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("The host still lists this device until you revoke it there. The app cannot revoke itself.")
        }
    }
}
