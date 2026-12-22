import AppKit
import SwiftUI

@main
struct HUIApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model: AppModel

    init() {
        let model = AppModel()
        _model = State(initialValue: model)
        // The delegate is built by SwiftUI; hand it the model for graceful quit.
        AppDelegate.shared = model
    }

    var body: some Scene {
        Window("H-UI", id: "main") {
            RootView(model: model)
                .frame(minWidth: 720, minHeight: 480)
                .background(SnapshotAttachment(model: model))
        }
        .defaultSize(width: 1180, height: 780)
        .commands { HUICommands(model: model) }

        MenuBarExtra {
            PillMenu(model: model)
        } label: {
            Image(systemName: model.isWorking ? "capsule.fill" : "capsule.lefthalf.filled")
        }
        .menuBarExtraStyle(.menu)
    }
}

/// App-level behaviour SwiftUI scenes do not cover.
final class AppDelegate: NSObject, NSApplicationDelegate {
    @MainActor static var shared: AppModel?

    /// The menu-bar pill keeps the app (and a running turn) alive after the window closes.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    /// Gives the controller its shutdown budget so this app's own run is cancelled.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Task { @MainActor in
            await AppDelegate.shared?.shutdown()
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}

struct PillMenu: View {
    let model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Text(status)
        Divider()
        Button("Show H-UI") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }
        Button("Stop Run") { model.stop() }.disabled(!model.isWorking)
        Divider()
        Button("Quit H-UI") { NSApp.terminate(nil) }
    }

    private var status: String {
        switch model.phase {
        case .needsSetup: return "Not connected"
        case .connecting(let host): return "Connecting to \(host)…"
        case .failed(let state): return state.title
        case .ready:
            if let turn = model.chat.activeTurn { return "\(turn.provider) is working…" }
            return "Connected to \(model.host)"
        }
    }
}

struct HUICommands: Commands {
    let model: AppModel

    var body: some Commands {
        CommandGroup(replacing: .appInfo) {
            Button("About H-UI") { Self.showAbout() }
        }
        CommandGroup(replacing: .newItem) {}
        SidebarCommands()
        InspectorCommands()

        CommandMenu("Session") {
            Button("Send") { model.send() }
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(!model.canSend)
            Button("Stop") { model.stop() }
                .keyboardShortcut(".", modifiers: .command)
                .disabled(!model.isWorking)
            Divider()
            Menu("CLI") {
                ForEach(model.chat.snapshot?.providers.filter { $0.installed && $0.available } ?? [], id: \.name) { provider in
                    Toggle(provider.name, isOn: Binding(
                        get: { model.chat.snapshot?.selectedProvider == provider.name },
                        set: { if $0 { model.change("cli", .string(provider.name)) } }))
                }
            }
            .disabled(!model.actions.contains("cli"))
            Toggle("Show Activity", isOn: Binding(
                get: { model.chat.snapshot?.activityEnabled ?? true },
                set: { model.change("activity", .bool($0)) }))
            Divider()
            Button("Copy Last Answer") { if let text = model.chat.lastAnswer { Clipboard.copy(text) } }
                .keyboardShortcut("c", modifiers: [.command, .shift])
                .disabled(model.chat.lastAnswer == nil)
        }

        CommandMenu("Go") {
            ForEach(Array(SidebarItem.allCases.enumerated()), id: \.element) { index, item in
                Button(item.title) { model.selection = item }
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
            }
        }

        CommandMenu("Connection") {
            Button("Edit Connection…") { model.showConnect = true }
            Button("Reconnect") { model.connect() }
                .keyboardShortcut("r", modifiers: [.command, .shift])
            Divider()
            Button("Disconnect and Forget Server…") { Self.confirmForget(model) }
        }

        CommandGroup(replacing: .help) {
            Button("Third-Party Notices") {
                if let url = Bundle.main.resourceURL?.appendingPathComponent("THIRD-PARTY.md") { NSWorkspace.shared.open(url) }
            }
        }
    }

    @MainActor
    private static func confirmForget(_ model: AppModel) {
        let alert = NSAlert()
        alert.messageText = "Disconnect and forget this server?"
        alert.informativeText = "The address and token are removed from the Keychain. Nothing changes on the server."
        alert.addButton(withTitle: "Forget Server")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { model.forget() }
    }

    @MainActor
    private static func showAbout() {
        let body = NSMutableAttributedString()
        let font = NSFont.systemFont(ofSize: 11)
        func add(_ text: String) {
            body.append(NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.labelColor]))
        }
        add("Native client for the H-Network h-agent.\n\n")
        if let url = Bundle.main.resourceURL?.appendingPathComponent("NOTICE"),
           let notice = try? String(contentsOf: url, encoding: .utf8) {
            add(notice)
        } else {
            add("Licensed under the PolyForm Noncommercial License 1.0.0. See LICENSE.")
        }
        add("\nThe third-party register is under Help ▸ Third-Party Notices.")
        NSApp.orderFrontStandardAboutPanel(options: [.credits: body])
    }
}
