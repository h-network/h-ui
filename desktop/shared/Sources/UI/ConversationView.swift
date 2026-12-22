import SwiftUI

struct ConversationView: View {
    @Bindable var model: AppModel
    @State private var following = true

    var body: some View {
        VStack(spacing: 0) {
            if let banner = model.banner {
                Label(banner, systemImage: "exclamationmark.triangle")
                    .font(.callout)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
                    .background(.yellow.opacity(0.15))
                    .onTapGesture { model.banner = nil }
            }
            ZStack(alignment: .bottomTrailing) {
                messages
                if !following {
                    Button {
                        following = true
                    } label: {
                        Label("Latest", systemImage: "arrow.down.circle.fill").labelStyle(.iconOnly).font(.title)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.tint)
                    .padding(14)
                    .help("Jump to the latest message")
                }
            }
            ComposerView(model: model)
        }
    }

    private var messages: some View {
        ScrollViewReader { proxy in
            ScrollView {
                if model.chat.entries.isEmpty {
                    EmptyConversation(model: model).padding(.top, 80)
                }
                LazyVStack(alignment: .leading, spacing: 14) {
                    ForEach(model.chat.entries) { entry in
                        EntryView(model: model, entry: entry)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentOffset.y + geometry.containerSize.height >= geometry.contentSize.height - 48
            } action: { _, atEnd in
                following = atEnd
            }
            .onChange(of: model.chat.tick) {
                if following { proxy.scrollTo("end", anchor: .bottom) }
            }
            .onChange(of: following) {
                if following { withAnimation { proxy.scrollTo("end", anchor: .bottom) } }
            }
        }
    }
}

private struct EmptyConversation: View {
    let model: AppModel

    var body: some View {
        ContentUnavailableView {
            Label("Ready", systemImage: "capsule.lefthalf.filled")
        } description: {
            if let snapshot = model.chat.snapshot {
                Text("Session \(snapshot.startupSession) on \(model.host). Messages go to \(snapshot.selectedProvider ?? "an available CLI").")
            }
        }
    }
}

struct EntryView: View {
    let model: AppModel
    let entry: Entry

    var body: some View {
        switch entry {
        case .user(let message): UserBubble(message: message)
        case .assistant(let turn): AssistantCard(model: model, turn: turn)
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
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .foregroundStyle(.white)
                .background(.tint, in: RoundedRectangle(cornerRadius: 14))
                .frame(maxWidth: 560, alignment: .trailing)
            if let refusal = message.refusal {
                Label(refusal, systemImage: "exclamationmark.circle").font(.caption).foregroundStyle(.red)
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

private struct AssistantCard: View {
    let model: AppModel
    let turn: AssistantTurn
    @State private var showActivity = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "capsule.lefthalf.filled").foregroundStyle(.tint)
                Text(turn.provider).font(.headline)
                PhaseBadge(phase: turn.phase)
                Spacer()
                if turn.phase == .completed, !turn.text.isEmpty {
                    Button { Clipboard.copy(turn.text) } label: { Label("Copy", systemImage: "doc.on.doc") }
                        .buttonStyle(.borderless)
                        .labelStyle(.iconOnly)
                        .help("Copy the answer")
                }
            }

            if !turn.steps.isEmpty {
                DisclosureGroup(isExpanded: $showActivity) {
                    ActivityList(steps: turn.steps).padding(.top, 4)
                } label: {
                    Text("Activity · \(turn.steps.count) step\(turn.steps.count == 1 ? "" : "s")")
                        .font(.callout).foregroundStyle(.secondary)
                }
                .disabled(model.chat.snapshot?.activityEnabled == false)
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
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(.quaternary))
        .onChange(of: turn.isActive) { _, active in if active { showActivity = true } }
    }
}

struct PhaseBadge: View {
    let phase: TurnPhase

    var body: some View {
        Text(label)
            .font(.caption)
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
                .padding(.vertical, 6)

            if model.isWorking {
                Button { model.stop() } label: {
                    Image(systemName: "stop.circle.fill").font(.title2)
                }
                .buttonStyle(.plain)
                .foregroundStyle(.red)
                .help("Stop the run")
                .keyboardShortcut(".", modifiers: .command)
            } else {
                Button { model.send() } label: {
                    Image(systemName: "arrow.up.circle.fill").font(.title2)
                }
                .buttonStyle(.plain)
                .foregroundStyle(model.canSend ? Color.accentColor : Color.secondary)
                .disabled(!model.canSend)
                .help("Send (Return)")
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(.quaternary))
        .padding(.horizontal, 20)
        .padding(.bottom, 12)
        .padding(.top, 4)
        .frame(maxWidth: 860)
        .frame(maxWidth: .infinity)
        .onAppear { focused = true }
    }

    private var prompt: String {
        guard let snapshot = model.chat.snapshot else { return "Message" }
        if !model.actions.contains("submit") && !model.isWorking { return "No CLI is available to send to" }
        return "Message \(snapshot.selectedProvider ?? "agent") in \(snapshot.startupSession)…"
    }
}
