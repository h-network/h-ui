import SwiftUI

@main
struct HUIApp: App {
    @State private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView(model: model)
                #if SNAPSHOTS
                .task { SnapshotDriver.start(model) }
                #endif
        }
        .onChange(of: scenePhase) { _, phase in
            // Foreground again: re-read the snapshot and usage, as the controller may have changed state meanwhile.
            if phase == .active { Task { await model.refreshUsage() } }
        }
        .commands {
            // Hardware-keyboard shortcuts on iPad.
            CommandMenu("Agent") {
                Button("Send Prompt") { model.send() }
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(!model.canSend)
                Button("Stop Run") { model.stop() }
                    .keyboardShortcut(".", modifiers: .command)
                    .disabled(!model.isWorking)
                Button("Show History") { model.showHistory.toggle() }
                    .keyboardShortcut("h", modifiers: [.shift, .command])
                Button("Check Run Status") { if let id = model.statusCheckTurn { model.check(id) } }
                    .keyboardShortcut("r", modifiers: .command)
                    .disabled(model.statusCheckTurn == nil)
                Button("Connect to Server…") { model.showConnect = true }
                    .keyboardShortcut("k", modifiers: [.shift, .command])
            }
        }
    }
}
