import Foundation
import Observation

@MainActor
@Observable
final class HistoryModel {
    private(set) var exchanges: [Exchange] = []
    private(set) var hasMore = false
    private(set) var loading = false
    private(set) var failure: String?
    private var cursor: String?
    var fetch: ((_ limit: Int, _ before: String?) async throws -> HistoryPage)?

    func reload() async { exchanges = []; cursor = nil; hasMore = false; await more() }

    func more() async {
        guard let fetch, !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let page = try await fetch(20, cursor)
            exchanges += page.exchanges
            hasMore = page.hasMore
            cursor = page.nextCursor
            failure = nil
        } catch let error as ControllerError {
            failure = Problem.translate(error).message
        } catch {
            failure = "History is unavailable."
        }
    }
}

/// One saved agent: its controller, conversation, history and usage. The app
/// holds one of these per connection; today the UI shows one.
@MainActor
@Observable
final class ConnectionSession {
    var phase: AppPhase = .needsSetup
    var profile: BackendProfile?
    var draft = ""
    var usage: UsageSnapshot?
    var banner: String?

    let chat = ChatStore()
    let history = HistoryModel()
    /// Called after every visible change so the app can aggregate across connections.
    @ObservationIgnored var onChange: (() -> Void)?
    @ObservationIgnored var onFinished: ((ConnectionSession, String, String?) -> Void)?

    private var controller: Controller?
    private var generation = 0
    private var eventTask: Task<Void, Never>?
    private var notificationsRequested = false
    private var lastPrompt: String?

    var id: String { profile?.connection.id ?? "unconfigured" }

    init(profile: BackendProfile?) {
        self.profile = profile
    }

    // MARK: Derived

    var host: String { profile?.server.host ?? "" }
    /// host:port as the operator typed it.
    var authority: String {
        guard let url = profile?.server, let host = url.host else { return "" }
        return url.port.map { "\(host):\($0)" } ?? host
    }

    var pillState: PillState {
        if case .failed = phase { return .error }
        if chat.activeTurn != nil { return .working }
        let needsCheck = chat.entries.contains {
            if case .assistant(let turn) = $0 { return turn.phase == .uncertain && turn.canCheckStatus }
            return false
        }
        return needsCheck ? .error : .idle
    }

    /// Steps of the running turn, or of the last turn when idle.
    var bottleSteps: [ActivityStep] {
        if let turn = chat.activeTurn { return turn.steps }
        for entry in chat.entries.reversed() { if case .assistant(let turn) = entry { return turn.steps } }
        return []
    }

    var effortTitle: String {
        guard let effort = chat.snapshot?.tuning.effort else { return "Default effort" }
        return effort.capitalized + " effort"
    }

    var modelTitle: String {
        chat.snapshot?.tuning.model ?? selectedProvider?.modelFixed ?? "Service default model"
    }

    /// The newest turn that can be asked for its outcome.
    var statusCheckTurn: String? {
        for entry in chat.entries.reversed() { if case .assistant(let turn) = entry, turn.canCheckStatus { return turn.turnID } }
        return nil
    }

    var actions: Set<String> { chat.snapshot?.effectiveActions ?? [] }
    var isWorking: Bool { chat.activeTurn != nil }
    var canSend: Bool {
        actions.contains("submit") && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    var selectedProvider: ProviderInfo? {
        chat.snapshot.flatMap { snapshot in snapshot.providers.first { $0.name == snapshot.selectedProvider } }
    }

    // MARK: Connection

    func connect() {
        guard let profile else { phase = .needsSetup; return }
        generation += 1
        let current = generation
        let old = controller
        controller = nil
        eventTask?.cancel()
        chat.reset()
        usage = nil
        banner = nil
        phase = .connecting(host: profile.server.host ?? "")
        onChange?()

        Task {
            await old?.shutdown()
            guard current == generation else { return }
            do {
                let backend = try HAgentBackend(server: profile.server, token: profile.token)
                let caps = try await backend.discover()
                let store = try StateStore(directory: ProfileStore.stateDirectory(),
                                           scope: [profile.server.absoluteString, caps.session])
                let (stream, continuation) = AsyncStream<UiEvent>.makeStream()
                let started = try Controller(api: backend, caps: caps, store: store, emit: { continuation.yield($0) })
                let initial = await started.snapshot()
                guard !initial.providers.isEmpty, initial.providers.contains(where: { $0.name == initial.defaultProvider }) else {
                    throw invalidResponse()
                }
                guard current == generation else { await started.shutdown(); return }
                controller = started
                chat.snapshot = initial
                chat.recover(started.recovery)
                history.fetch = { limit, before in try await started.history(limit: limit, before: before) }
                eventTask = Task {
                    for await event in stream { self.handle(event) }
                }
                phase = .ready
                onChange?()
                await refreshUsage()
            } catch {
                guard current == generation else { return }
                phase = .failed(ConnectionState.from(error))
                onChange?()
            }
        }
    }

    /// Stops this connection and drops its state. The caller removes it from the Keychain.
    func close() async {
        generation += 1
        eventTask?.cancel()
        let old = controller
        controller = nil
        chat.reset()
        await old?.shutdown(timeout: 3)
    }

    // MARK: Conversation

    private func handle(_ event: UiEvent) {
        chat.apply(event)
        onChange?()
        if case .turnTerminal(let turnID, let result, _) = event {
            onFinished?(self, result.outcome, lastPrompt)
            Task {
                await refreshUsage()
                if result.outcome == "completed", let run = usage?.lastRun { chat.setUsage(turnID, UsageSummary.text(run)) }
                await history.reload()
            }
        }
    }

    func send() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard canSend, let controller, !text.isEmpty else { return }
        let revision = chat.snapshot?.revision ?? 0
        let via = chat.snapshot?.selectedProvider.map { name -> String in
            let effort = chat.snapshot?.tuning.effort.map { " (\($0.capitalized))" } ?? ""
            return "Sent via \(Brand.displayName(name))\(effort)"
        }
        let id = chat.addUser(text, via: via)
        draft = ""
        lastPrompt = text
        if !notificationsRequested { notificationsRequested = true; Notifier.shared.requestAuthorization() }
        Task {
            do {
                _ = try await controller.send(text: text, key: randomHex(bytes: 16), revision: revision)
            } catch {
                chat.refuse(id, report(error, refreshing: controller))
            }
        }
    }

    func stop() {
        guard let controller, let turn = chat.activeTurn else { return }
        Task {
            do {
                if !(try await controller.cancel(turnID: turn.turnID)) {
                    chat.addNotice("That run already ended.", tone: .info)
                }
            } catch {
                banner = report(error, refreshing: controller)
            }
        }
    }

    func change(_ action: String, _ value: JSON) {
        guard let controller else { return }
        let revision = chat.snapshot?.revision ?? 0
        Task {
            do {
                chat.snapshot = try await controller.change(action: action, value: value, key: randomHex(bytes: 16), revision: revision)
            } catch {
                banner = report(error, refreshing: controller)
            }
        }
    }

    func check(_ turnID: String) {
        guard let controller else { return }
        chat.beginCheck(turnID)
        Task {
            do {
                chat.finishCheck(turnID, try await controller.check(turnID: turnID))
            } catch {
                chat.finishCheck(turnID, StatusCheckResult("uncertain", errorMessage: "That status check is no longer available."))
            }
            await refreshUsage()
            onChange?()
        }
    }

    func refreshUsage() async {
        guard let controller else { return }
        usage = try? await controller.usageSnapshot()
    }

    /// Turns an error into fixed text, and re-reads the snapshot when it was stale.
    private func report(_ error: Error, refreshing controller: Controller) -> String {
        let problem: Problem
        if let known = error as? Problem { problem = known }
        else if let failure = error as? ControllerError { problem = Problem.translate(failure) }
        else { problem = Problem(500, "internal", "Something went wrong.") }
        if problem.code == "stale_revision" || problem.code == "duplicate" {
            Task { chat.snapshot = await controller.snapshot() }
        }
        return problem.message
    }
}
