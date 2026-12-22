import Foundation
import Observation

enum SidebarItem: String, CaseIterable, Identifiable {
    case conversation, history, usage, host

    var id: String { rawValue }

    var title: String {
        switch self {
        case .conversation: return "Conversation"
        case .history: return "History"
        case .usage: return "Usage"
        case .host: return "Host"
        }
    }

    var symbol: String {
        switch self {
        case .conversation: return "bubble.left.and.bubble.right"
        case .history: return "clock"
        case .usage: return "chart.bar"
        case .host: return "server.rack"
        }
    }
}

enum AppPhase: Equatable {
    case needsSetup
    case connecting(host: String)
    case ready
    case failed(ConnectionState)
}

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

/// Everything the views need: connection state, the controller and the
/// conversation. Platform shells own one instance and nothing else.
@MainActor
@Observable
final class AppModel {
    var phase: AppPhase = .needsSetup
    var profile: BackendProfile?
    var selection: SidebarItem = .conversation
    var showInspector = true
    var showConnect = false
    var connectMessage: String?
    var draft = ""
    var usage: UsageSnapshot?
    var banner: String?

    let chat = ChatStore()
    let history = HistoryModel()

    private var controller: Controller?
    private var generation = 0
    private var eventTask: Task<Void, Never>?
    private var notificationsRequested = false

    // MARK: Derived

    var host: String { profile?.server.host ?? "" }
    var subtitle: String {
        guard case .ready = phase, let snapshot = chat.snapshot else { return host }
        return "\(host) · \(snapshot.startupSession)"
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

    func start() {
        do {
            profile = try ProfileStore.load()
        } catch let problem as SetupError {
            profile = nil
            connectMessage = problem.message
        } catch {
            profile = nil
        }
        if profile == nil { phase = .needsSetup; showConnect = true } else { connect() }
    }

    func connect() {
        guard let profile else { phase = .needsSetup; showConnect = true; return }
        generation += 1
        let current = generation
        let old = controller
        controller = nil
        eventTask?.cancel()
        chat.reset()
        usage = nil
        banner = nil
        phase = .connecting(host: profile.server.host ?? "")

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
                await refreshUsage()
            } catch {
                guard current == generation else { return }
                phase = .failed(ConnectionState.from(error))
            }
        }
    }

    /// Saves a connection from the sheet. Returns a problem to show, or nil.
    func saveConnection(server: String, token: String) -> String? {
        do {
            let url = try ServerURL.parse(server)
            let secret = try ServerURL.validateToken(token)
            guard ProfileStore.save(server: url, token: secret) else {
                return "The connection could not be saved to the Keychain."
            }
            profile = BackendProfile(server: url, token: secret, fromEnvironment: false)
            showConnect = false
            connect()
            return nil
        } catch let problem as SetupError {
            return problem.message
        } catch {
            return "That input could not be used."
        }
    }

    func forget() {
        ProfileStore.forget()
        profile = nil
        generation += 1
        eventTask?.cancel()
        let old = controller
        controller = nil
        chat.reset()
        Task { await old?.shutdown() }
        phase = .needsSetup
        showConnect = true
    }

    /// Graceful quit: cancels this app's own run within the shutdown budget.
    func shutdown() async {
        generation += 1
        eventTask?.cancel()
        let old = controller
        controller = nil
        await old?.shutdown(timeout: 3)
    }

    // MARK: Conversation

    private func handle(_ event: UiEvent) {
        chat.apply(event)
        if case .turnTerminal(_, let result, _) = event {
            Notifier.finished(provider: chat.snapshot?.selectedProvider, outcome: result.outcome)
            Task { await refreshUsage(); await history.reload() }
        }
    }

    func send() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard canSend, let controller, !text.isEmpty else { return }
        let revision = chat.snapshot?.revision ?? 0
        let id = chat.addUser(text)
        draft = ""
        if !notificationsRequested { notificationsRequested = true; Notifier.requestAuthorization() }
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
