import Foundation
import Security

func randomHex(bytes count: Int) -> String {
    var bytes = [UInt8](repeating: 0, count: count)
    precondition(SecRandomCopyBytes(kSecRandomDefault, count, &bytes) == errSecSuccess)
    return bytes.map { String(format: "%02x", $0) }.joined()
}

/// Provider counters seen by this client since startup.
struct UsageTracker {
    private var last: RunUsage?
    private var totals: [(String, [(String, JSON)])] = []

    private static func numbers(_ value: JSON, prefix: String = "") -> [(String, JSON)] {
        switch value {
        case .object(let pairs):
            return pairs.flatMap { numbers($0.1, prefix: prefix + $0.0 + ".") }
        case .int, .double:
            return [(String(prefix.dropLast()), value)]
        default:
            return []
        }
    }

    private static func sum(_ a: JSON, _ b: JSON) -> JSON {
        if case .int(let x) = a, case .int(let y) = b { return .int(x &+ y) }
        func number(_ v: JSON) -> Double { if case .int(let i) = v { return Double(i) }; if case .double(let d) = v { return d }; return 0 }
        return .double(number(a) + number(b))
    }

    mutating func add(_ event: JSON) {
        guard let provider = event["provider"]?.string else { return }
        let counters = Self.numbers(event["usage"] ?? .null)
        last = RunUsage(provider: provider, counters: counters, usageIsIncomplete: event["usage_is_incomplete"]?.bool == true,
                        model: event["model"]?.string, durationMS: event["duration_ms"]?.int,
                        historyTurnsIncluded: event["history_turns_included"]?.int,
                        historyTruncated: event["history_truncated"]?.bool)
        for (key, value) in counters where key.lowercased().hasSuffix("tokens") {
            let row = totals.firstIndex { $0.0 == provider } ?? { totals.append((provider, [])); return totals.count - 1 }()
            if let at = totals[row].1.firstIndex(where: { $0.0 == key }) {
                totals[row].1[at].1 = Self.sum(totals[row].1[at].1, value)
            } else {
                totals[row].1.append((key, value))
            }
        }
    }

    var snapshot: UsageSnapshot { UsageSnapshot(lastRun: last, totals: totals) }
}

enum Setting {
    case provider(String)
    case model(String?)
    case effort(String?)
    case memory(Int?)
    case activity(Bool)
}

private final class Turn {
    var ref: Pending
    var sending = false
    var stop = false
    var done = false
    var sequence = 0
    var segment = 0

    init(_ ref: Pending) { self.ref = ref }
}

/// One private chat, one served session and at most one active turn. An actor
/// stands in for the Python controller's lock: every state change is a
/// synchronous step, and network waits happen outside it.
actor Controller {
    private let api: AgentBackend
    private let store: StateStore
    private let emit: (UiEvent) -> Void
    private var caps: Discovery
    private var state: ClientState
    private var turn: Turn?
    private var usage = UsageTracker()
    private var checks: [(String, Pending)] = []
    private var closed = false
    private var workers: [UUID: Task<Void, Never>] = [:]
    let recovery: Pending?

    init(api: AgentBackend, caps: Discovery, store: StateStore, emit: @escaping (UiEvent) -> Void) throws {
        self.api = api
        self.caps = caps
        self.store = store
        self.emit = emit
        let fallback = caps.usable(caps.provider) != nil ? caps.provider : nil
        var loaded = try store.load(defaultProvider: fallback)
        do {
            try caps.validate(provider: loaded.selected, tuning: loaded.tuning)
        } catch let error as ControllerError {
            // Never silently turn recall back on if a saved depth is invalid.
            if error.code == "invalid_history" { throw error }
            loaded.selected = nil
            loaded.tuning.model = nil
            loaded.tuning.effort = nil
        }
        state = loaded
        recovery = loaded.pending
        if let pending = loaded.pending, pending.runID != nil { checks.append((pending.turnID, pending)) }
    }

    // MARK: Reads

    func snapshot() -> ChatSnapshot {
        let provider = caps.usable(state.selected)
        var actions: Set<String> = ["usage", "activity", "history"]
        if turn != nil {
            actions.insert("cancel")
        } else {
            if caps.providers.contains(where: { caps.usable($0.name) != nil }) { actions.insert("cli") }
            if let provider {
                actions.insert("submit")
                if provider.modelFixed == nil, provider.modelAllowed?.isEmpty != true { actions.insert("model") }
                if !provider.efforts.isEmpty { actions.insert("effort") }
                if caps.history.turnsMax > 0 { actions.insert("memory") }
            }
        }
        return ChatSnapshot(
            revision: state.revision, startupSession: caps.session, defaultProvider: caps.provider,
            providers: caps.providers, settings: caps.settings, historyLimits: caps.history,
            selectedProvider: state.selected, tuning: state.tuning, activityEnabled: state.activity,
            activeTurnID: turn?.ref.turnID, effectiveActions: actions)
    }

    func usageSnapshot() throws -> UsageSnapshot {
        try open()
        return usage.snapshot
    }

    func history(limit: Int, before: String?) async throws -> HistoryPage {
        try open()
        return try await api.history(session: caps.session, limit: limit, before: before)
    }

    private func open() throws {
        if closed { throw ControllerError("closed", "Client stopped.") }
    }

    // MARK: Writes. Each is one atomic step.

    /// Everything the web gateway checks before sending, then the send.
    func send(text: String, key: String, revision: Int) throws -> String {
        try open()
        let snap = snapshot()
        if state.recent.contains(key) { throw Problem(409, "duplicate", "Already processed.") }
        if snap.activeTurnID != nil {
            throw Problem(409, "busy", "A Web turn is active.", extra: [("scope", "own")])
        }
        if snap.revision != revision { throw Problem(409, "stale_revision", "State changed. Refresh the snapshot.") }
        if !snap.effectiveActions.contains("submit") { throw Problem(409, "disabled", "This action is unavailable.") }
        try require(!text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !text.contains("\u{0}"))
        _ = try caps.encode(provider: snap.selectedProvider, tuning: snap.tuning, prompt: text)
        guard let id = try submit(text: text, key: key) else { throw Problem(409, "duplicate", "Already processed.") }
        return id
    }

    func change(action: String, value: JSON, key: String, revision: Int) throws -> ChatSnapshot {
        try open()
        let snap = snapshot()
        if state.recent.contains(key) { throw Problem(409, "duplicate", "Already processed.") }
        if snap.revision != revision { throw Problem(409, "stale_revision", "State changed. Refresh the snapshot.") }
        if !snap.effectiveActions.contains(action) { throw Problem(409, "disabled", "This action is unavailable.") }
        let setting: Setting
        switch action {
        case "cli":
            guard let name = value.string else { throw Problem() }
            if caps.usable(name) == nil { throw Problem(409, "disabled", "CLI unavailable.") }
            setting = .provider(name)
        case "model", "effort":
            try require(value.isNull || value.string != nil)
            setting = action == "model" ? .model(value.string) : .effort(value.string)
        case "memory":
            try require(value.isNull || value.int != nil)
            setting = .memory(value.int)
        case "activity":
            guard let flag = value.bool else { throw Problem() }
            setting = .activity(flag)
        default:
            throw Problem()
        }
        return try apply(setting, key: key)
    }

    func cancel(turnID: String) throws -> Bool {
        try open()
        return stop(turnID)
    }

    /// One status lookup for a turn whose outcome was uncertain.
    func check(turnID: String) async throws -> StatusCheckResult {
        try open()
        guard let ref = checks.first(where: { $0.0 == turnID })?.1 else {
            throw ControllerError("stale", "This status check is no longer available.")
        }
        guard let run = ref.runID else { throw ControllerError("stale", "This status check is no longer available.") }
        let event: JSON?
        do {
            event = try await api.lookup(runID: run, provider: ref.provider)
        } catch let error as ControllerError {
            return StatusCheckResult("uncertain", errorCode: error.code, errorMessage: error.message)
        }
        if let event, let index = checks.firstIndex(where: { $0.0 == turnID }) {
            checks.remove(at: index)
            usage.add(event)
            if state.pending == ref { var next = state; next.pending = nil; try save(next) }
        }
        return Controller.result(event)
    }

    private func save(_ next: ClientState, changed: Bool = false) throws {
        var value = next
        if changed { value.revision += 1 }
        try store.save(value)
        state = value
    }

    private func changed() {
        emit(.stateChanged(snapshot()))
    }

    private func apply(_ setting: Setting, key: String) throws -> ChatSnapshot {
        var next = try state.claim(key)
        if case .activity(let flag) = setting {
            next.activity = flag
        } else {
            if turn != nil { throw ControllerError("busy", "Wait for the current run to finish.") }
            switch setting {
            case .provider(let name):
                if name != next.selected { next.selected = name; next.tuning.model = nil; next.tuning.effort = nil }
            case .model(let model): next.tuning.model = model
            case .effort(let effort): next.tuning.effort = effort
            case .memory(let turns): next.tuning.historyTurns = turns
            case .activity: break
            }
            try caps.validate(provider: next.selected, tuning: next.tuning)
        }
        try save(next, changed: true)
        let result = snapshot()
        emit(.stateChanged(result))
        return result
    }

    private func submit(text: String, key: String) throws -> String? {
        if state.recent.contains(key) { return nil }
        let next = try state.claim(key)
        let id = randomHex(bytes: 16)
        if turn != nil {
            try save(next)
            emit(.turnBusy(turn: id))
            return id
        }
        let body: Data
        do {
            body = try caps.encode(provider: next.selected, tuning: next.tuning, prompt: text)
        } catch let error as ControllerError {
            try save(next)
            emit(.turnRejected(turn: id, reason: error.code, message: error.message))
            return id
        }
        let active = Turn(Pending(turnID: id, provider: next.selected ?? ""))
        var withPending = next
        withPending.pending = active.ref
        try save(withPending, changed: true)
        turn = active
        emit(.turnStarted(turn: id, provider: active.ref.provider, cancellable: true))
        changed()
        spawn { await $0.run(active, body) }
        return id
    }

    // MARK: Turn lifecycle

    private func spawn(_ work: @escaping (Controller) async -> Void) {
        let id = UUID()
        workers[id] = Task {
            await work(self)
            self.workerFinished(id)
        }
    }

    private func workerFinished(_ id: UUID) { workers[id] = nil }

    private func run(_ active: Turn, _ body: Data) async {
        let id = active.ref.turnID
        do {
            if active.stop { return }
            active.sending = true
            let run: String
            do {
                run = try await api.submit(body: body)
            } catch let error as ControllerError {
                if error.status == 409 && error.code == "busy" {
                    finish(active, .turnBusy(turn: id))
                } else if let status = error.status, (400..<500).contains(status) {
                    if status == 404 || status == 409 { try await refresh() }
                    finish(active, .turnRejected(turn: id, reason: error.code, message: error.message))
                } else {
                    uncertain(active, error)
                }
                return
            }
            active.ref.runID = run
            var next = state
            next.pending = active.ref
            try save(next)
            emit(.turnAccepted(turn: id))
            if active.stop { spawn { await $0.cancelRun(active) } }
            try await follow(active)
        } catch let error as ControllerError {
            uncertain(active, error)
        } catch {
            uncertain(active, invalidResponse())
        }
    }

    private func refresh() async throws {
        let fresh = try? await api.discover()
        guard let fresh, fresh.session == caps.session else {
            closed = true
            checks.removeAll()
            return
        }
        caps = fresh
        do { try caps.validate(provider: state.selected, tuning: state.tuning) } catch let error as ControllerError {
            if error.code == "invalid_history" { throw error }
            state.selected = nil
            state.tuning.model = nil
            state.tuning.effort = nil
        }
    }

    private func follow(_ active: Turn) async throws {
        let ref = active.ref
        guard let run = ref.runID else { return }
        var pollOnly = false
        var failures = 0
        while !active.done {
            if !pollOnly {
                do {
                    stream: for try await event in api.events(runID: run, provider: ref.provider, after: active.sequence) {
                        if active.done { return }
                        guard let sequence = event["sequence"]?.int else { throw invalidResponse() }
                        if sequence <= active.sequence { continue }
                        if sequence != active.sequence + 1 { break stream }
                        if terminalEvents.contains(event["type"]?.string ?? "") {
                            complete(active, event)
                            return
                        }
                        try progress(active, event)
                        active.sequence = sequence
                        failures = 0
                    }
                    pollOnly = false
                } catch let error as ControllerError {
                    if [401, 403, 404].contains(error.status ?? 0) { throw error }
                    pollOnly = error.status == 410
                }
            }
            if active.done { return }
            do {
                if let event = try await api.lookup(runID: run, provider: ref.provider) {
                    complete(active, event)
                    return
                }
                failures = 0
            } catch let error as ControllerError {
                failures += 1
                if [401, 403, 404].contains(error.status ?? 0) || failures >= 3 { throw error }
            }
            let end = Date().addingTimeInterval(0.25 * pow(2, Double(failures)))
            while !active.done && Date() < end { try await Task.sleep(nanoseconds: 50_000_000) }
        }
    }

    private func progress(_ active: Turn, _ event: JSON) throws {
        let id = active.ref.turnID
        switch event["type"]?.string ?? "" {
        case "run.started":
            emit(.turnProgress(turn: id, kind: "input", callID: nil, name: nil, state: "started", outcome: nil))
        case "assistant.delta", "assistant.message":
            guard let text = event["text"]?.string else { throw invalidResponse() }
            if event["type"]?.string == "assistant.delta" {
                emit(.turnTextDelta(turn: id, segment: String(active.segment), delta: text))
            } else {
                emit(.turnTextReplace(turn: id, segment: String(active.segment), text: text))
            }
        case let kind where kind == "tool.started" || kind == "tool.completed":
            if kind == "tool.started" { active.segment += 1 }
            emit(.turnProgress(turn: id, kind: "tool", callID: event["call_id"]?.string, name: event["tool"]?.string,
                               state: String(kind.dropFirst(5)), outcome: event["outcome"]?.string))
        default:
            break
        }
    }

    private func stop(_ id: String) -> Bool {
        guard let active = turn, active.ref.turnID == id else { return false }
        if !active.stop {
            active.stop = true
            emit(.turnStopping(turn: id))
            if !active.sending {
                finish(active, .turnTerminal(turn: id, result: StatusCheckResult("cancelled"), canCheckStatus: false))
            } else if active.ref.runID != nil {
                spawn { await $0.cancelRun(active) }
            }
        }
        return true
    }

    private func cancelRun(_ active: Turn) async {
        guard let run = active.ref.runID else { return }
        do {
            try await api.cancel(runID: run)
            if let event = try await api.lookup(runID: run, provider: active.ref.provider) { complete(active, event) }
        } catch {
            // A broken cancel response cannot decide the outcome. Keep reading.
        }
    }

    static func result(_ event: JSON?) -> StatusCheckResult {
        guard let event else { return StatusCheckResult("running") }
        let status = event["status"]?.string ?? "failed"
        if status == "failed" {
            let error = safeError(status: nil, data: event)
            let storage = error.code == "storage_failed"
            return StatusCheckResult("failed", finalText: storage ? event["response"]?.string : nil,
                                     errorCode: error.code, errorMessage: error.message, storageFailed: storage)
        }
        return StatusCheckResult(status, finalText: status == "completed" ? event["response"]?.string : nil)
    }

    private func complete(_ active: Turn, _ event: JSON) {
        finish(active, .turnTerminal(turn: active.ref.turnID, result: Controller.result(event), canCheckStatus: false), event)
    }

    private func uncertain(_ active: Turn, _ error: ControllerError) {
        let message = error.status == 401 || error.status == 403
            ? error.message : "Run outcome unknown. Check history or workspace before repeating the request."
        let result = StatusCheckResult("uncertain", errorCode: error.code, errorMessage: message)
        finish(active, .turnTerminal(turn: active.ref.turnID, result: result, canCheckStatus: active.ref.runID != nil))
    }

    private func finish(_ active: Turn, _ terminal: UiEvent, _ event: JSON? = nil) {
        guard turn === active else { return }
        var isUncertain = false
        if case .turnTerminal(_, let result, _) = terminal, result.outcome == "uncertain" { isUncertain = true }
        if isUncertain, active.ref.runID != nil {
            checks.removeAll { $0.0 == active.ref.turnID }
            checks.append((active.ref.turnID, active.ref))
            if checks.count > 16 { checks.removeFirst(checks.count - 16) }
        }
        if let event { usage.add(event) }
        active.done = true
        turn = nil
        var next = state
        next.pending = isUncertain ? active.ref : nil
        do { try save(next, changed: true) } catch { closed = true }
        emit(terminal)
        changed()
    }

    /// Stops the active turn and waits up to `timeout` for workers.
    func shutdown(timeout: TimeInterval = 3) async {
        closed = true
        if let active = turn { _ = stop(active.ref.turnID) }
        let end = Date().addingTimeInterval(timeout)
        while !workers.isEmpty && Date() < end { try? await Task.sleep(nanoseconds: 20_000_000) }
        workers.values.forEach { $0.cancel() }
    }
}
