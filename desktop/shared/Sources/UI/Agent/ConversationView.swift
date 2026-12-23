import SwiftUI

struct ConversationView: View {
    @Bindable var model: AppModel
    @State private var following = true
    /// First row before an older page was added, so the view stays where it was.
    @State private var anchor: String?
    /// False during the first moments, while the view settles at the newest message.
    @State private var settled = false
    @State private var atEnd = true
    /// Streamed items counted when the reader scrolled away from the end.
    @State private var itemsAtLeave = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    private var phone: Bool { sizeClass == .compact }
    #else
    private var phone: Bool { false }
    #endif

    private var newItems: Int { max(0, model.chat.streamedItems - itemsAtLeave) }
    private var showJump: Bool { !atEnd && (model.isWorking || newItems > 0) }

    var body: some View {
        ZStack(alignment: .bottom) {
            messages
            if showJump {
                JumpPill(count: newItems) {
                    following = true
                    if reduceMotion { proxyScroll?() } else { withAnimation { proxyScroll?() } }
                }
                .padding(.bottom, 10)
                .transition(reduceMotion ? .opacity : .move(edge: .bottom).combined(with: .opacity))
            }
        }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.2), value: showJump)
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

    @State private var proxyScroll: (() -> Void)?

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
                .padding(.vertical, 16)
                .readingMeasure(phone: phone)
            }
            // Following is decided when the reader's own scroll ends: at the end keeps following,
            // anywhere else stops. Growth of the content and programmatic scrolls never change it.
            .onAppear { proxyScroll = { proxy.scrollTo("end", anchor: .bottom) } }
            #if SNAPSHOTS
            .onChange(of: model.scrollAwayRequest) {
                following = false
                if let first = model.chat.entries.first { proxy.scrollTo(first.id, anchor: .top) }
            }
            #endif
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
                if atEnd && !value { itemsAtLeave = model.chat.streamedItems }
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

    private var state: PillState {
        switch turn.phase {
        case .thinking, .accepted, .stopping: return .working
        case .completed: return .done
        case .cancelled: return .idle
        case .failed: return .error
        case .uncertain: return .stalled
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
                let open = model.chat.openSteps.contains(turn.turnID)
                ActivityChip(steps: turn.steps, expanded: open, running: turn.isActive) { model.chat.toggleSteps(turn.turnID) }
                if open { StepCard(steps: turn.steps, running: turn.isActive) }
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
    let expanded: Bool
    let running: Bool
    let toggle: () -> Void

    var body: some View {
        Button(action: toggle) {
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
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Activity, \(steps.count) steps, \(expanded ? "expanded" : "collapsed")")
        .accessibilityHint(expanded ? "Collapses the step list" : "Shows the step list")
    }
}

/// The grouped step card: names, states and how long each took, from the progress events the agent
/// sends. It never shows commands, paths or output, because the agent does not send them.
struct StepCard: View {
    let steps: [ActivityStep]
    let running: Bool

    private var settled: Int { steps.filter { !$0.isRunning && !$0.failed }.count }
    private var failed: Int { steps.filter { !$0.isRunning && $0.failed }.count }
    private var live: Int { steps.filter(\.isRunning).count }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text("Activity steps · \(steps.count)").font(.caption.weight(.semibold))
                if settled > 0 { badge("\(settled) settled", .green) }
                if failed > 0 { badge("\(failed) failed", .red) }
                if live > 0 { badge("\(live) running", .accentColor) }
                Spacer()
            }
            .padding(.horizontal, 10).padding(.vertical, 7)
            .background(.quaternary.opacity(0.6))
            ForEach(steps) { step in
                Divider()
                row(step)
            }
        }
        .cardSurface()
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Activity steps, \(steps.count): \(settled) settled, \(failed) failed, \(live) running")
    }

    private func badge(_ text: String, _ color: Color) -> some View {
        Text(text).font(.caption2.weight(.semibold)).foregroundStyle(color)
            .padding(.horizontal, 7).padding(.vertical, 2).background(color.opacity(0.15), in: Capsule())
    }

    private func row(_ step: ActivityStep) -> some View {
        let state: PillState = step.isRunning ? .working : (step.failed ? .error : .idle)
        let word = step.isRunning ? "running" : (step.failed ? "failed" : "settled")
        return HStack(spacing: 8) {
            PillCap(cli: nil, state: state)
            Text(step.title).font(.callout.weight(.medium)).lineLimit(1)
            Spacer(minLength: 6)
            if let seconds = step.duration, seconds >= 0.1 {
                Text(seconds.formatted(.number.precision(.fractionLength(1))) + " s")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            if step.isRunning {
                ProgressView().controlSize(.mini)
            } else {
                Image(systemName: step.failed ? "xmark" : "checkmark").font(.caption.weight(.bold))
                    .foregroundStyle(step.failed ? Color.red : Color.green)
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 7)
        .background(step.isRunning ? Color.accentColor.opacity(0.12) : step.failed ? Color.red.opacity(0.12) : Color.clear)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(step.title), \(word)" + (step.duration.map { ", \(Int(($0 * 10).rounded()) / 10) seconds" } ?? ""))
    }
}

/// "↓ 2 new · Jump to bottom": a flat matte capsule. Appears only while the reader is scrolled up during a run.
struct JumpPill: View {
    let count: Int
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if count > 0 {
                    Text("\(count)").font(.caption.weight(.bold)).foregroundStyle(.white)
                        .frame(minWidth: 20, minHeight: 20).background(Color.accentColor, in: Circle())
                }
                Text(count > 0 ? "New · Jump to bottom" : "Jump to bottom").font(.subheadline.weight(.semibold))
                Image(systemName: "arrow.down")
            }
            .padding(.horizontal, 14).padding(.vertical, 8)
            .background(Platform.chipSurface, in: Capsule())
            .overlay(Capsule().stroke(Color.accentColor.opacity(0.5), lineWidth: 1))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(count > 0 ? "\(count) new, jump to bottom" : "Jump to bottom")
        .help("Scroll to the newest text and keep following")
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

struct ComposerView: View {
    @Bindable var model: AppModel
    @FocusState private var focused: Bool
    @Environment(\.colorScheme) private var scheme
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var sizeClass
    private var phone: Bool { sizeClass == .compact }
    #else
    private var phone: Bool { false }
    #endif

    private var radius: CGFloat { phone ? 18 : 20 }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        VStack(spacing: 0) {
            if let turn = model.chat.activeTurn { WorkingStrip(turn: turn) }
            VStack(alignment: .leading, spacing: phone ? 6 : 8) {
                TextField(prompt, text: $model.draft, axis: .vertical)
                    .textFieldStyle(.plain)
                    .font(.system(size: phone ? 15 : 14.5))
                    .lineLimit(1...7)
                    .frame(minHeight: phone ? 22 : 24, alignment: .topLeading)
                    .focused($focused)
                    .disabled(!model.actions.contains("submit") && !model.isWorking)
                    .onKeyPress(.return, phases: .down) { press in
                        // On the phone Return is a new line (Send is the button); elsewhere Return sends, Shift+Return adds a line.
                        if phone { return .ignored }
                        if press.modifiers.contains(.shift) { model.draft += "\n"; return .handled }
                        model.send()
                        return .handled
                    }
                HStack(spacing: 6) {
                    ComposerChips(model: model)
                    Spacer(minLength: 4)
                    HistoryChip(model: model)
                    SendStopButton(model: model, size: phone ? 32 : 36)
                }
            }
            .padding(.horizontal, phone ? 10 : 12)
            .padding(.vertical, phone ? 9 : 12)
        }
        .background(Tokens.composerSurface, in: shape)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Tokens.borderStrong, lineWidth: 0.8))
        .shadow(color: .black.opacity(scheme == .dark ? 0.28 : 0.08), radius: 10, y: 2)
        .readingMeasure(phone: phone)
        .padding(.top, 8)
        .padding(.bottom, phone ? 8 : 16)
        #if os(macOS)
        .onAppear { focused = true }
        #endif
        .task(id: model.agentName) { if model.office != nil { await model.board?.refresh() } }
    }

    private var prompt: String {
        guard let snapshot = model.chat.snapshot else { return "Message" }
        if !model.actions.contains("submit") && !model.isWorking { return "No CLI is available to send to" }
        return "Ask \(model.agentName) in \(snapshot.startupSession)…"
    }
}

/// The round primary button: Send when idle, Stop while a run is going.
private struct SendStopButton: View {
    let model: AppModel
    let size: CGFloat

    var body: some View {
        Button { model.isWorking ? model.stop() : model.send() } label: {
            ZStack {
                Circle().fill(fill)
                if model.isWorking {
                    RoundedRectangle(cornerRadius: 2.5).fill(.white).frame(width: size * 0.32, height: size * 0.32)
                } else {
                    Image(systemName: "arrow.up").font(.system(size: size * 0.42, weight: .bold))
                        .foregroundStyle(model.canSend ? Color.white : Tokens.textDim)
                }
            }
            .frame(width: size, height: size)
            .contentShape(Rectangle().inset(by: -6))
        }
        .buttonStyle(.plain)
        .disabled(!model.isWorking && !model.canSend)
        .help(model.isWorking ? "Stop the run (⌘.)" : "Send (Return)")
        .accessibilityLabel(model.isWorking ? "Stop" : "Send")
    }

    private var fill: Color {
        if model.isWorking { return Tokens.danger }
        return model.canSend ? Tokens.accent : Tokens.controlBg
    }
}

/// The Liquid Gel strip flush on top of the composer while a run is going.
private struct WorkingStrip: View {
    let turn: AssistantTurn
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 3) {
                ForEach(Array(turn.steps.suffix(3).enumerated()), id: \.offset) { _, step in
                    Capsule().fill(step.failed ? Tokens.danger : (step.isRunning ? Tokens.accent : Color(red: 0.19, green: 0.82, blue: 0.35)))
                        .frame(width: 14, height: 6)
                }
                if turn.steps.isEmpty { Capsule().fill(Tokens.accent).frame(width: 14, height: 6) }
            }
            Text((turn.steps.last(where: \.isRunning) ?? turn.steps.last)?.title ?? "Working")
                .font(.system(size: 12, weight: .semibold)).lineLimit(1)
            Spacer(minLength: 4)
            Text("\(turn.steps.count) \(turn.steps.count == 1 ? "pill" : "pills")")
                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                .foregroundStyle(Tokens.accent)
                .padding(.horizontal, 8).padding(.vertical, 1)
                .background(Capsule().strokeBorder(Tokens.accent.opacity(0.5), lineWidth: 0.8))
        }
        .padding(.horizontal, 12)
        .frame(height: 30)
        .background(LinearGradient(colors: scheme == .dark
            ? [Color(red: 0.48, green: 0.78, blue: 1).opacity(0.26), Color(red: 0.04, green: 0.52, blue: 1).opacity(0.16), Color(red: 0, green: 0.3, blue: 0.7).opacity(0.18)]
            : [Color(red: 0.45, green: 0.76, blue: 1).opacity(0.30), Color(red: 0, green: 0.48, blue: 1).opacity(0.14), Color(red: 0, green: 0.35, blue: 0.82).opacity(0.10)],
            startPoint: .top, endPoint: .bottom))
        .overlay(alignment: .top) { Rectangle().fill(.white.opacity(scheme == .dark ? 0.34 : 0.6)).frame(height: 1) }
        .overlay(alignment: .bottom) { Rectangle().fill(Color(red: 0.48, green: 0.78, blue: 1).opacity(0.52)).frame(height: 1) }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Working, \(turn.steps.count) \(turn.steps.count == 1 ? "pill" : "pills")")
    }
}
