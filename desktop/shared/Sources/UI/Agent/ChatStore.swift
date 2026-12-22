import Foundation
import Observation

enum TurnPhase: String {
    case thinking, accepted, stopping, completed, cancelled, failed, uncertain

    var isFinal: Bool { self != .thinking && self != .accepted && self != .stopping }

    init(outcome: String) { self = TurnPhase(rawValue: outcome) ?? .failed }
}

struct ActivityStep: Identifiable, Equatable {
    let id: String
    var kind: String
    var name: String?
    var state: String?
    var outcome: String?
    /// When this client first saw the step, and when it settled. Local clock only.
    var started = Date()
    var ended: Date?

    /// "1.2 s" for a settled step; nil while it runs or when it was never timed.
    var duration: TimeInterval? { ended.map { $0.timeIntervalSince(started) } }

    var title: String {
        if kind == "input" { return "Input received" }
        return name ?? kind.capitalized
    }

    var isRunning: Bool { kind == "tool" && state == "started" }
    var failed: Bool { outcome != nil && outcome != "ok" && outcome != "success" }
}

struct UserMessage: Identifiable, Equatable {
    let id = UUID()
    var text: String
    var turnID: String?
    /// "Sent via Claude (High)", captured when the message was sent.
    var via: String?
    /// Set when the gateway refused the message; it was never sent.
    var refusal: String?
    var date = Date()
}

struct AssistantTurn: Identifiable, Equatable {
    var id: String { turnID }
    let turnID: String
    var provider: String
    var phase: TurnPhase = .thinking
    var accepted = false
    var segment: String?
    var text = ""
    var steps: [ActivityStep] = []
    var message: String?
    var storageFailed = false
    var canCheckStatus = false
    var checking = false
    var usageText: String?
    var date = Date()

    var isActive: Bool { !phase.isFinal }
}

struct Notice: Identifiable, Equatable {
    enum Tone { case info, warning, error }
    let id = UUID()
    var text: String
    var tone: Tone
}

enum Entry: Identifiable, Equatable {
    case user(UserMessage)
    case assistant(AssistantTurn)
    case notice(Notice)

    var id: String {
        switch self {
        case .user(let message): return "u-" + message.id.uuidString
        case .assistant(let turn): return "a-" + turn.turnID
        case .notice(let notice): return "n-" + notice.id.uuidString
        }
    }
}

/// Reduces controller events into what the conversation shows. Mirrors the
/// browser reducer: one active turn, activity capped at 12 steps, the draft is
/// the current text segment only, the terminal text is authoritative.
@MainActor
@Observable
final class ChatStore {
    static let maxSteps = 12

    var snapshot: ChatSnapshot?
    private(set) var entries: [Entry] = []
    /// Bumped on every visible change so views can follow the end of the list.
    private(set) var tick = 0
    /// Older exchanges exist on the agent. Loaded newest-first, a page at a time.
    private(set) var hasOlder = false
    private(set) var loadingOlder = false
    private(set) var olderCursor: String?
    /// Bumped when the view should jump to the newest message (the first page was loaded).
    private(set) var endRequest = 0
    /// Turns whose step card is open. Kept here so scrolling a row away and back keeps the choice.
    private(set) var openSteps: Set<String> = []

    var activeTurn: AssistantTurn? {
        for entry in entries.reversed() { if case .assistant(let turn) = entry, turn.isActive { return turn } }
        return nil
    }

    var lastAnswer: String? {
        for entry in entries.reversed() {
            if case .assistant(let turn) = entry, turn.phase == .completed, !turn.text.isEmpty { return turn.text }
        }
        return nil
    }

    func toggleSteps(_ turnID: String) {
        if openSteps.contains(turnID) { openSteps.remove(turnID) } else { openSteps.insert(turnID) }
    }

    /// Counts what streams in: messages, steps, the first text of a message and each new paragraph.
    /// The Jump pill shows how many arrived while the reader was scrolled up.
    private(set) var streamedItems = 0

    func reset() {
        snapshot = nil
        entries = []
        openSteps = []
        hasOlder = false
        loadingOlder = false
        olderCursor = nil
        tick += 1
    }

    // MARK: Transcript from the agent's history

    /// Puts a page of saved exchanges (oldest to newest within the page, as the
    /// agent returns them; pages go back in time) before everything shown. The first page hydrates a
    /// fresh transcript; later pages continue upward from the cursor. Pages
    /// never overlap the live turns: those are newer than any saved page.
    func prepend(_ page: HistoryPage, jumpToEnd: Bool = false) {
        var older = [Entry]()
        for exchange in page.exchanges {
            let when = Dates.parse(exchange.completedAt) ?? Date()
            var message = UserMessage(text: exchange.prompt)
            message.turnID = "saved-" + exchange.runID   // already settled: never the target of a new turn
            message.date = when
            var turn = AssistantTurn(turnID: "saved-" + exchange.runID, provider: "")
            turn.phase = .completed
            turn.accepted = true
            turn.text = exchange.response
            turn.date = when
            older += [.user(message), .assistant(turn)]
        }
        entries = older + entries
        hasOlder = page.hasMore && page.nextCursor != nil
        olderCursor = page.nextCursor
        loadingOlder = false
        if jumpToEnd { endRequest += 1 }
        tick += 1
    }

    func beginOlder() -> String? {
        guard hasOlder, !loadingOlder, let cursor = olderCursor else { return nil }
        loadingOlder = true
        return cursor
    }

    func failOlder() { loadingOlder = false }

    // MARK: Local changes

    @discardableResult
    func addUser(_ text: String, via: String? = nil) -> UUID {
        streamedItems += 1
        var message = UserMessage(text: text)
        message.via = via
        entries.append(.user(message))
        tick += 1
        return message.id
    }

    func refuse(_ id: UUID, _ text: String) {
        guard let index = entries.firstIndex(where: { if case .user(let message) = $0 { return message.id == id }; return false }),
              case .user(var message) = entries[index] else { return }
        message.refusal = text
        entries[index] = .user(message)
        tick += 1
    }

    func addNotice(_ text: String, tone: Notice.Tone = .info) {
        entries.append(.notice(Notice(text: text, tone: tone)))
        tick += 1
    }

    /// A turn left pending by the previous launch.
    func recover(_ pending: Pending?) {
        guard let pending else { return }
        var turn = AssistantTurn(turnID: pending.turnID, provider: pending.provider)
        turn.phase = .uncertain
        turn.accepted = pending.runID != nil
        turn.message = "Outcome unknown before restart. Check history or workspace."
        turn.canCheckStatus = pending.runID != nil
        entries.append(.assistant(turn))
        tick += 1
    }

    func setUsage(_ turnID: String, _ text: String?) { update(turnID) { $0.usageText = text } }

    func beginCheck(_ turnID: String) { update(turnID) { $0.checking = true; $0.canCheckStatus = false } }

    func finishCheck(_ turnID: String, _ result: StatusCheckResult) {
        update(turnID) { turn in
            turn.checking = false
            if result.outcome == "running" {
                turn.canCheckStatus = true
                turn.message = "The run is still going. Check again in a moment."
                return
            }
            turn.phase = TurnPhase(outcome: result.outcome)
            Self.settle(&turn, result)
        }
    }

    // MARK: Events

    func apply(_ event: UiEvent) {
        switch event {
        case .turnStarted, .turnProgress: streamedItems += 1
        case .turnTextDelta(let id, _, let delta):
            let first = entries.contains { if case .assistant(let turn) = $0 { return turn.turnID == id && turn.text.isEmpty }; return false }
            if first || delta.contains("\n\n") { streamedItems += 1 }
        case .turnTextReplace: streamedItems += 1
        default: break
        }
        switch event {
        case .stateChanged(let state):
            snapshot = state
        case .turnStarted(let id, let provider, _):
            bindUser(id)
            entries.append(.assistant(AssistantTurn(turnID: id, provider: provider)))
        case .turnBusy(let id):
            dropPlaceholder(id)
            bindUser(id, refusal: "Not sent: the agent is busy.")
            addNotice("The agent is busy with a run started from another client. Wait for it to finish, or stop it in the client that started it.",
                      tone: .warning)
        case .turnRejected(let id, _, let message):
            dropPlaceholder(id)
            bindUser(id, refusal: "Not sent.")
            addNotice(message, tone: .error)
        case .turnAccepted(let id):
            update(id) { $0.accepted = true; if $0.phase == .thinking { $0.phase = .accepted } }
        case .turnStopping(let id):
            update(id) { $0.phase = .stopping }
        case .turnProgress(let id, let kind, let callID, let name, let state, let outcome):
            update(id) { turn in
                var step = ActivityStep(id: callID ?? "\(kind)-\(turn.steps.count)", kind: kind, name: name, state: state, outcome: outcome)
                if !(step.kind == "tool" && step.state == "started") { step.ended = step.started }
                if let index = callID.flatMap({ call in turn.steps.firstIndex { $0.id == call } }) {
                    var merged = step
                    merged.name = step.name ?? turn.steps[index].name
                    merged.started = turn.steps[index].started
                    merged.ended = step.isRunning ? nil : Date()
                    turn.steps[index] = merged
                } else {
                    turn.steps.append(step)
                    if turn.steps.count > Self.maxSteps { turn.steps.removeFirst(turn.steps.count - Self.maxSteps) }
                }
            }
        case .turnTextDelta(let id, let segment, let delta):
            update(id) { turn in
                if turn.segment != segment { turn.text = "" }
                turn.segment = segment
                turn.text += delta
            }
        case .turnTextReplace(let id, let segment, let text):
            update(id) { $0.segment = segment; $0.text = text }
        case .turnTerminal(let id, let result, let canCheck):
            update(id) { turn in
                turn.phase = TurnPhase(outcome: result.outcome)
                turn.canCheckStatus = canCheck
                Self.settle(&turn, result)
            }
        }
        tick += 1
    }

    private static func settle(_ turn: inout AssistantTurn, _ result: StatusCheckResult) {
        turn.storageFailed = result.storageFailed
        switch turn.phase {
        case .completed:
            if let text = result.finalText { turn.text = text }
            turn.message = nil
        case .cancelled:
            turn.message = "Stopped."
        case .failed:
            if result.storageFailed, let text = result.finalText { turn.text = text }
            turn.message = result.errorMessage ?? "The run failed."
        default:
            turn.message = result.errorMessage ?? "Run outcome unknown. Check history or workspace before repeating the request."
        }
    }

    /// A turn that was refused never ran: its "Working…" card goes away.
    private func dropPlaceholder(_ turnID: String) {
        entries.removeAll { if case .assistant(let turn) = $0 { return turn.turnID == turnID && turn.text.isEmpty }; return false }
    }

    /// Ties the oldest unbound message to its turn, or marks the message already
    /// bound to this turn as refused.
    private func bindUser(_ turnID: String, refusal: String? = nil) {
        let index = entries.firstIndex {
            if case .user(let message) = $0 { return message.turnID == turnID }
            return false
        } ?? entries.firstIndex {
            if case .user(let message) = $0 { return message.turnID == nil && message.refusal == nil }
            return false
        }
        guard let index, case .user(var message) = entries[index] else { return }
        message.turnID = turnID
        if let refusal { message.refusal = refusal }
        entries[index] = .user(message)
    }

    private func update(_ turnID: String, _ change: (inout AssistantTurn) -> Void) {
        guard let index = entries.lastIndex(where: { if case .assistant(let turn) = $0 { return turn.turnID == turnID }; return false }),
              case .assistant(var turn) = entries[index] else { return }
        change(&turn)
        entries[index] = .assistant(turn)
    }
}
