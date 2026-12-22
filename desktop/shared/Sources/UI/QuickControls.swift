import SwiftUI

/// The next-prompt controls in a popover: model, effort, memory depth, activity.
struct QuickControls: View {
    @Bindable var model: AppModel

    private var provider: ProviderInfo? { model.selectedProvider }

    var body: some View {
        if let snapshot = model.chat.snapshot {
            Form {
                modelControl(snapshot)
                effortControl(snapshot)
                memoryControl(snapshot)
                Toggle("Show activity", isOn: Binding(
                    get: { snapshot.activityEnabled },
                    set: { model.change("activity", .bool($0)) }))
            }
            .formStyle(.grouped)
            .frame(width: 320, height: 250)
        }
    }

    @ViewBuilder
    private func modelControl(_ snapshot: ChatSnapshot) -> some View {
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
    private func effortControl(_ snapshot: ChatSnapshot) -> some View {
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
    private func memoryControl(_ snapshot: ChatSnapshot) -> some View {
        let limits = snapshot.historyLimits
        if limits.turnsMax > 0 {
            Picker("Memory", selection: Binding<Int?>(
                get: { snapshot.tuning.historyTurns },
                set: { model.change("memory", .optional($0)) })) {
                Text("Service default (\(limits.turnsDefault))").tag(Int?.none)
                ForEach(choices(max: limits.turnsMax, current: snapshot.tuning.historyTurns), id: \.self) {
                    Text($0 == 0 ? "Off" : "\($0) turn\($0 == 1 ? "" : "s")").tag(Int?.some($0))
                }
            }
            .disabled(!model.actions.contains("memory"))
        }
    }

    private func choices(max: Int, current: Int?) -> [Int] {
        var values = [0, 1, 2, 3, 5, 8, 10, 15, 20, 30, 50, 100].filter { $0 <= max }
        if let current, !values.contains(current) { values.append(current); values.sort() }
        return values
    }
}
