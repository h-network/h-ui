import SwiftUI

struct ConversationView: View {
    @Bindable var model: AppModel
    @State private var following = true
    /// First row before an older page was added, so the view stays where it was.
    @State private var anchor: String?
    /// False during the first moments, while the view settles at the newest message.
    @State private var settled = false
    @State private var atEnd = true

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            messages
            if !atEnd {
                Button { following = true } label: {
                    Label("Latest", systemImage: "arrow.down.circle.fill").labelStyle(.iconOnly).font(.title)
                }
                .buttonStyle(.plain)
                .foregroundStyle(.tint)
                .padding(14)
                .padding(.bottom, 70)
                .help("Jump to the latest message")
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                if let banner = model.banner {
                    Label(banner, systemImage: "exclamationmark.triangle")
                        .font(.callout)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(8)
                        .background(.yellow.opacity(0.15))
                        .onTapGesture { model.banner = nil }
                }
                ComposerView(model: model)
            }
        }
    }

    private var messages: some View {
        ScrollViewReader { proxy in
            ScrollView {
                if model.chat.entries.isEmpty {
                    EmptyConversation(model: model).padding(.top, 90)
                }
                LazyVStack(alignment: .leading, spacing: 16) {
                    if model.chat.hasOlder {
                        Button {
                            anchor = model.chat.entries.first?.id
                            model.loadOlder()
                        } label: {
                            if model.chat.loadingOlder { ProgressView().controlSize(.small) } else { Text("Load older…") }
                        }
                        .buttonStyle(.bordered).controlSize(.small)
                        .frame(maxWidth: .infinity)
                        .onAppear {
                            // Scrolling up reaches this row; the first layout, before the view settles at the end, must not.
                            guard settled, !following else { return }
                            anchor = model.chat.entries.first?.id
                            model.loadOlder()
                        }
                    }
                    ForEach(model.chat.entries) { entry in
                        EntryView(model: model, entry: entry)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
                .frame(maxWidth: 1000)
                .frame(maxWidth: .infinity)
            }
            // Following is decided when the reader's own scroll ends: at the end keeps following,
            // anywhere else stops. Growth of the content and programmatic scrolls never change it.
            .scrollDismissesKeyboard(.interactively)
            .simultaneousGesture(TapGesture().onEnded { Keyboard.dismiss() })
            .onReceive(Keyboard.willShow) { _ in
                // The composer rises with the keyboard; keep the newest message in view.
                guard following else { return }
                Task {
                    try? await Task.sleep(nanoseconds: 250_000_000)
                    proxy.scrollTo("end", anchor: .bottom)
                }
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.visibleRect.maxY >= geometry.contentSize.height - 48
                    || geometry.contentOffset.y + geometry.containerSize.height >= geometry.contentSize.height + geometry.contentInsets.bottom - 48
            } action: { _, value in
                atEnd = value
            }
            .onChange(of: atEnd) { if atEnd { following = true } }
            .onScrollPhaseChange { old, new in
                if settled, new == .idle, old == .interacting || old == .decelerating { following = atEnd }
            }
            .onChange(of: model.chat.tick) {
                if let held = anchor, model.chat.entries.first?.id != held {
                    proxy.scrollTo(held, anchor: .top)
                    anchor = nil
                } else if following {
                    proxy.scrollTo("end", anchor: .bottom)
                }
            }
            .onChange(of: model.chat.endRequest) {
                following = true
                Task {
                    for delay in [0, 150_000_000, 400_000_000] as [UInt64] {
                        try? await Task.sleep(nanoseconds: delay)
                        proxy.scrollTo("end", anchor: .bottom)
                    }
                }
            }
            .onChange(of: model.chat.entries.last?.id) {
                // Sending a message always brings the conversation to the end.
                if case .user? = model.chat.entries.last { following = true; proxy.scrollTo("end", anchor: .bottom) }
            }
            .onChange(of: following) {
                if following { withAnimation { proxy.scrollTo("end", anchor: .bottom) } }
            }
            .task {
                // Lazy rows are estimated at first; settle at the end once they have been measured.
                for delay in [0, 150_000_000, 350_000_000] as [UInt64] {
                    try? await Task.sleep(nanoseconds: delay)
                    proxy.scrollTo("end", anchor: .bottom)
                }
                try? await Task.sleep(nanoseconds: 500_000_000)
                settled = true
            }
        }
    }
}

private struct EmptyConversation: View {
    let model: AppModel

    var body: some View {
        VStack(spacing: 14) {
            PillMascot(cli: model.chat.snapshot?.selectedProvider, state: model.pillState).frame(width: 92)
            Text("Ready in \(model.chat.snapshot?.startupSession ?? "session")").font(.title3.weight(.semibold))
            Text("Messages go to \(model.chat.snapshot?.selectedProvider.map(Brand.displayName) ?? "an available CLI") on \(model.authority).")
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
    }
}

struct EntryView: View {
    let model: AppModel
    let entry: Entry

    var body: some View {
        switch entry {
        case .user(let message): UserBubble(message: message)
        case .assistant(let turn): AssistantMessage(model: model, turn: turn)
        case .notice(let notice): NoticeRow(notice: notice)
        }
    }
}

private struct UserBubble: View {
    let message: UserMessage

    var body: some View {
        VStack(alignment: .trailing, spacing: 4) {
            Text(message.text)
                .textSelection(.enabled)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .foregroundStyle(.white)
                .background(Color.accentColor, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .frame(maxWidth: 640, alignment: .trailing)
            if let refusal = message.refusal {
                Label(refusal, systemImage: "exclamationmark.circle").font(.caption).foregroundStyle(.red)
            } else {
                Text([message.date.formatted(date: .omitted, time: .shortened), message.via].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.tertiary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
    }
}

private struct NoticeRow: View {
    let notice: Notice

    var body: some View {
        Label(notice.text, systemImage: symbol)
            .font(.callout)
            .foregroundStyle(color)
            .frame(maxWidth: .infinity, alignment: .center)
            .multilineTextAlignment(.center)
    }

    private var symbol: String {
        switch notice.tone {
        case .info: return "info.circle"
        case .warning: return "exclamationmark.triangle"
        case .error: return "xmark.octagon"
        }
    }

    private var color: Color {
        switch notice.tone {
        case .info: return .secondary
        case .warning: return .orange
        case .error: return .red
        }
    }
}

private struct AssistantMessage: View {
    let model: AppModel
    let turn: AssistantTurn
    @State private var showActivity = false

    private var state: PillState {
        switch turn.phase {
        case .thinking, .accepted, .stopping: return .working
        case .completed, .cancelled: return .idle
        case .failed, .uncertain: return .error
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                PillMascot(cli: turn.provider, state: state, face: false).frame(width: 30)
                Text(turn.provider.isEmpty ? model.agentName : "\(model.agentName) · \(Brand.displayName(turn.provider))")
                    .font(.subheadline.weight(.semibold))
                if turn.phase != .completed && turn.phase != .thinking && turn.phase != .accepted { PhaseBadge(phase: turn.phase) }
                Spacer()
                Text([turn.date.formatted(date: .omitted, time: .shortened), turn.usageText].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.tertiary)
                if turn.phase == .completed, !turn.text.isEmpty {
                    Button { Clipboard.copy(turn.text) } label: { Label("Copy", systemImage: "doc.on.doc") }
                        .buttonStyle(.borderless).labelStyle(.iconOnly).help("Copy the answer")
                }
            }

            if !turn.steps.isEmpty, model.chat.snapshot?.activityEnabled != false {
                ActivityChip(steps: turn.steps, expanded: $showActivity, running: turn.isActive)
                if showActivity { ActivityList(steps: turn.steps).padding(.leading, 6) }
            }

            if turn.text.isEmpty && turn.isActive {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(turn.phase == .stopping ? "Stopping…" : "Working…").foregroundStyle(.secondary)
                }
            } else if !turn.text.isEmpty {
                RichTextView(source: turn.text)
            }

            if let message = turn.message {
                Label(message, systemImage: turn.phase == .uncertain ? "questionmark.circle" : "exclamationmark.circle")
                    .font(.callout)
                    .foregroundStyle(turn.phase == .cancelled ? Color.secondary : turn.phase == .uncertain ? Color.orange : Color.red)
            }
            if turn.storageFailed {
                Label("This exchange may be missing from history.", systemImage: "externaldrive.badge.exclamationmark")
                    .font(.callout).foregroundStyle(.orange)
            }
            if turn.canCheckStatus || turn.checking {
                Button { model.check(turn.turnID) } label: {
                    if turn.checking { ProgressView().controlSize(.small) } else { Text("Check status") }
                }
                .disabled(turn.checking)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// "● 4 pills · Input received, Read gateway.py, …  ›"
private struct ActivityChip: View {
    let steps: [ActivityStep]
    @Binding var expanded: Bool
    let running: Bool

    var body: some View {
        Button { expanded.toggle() } label: {
            HStack(spacing: 6) {
                Circle().fill(running ? Color.accentColor : Color.green).frame(width: 6, height: 6)
                Text("\(steps.count) pill\(steps.count == 1 ? "" : "s")").fontWeight(.medium)
                Text("·").foregroundStyle(.tertiary)
                Text(steps.map(\.title).joined(separator: ", ")).lineLimit(1).foregroundStyle(.secondary)
                Image(systemName: "chevron.right").font(.caption2).rotationEffect(.degrees(expanded ? 90 : 0)).foregroundStyle(.tertiary)
            }
            .font(.caption)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(.quaternary.opacity(0.6), in: Capsule())
            .overlay(Capsule().stroke(.quaternary, lineWidth: 0.5))
        }
        .buttonStyle(.plain)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Activity, \(steps.count) steps")
    }
}

struct PhaseBadge: View {
    let phase: TurnPhase

    var body: some View {
        Text(label)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .background(color.opacity(0.15), in: Capsule())
            .foregroundStyle(color)
    }

    private var label: String {
        switch phase {
        case .thinking: return "Thinking"
        case .accepted: return "Working"
        case .stopping: return "Stopping"
        case .completed: return "Done"
        case .cancelled: return "Stopped"
        case .failed: return "Failed"
        case .uncertain: return "Unknown"
        }
    }

    private var color: Color {
        switch phase {
        case .thinking, .accepted, .stopping: return .accentColor
        case .completed: return .green
        case .cancelled: return .secondary
        case .failed: return .red
        case .uncertain: return .orange
        }
    }
}

struct ActivityList: View {
    let steps: [ActivityStep]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(steps) { step in
                HStack(spacing: 8) {
                    if step.isRunning {
                        ProgressView().controlSize(.mini)
                    } else {
                        Image(systemName: step.failed ? "xmark.circle.fill" : "checkmark.circle.fill")
                            .foregroundStyle(step.failed ? Color.red : Color.green)
                            .imageScale(.small)
                    }
                    Text(step.title).font(.callout)
                    Spacer()
                    Text(step.isRunning ? "running" : "settled").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}

struct ComposerView: View {
    @Bindable var model: AppModel
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 8) {
                if let turn = model.chat.activeTurn {
                    PillMascot(cli: turn.provider, state: .working, face: false).frame(width: 22)
                    Text("Working · \(turn.steps.count)/\(ChatStore.maxSteps) pills").fontWeight(.medium)
                    if let running = turn.steps.last(where: \.isRunning) ?? turn.steps.last {
                        Text("— \(running.title)").foregroundStyle(.secondary).lineLimit(1)
                    }
                }
                Spacer()
                #if os(macOS)
                Text("⌘↩ Send · ⌘. Stop" + (Dictation.available ? " · ⌥Space Voice" : ""))
                    .font(.caption2).foregroundStyle(.tertiary)
                #else
                if model.isWorking {
                    Button("Stop") { model.stop() }.font(.caption.weight(.semibold)).foregroundStyle(.red)
                }
                #endif
            }
            .font(.caption)
            .padding(.horizontal, 4)

            HStack(alignment: .bottom, spacing: 8) {
                #if os(macOS)
                AttachChip()
                #endif
                if Dictation.available {
                    Button { Dictation.start() } label: { Image(systemName: "mic").font(.title3) }
                        .buttonStyle(.plain).foregroundStyle(.secondary).padding(.bottom, 6)
                        .help("Dictate (⌥Space)")
                        .keyboardShortcut(.space, modifiers: .option)
                }
                HStack(alignment: .bottom, spacing: 8) {
                    TextField(prompt, text: $model.draft, axis: .vertical)
                        .textFieldStyle(.plain)
                        .lineLimit(1...8)
                        .focused($focused)
                        .disabled(!model.actions.contains("submit") && !model.isWorking)
                        .onKeyPress(.return, phases: .down) { press in
                            if press.modifiers.contains(.shift) { model.draft += "\n"; return .handled }
                            model.send()
                            return .handled
                        }
                        .padding(.vertical, 7)
                    #if os(macOS)
                    if let snapshot = model.chat.snapshot {
                        Text([snapshot.selectedProvider.map(Brand.displayName), snapshot.tuning.effort?.capitalized].compactMap { $0 }.joined(separator: " · "))
                            .font(.caption).foregroundStyle(.tertiary).padding(.bottom, 9)
                    }
                    #endif
                }
                .padding(.horizontal, 12)
                .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(.quaternary))

                if model.isWorking {
                    Button { model.stop() } label: { Image(systemName: "stop.circle.fill").font(.system(size: 26)) }
                        .buttonStyle(.plain).foregroundStyle(.red).help("Stop the run (⌘.)")
                } else {
                    Button { model.send() } label: { Image(systemName: "arrow.up.circle.fill").font(.system(size: 26)) }
                        .buttonStyle(.plain)
                        .foregroundStyle(model.canSend ? Color.accentColor : Color.secondary.opacity(0.5))
                        .disabled(!model.canSend)
                        .help("Send (Return)")
                }
            }
            #if os(iOS)
            ComposerChips(model: model)
            #endif
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 12)
        .background(.bar)
        .overlay(alignment: .top) { Divider() }
        #if os(macOS)
        .onAppear { focused = true }
        #endif
    }

    private var prompt: String {
        guard let snapshot = model.chat.snapshot else { return "Message" }
        if !model.actions.contains("submit") && !model.isWorking { return "No CLI is available to send to" }
        return "Ask \(model.agentName) in \(snapshot.startupSession)…"
    }
}
