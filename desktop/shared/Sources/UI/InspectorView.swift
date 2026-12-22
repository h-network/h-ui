import SwiftUI

/// Session controls for the next prompt, the current run's activity and the
/// last run's usage.
struct InspectorView: View {
    @Bindable var model: AppModel

    var body: some View {
        Form {
            if let snapshot = model.chat.snapshot {
                SessionControls(model: model, snapshot: snapshot)
            }
            if let turn = model.chat.activeTurn ?? lastTurn, !turn.steps.isEmpty {
                Section(model.chat.activeTurn == nil ? "Last run" : "Activity") {
                    ActivityList(steps: turn.steps)
                }
            }
            if let last = model.usage?.lastRun {
                Section("Last run usage") { UsageRows(run: last) }
            }
        }
        .formStyle(.grouped)
        .inspectorColumnWidth(min: 260, ideal: 300, max: 380)
    }

    private var lastTurn: AssistantTurn? {
        for entry in model.chat.entries.reversed() { if case .assistant(let turn) = entry { return turn } }
        return nil
    }
}

private struct SessionControls: View {
    let model: AppModel
    let snapshot: ChatSnapshot

    private var provider: ProviderInfo? { model.selectedProvider }

    var body: some View {
        Section("Next prompt") {
            Picker("CLI", selection: Binding(
                get: { snapshot.selectedProvider ?? "" },
                set: { model.change("cli", .string($0)) })) {
                ForEach(snapshot.providers.filter { $0.installed && $0.available }, id: \.name) { Text($0.name).tag($0.name) }
                if let selected = snapshot.selectedProvider, !snapshot.providers.contains(where: { $0.name == selected && $0.installed && $0.available }) {
                    Text(selected).tag(selected)
                }
            }
            .disabled(!model.actions.contains("cli"))

            modelControl
            effortControl
            memoryControl

            Toggle("Show activity", isOn: Binding(
                get: { snapshot.activityEnabled },
                set: { model.change("activity", .bool($0)) }))
        }
    }

    @ViewBuilder
    private var modelControl: some View {
        if let fixed = provider?.modelFixed {
            LabeledContent("Model", value: fixed)
        } else if let allowed = provider?.modelAllowed, allowed.isEmpty {
            LabeledContent("Model", value: "Service default")
        } else {
            Picker("Model", selection: Binding<String?>(
                get: { snapshot.tuning.model },
                set: { model.change("model", .optional($0)) })) {
                Text("Service default").tag(String?.none)
                ForEach(modelChoices, id: \.self) { Text($0).tag(String?.some($0)) }
            }
            .disabled(!model.actions.contains("model"))
        }
    }

    private var modelChoices: [String] {
        var seen = Set<String>()
        let all = (provider?.modelAllowed ?? []) + (provider?.modelPreferences ?? [])
        return all.filter { seen.insert($0).inserted }
    }

    @ViewBuilder
    private var effortControl: some View {
        if let efforts = provider?.efforts, !efforts.isEmpty {
            Picker("Effort", selection: Binding<String?>(
                get: { snapshot.tuning.effort },
                set: { model.change("effort", .optional($0)) })) {
                Text("Default").tag(String?.none)
                ForEach(efforts.filter { !$0.isEmpty }, id: \.self) { Text($0.capitalized).tag(String?.some($0)) }
            }
            .disabled(!model.actions.contains("effort"))
        }
    }

    @ViewBuilder
    private var memoryControl: some View {
        let limits = snapshot.historyLimits
        if limits.turnsMax > 0 {
            Picker("Memory", selection: Binding<Int?>(
                get: { snapshot.tuning.historyTurns },
                set: { model.change("memory", .optional($0)) })) {
                Text("Service default (\(limits.turnsDefault))").tag(Int?.none)
                ForEach(memoryChoices(max: limits.turnsMax), id: \.self) {
                    Text($0 == 0 ? "Off" : "\($0) turn\($0 == 1 ? "" : "s")").tag(Int?.some($0))
                }
            }
            .disabled(!model.actions.contains("memory"))
        }
    }

    private func memoryChoices(max: Int) -> [Int] {
        var values = [0, 1, 2, 3, 5, 8, 10, 15, 20, 30, 50, 100].filter { $0 <= max }
        if let current = snapshot.tuning.historyTurns, !values.contains(current) { values.append(current); values.sort() }
        return values
    }
}

struct UsageRows: View {
    let run: RunUsage

    var body: some View {
        LabeledContent("Provider", value: run.provider)
        if let model = run.model { LabeledContent("Model", value: model) }
        if let duration = run.durationMS { LabeledContent("Duration", value: "\(duration) ms") }
        if let turns = run.historyTurnsIncluded {
            LabeledContent("Memory used", value: "\(turns) turn\(turns == 1 ? "" : "s")\(run.historyTruncated == true ? ", truncated" : "")")
        }
        ForEach(Array(run.counters.enumerated()), id: \.offset) { _, counter in
            LabeledContent(Self.name(counter.0), value: Self.number(counter.1))
        }
        if run.usageIsIncomplete {
            Text("The provider reported incomplete usage.").font(.caption).foregroundStyle(.secondary)
        }
    }

    static func name(_ key: String) -> String {
        key.replacingOccurrences(of: "_", with: " ").replacingOccurrences(of: ".", with: " · ").capitalized
    }

    static func number(_ value: JSON) -> String {
        switch value {
        case .int(let number): return number.formatted()
        case .double(let number): return number.formatted(.number.precision(.fractionLength(0...4)))
        default: return ""
        }
    }
}
