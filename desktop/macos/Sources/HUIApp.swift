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
            PillPopover(model: model)
        } label: {
            PillStatusLabel(model: model)
        }
        .menuBarExtraStyle(.window)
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

/// The menu-bar pill: mascot plus a count, drawn with SwiftUI and rendered
/// to an image because menu-bar labels only take images and text.
struct PillStatusLabel: View {
    let model: AppModel

    var body: some View {
        let renderer = ImageRenderer(content: capsule)
        renderer.scale = 2
        return Image(nsImage: renderer.nsImage ?? NSImage())
    }

    private var capsule: some View {
        HStack(spacing: 4) {
            PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState, face: false).frame(width: 20, height: 11)
            if model.pillState == .working {
                Text("\(model.bottleSteps.count)").font(.system(size: 10, weight: .semibold)).foregroundStyle(.white)
            } else if model.pillState == .error {
                Text("!").font(.system(size: 10, weight: .bold)).foregroundStyle(.white)
            }
        }
        .padding(.horizontal, 5)
        .padding(.vertical, 2)
        .background(Capsule().fill(model.pillState.color.opacity(0.3)))
        .overlay(Capsule().stroke(model.pillState.color.opacity(0.7), lineWidth: 0.8))
        .frame(height: 18)
    }
}

struct PillPopover: View {
    let model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState).frame(width: 38)
                VStack(alignment: .leading, spacing: 1) {
                    Text("\(model.agentName) · \(title)").font(.headline)
                    Text(subtitle).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                }
            }
            if !model.bottleSteps.isEmpty {
                VStack(spacing: 4) {
                    ForEach(Array(model.bottleSteps.enumerated().reversed().prefix(3)), id: \.element.id) { index, step in
                        HStack {
                            Text(String(format: "%02d · ", index + 1) + step.title).lineLimit(1)
                            Spacer()
                            Text(step.isRunning ? "falling" : (step.failed ? "failed" : "settled"))
                                .foregroundStyle(step.isRunning ? Color.accentColor : (step.failed ? Color.red : Color.green))
                        }
                        .font(.caption)
                        .padding(.horizontal, 8).padding(.vertical, 4)
                        .background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 6))
                    }
                }
            }
            HStack {
                Button("Open Window") {
                    openWindow(id: "main")
                    NSApp.activate(ignoringOtherApps: true)
                }
                Spacer()
                if model.isWorking {
                    Button("Stop ⌘.") { model.stop() }.tint(.red).buttonStyle(.borderedProminent)
                }
                Button("Quit") { NSApp.terminate(nil) }
            }
        }
        .padding(14)
        .frame(width: 320)
    }

    private var title: String {
        switch model.phase {
        case .needsSetup: return "Not connected"
        case .connecting: return "Connecting"
        case .failed(let state): return state.title
        case .ready: return model.pillState == .working ? "Working" : (model.pillState == .error ? "Check status" : "Idle")
        }
    }

    private var subtitle: String {
        guard case .ready = model.phase, let snapshot = model.chat.snapshot else { return model.host }
        let steps = model.bottleSteps.count
        return "\(snapshot.startupSession) · \(snapshot.selectedProvider.map(Brand.displayName) ?? "—") (\(model.modelTitle))"
            + (model.pillState == .working ? " · \(steps)/12 pills" : "")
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

        CommandMenu("Agent") {
            Button("Send Prompt") { model.send() }
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(!model.canSend)
            Button("Stop Run") { model.stop() }
                .keyboardShortcut(".", modifiers: .command)
                .disabled(!model.isWorking)
            if Dictation.available {
                Button("Start Voice Dictation") { Dictation.start() }
                    .keyboardShortcut(.space, modifiers: .option)
            }
            Divider()
            Text("Active CLI")
            ForEach(Array((model.chat.snapshot?.providers ?? []).prefix(9).enumerated()), id: \.element.name) { index, provider in
                Toggle(Brand.displayName(provider.name), isOn: Binding(
                    get: { model.chat.snapshot?.selectedProvider == provider.name },
                    set: { if $0 { model.change("cli", .string(provider.name)) } }))
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
                    .disabled(!(provider.installed && provider.available) || !model.actions.contains("cli"))
            }
            Divider()
            Toggle(memoryTitle, isOn: Binding(
                get: { model.chat.snapshot?.tuning.historyTurns != 0 },
                set: { model.change("memory", $0 ? .null : .int(0)) }))
                .keyboardShortcut("m", modifiers: [.option, .command])
                .disabled(!model.actions.contains("memory"))
            Toggle("Activity Bottle", isOn: Binding(get: { model.showActivityBottle }, set: { model.showActivityBottle = $0 }))
                .keyboardShortcut("a", modifiers: [.option, .command])
            Toggle("Show History Inspector", isOn: Binding(get: { model.showHistory }, set: { model.showHistory = $0 }))
                .keyboardShortcut("h", modifiers: [.shift, .command])
            Button("Check Run Status") { if let id = model.statusCheckTurn { model.check(id) } }
                .keyboardShortcut("r", modifiers: .command)
                .disabled(model.statusCheckTurn == nil)
            Divider()
            Button("Copy Last Answer") { if let text = model.chat.lastAnswer { Clipboard.copy(text) } }
                .keyboardShortcut("c", modifiers: [.command, .shift])
                .disabled(model.chat.lastAnswer == nil)
            Button("Host Details…") { model.showHost = true }
            Divider()
            Button("Connect to Server…") { model.showConnect = true }
                .keyboardShortcut("k", modifiers: [.shift, .command])
            Button("Reconnect") { model.connect() }
            Button("Disconnect Session") { Self.confirmForget(model) }
                .keyboardShortcut("d", modifiers: [.option, .command])
        }

        CommandGroup(replacing: .help) {
            Button("Third-Party Notices") {
                if let url = Bundle.main.resourceURL?.appendingPathComponent("THIRD-PARTY.md") { NSWorkspace.shared.open(url) }
            }
        }
    }

    private var memoryTitle: String {
        let turns = model.chat.snapshot?.tuning.historyTurns ?? model.chat.snapshot?.historyLimits.turnsDefault ?? 0
        return "Memory Recall (\(turns) turns)"
    }

    @MainActor
    private static func confirmForget(_ model: AppModel) {
        let alert = NSAlert()
        alert.messageText = "Remove this server and its saved token from this device?"
        alert.informativeText = "The address, certificate pin and token are removed from the Keychain. The host still lists this device until you revoke it there (h-agent pair --devices, then --revoke); the app cannot revoke itself."
        alert.addButton(withTitle: "Disconnect")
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
