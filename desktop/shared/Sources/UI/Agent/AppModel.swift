import Foundation
import Observation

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
            exchanges += page.exchanges.reversed()   // pages are oldest-first; the list shows newest first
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
    var showHistory = false
    var showHost = false
    /// iPhone: the status and controls sheet (the sidebar content).
    var showStatus = false
    var showConnect = false
    var showActivityBottle = true
    #if SNAPSHOTS
    /// Development driver only: asks the transcript to scroll away from the end.
    var scrollAwayRequest = 0
    #endif
    var notificationPreview = Preferences.notificationPreview {
        didSet { Preferences.notificationPreview = notificationPreview }
    }
    var notificationsEnabled = Preferences.notifications {
        didSet { Preferences.notifications = notificationsEnabled }
    }
    var connectMessage: String?
    var draft = ""
    var usage: UsageSnapshot?
    var banner: String?

    let chat = ChatStore()
    let history = HistoryModel()

    /// Saved exchanges shown on connect, and per scroll-up page.
    static let hydrateCount = 4
    static let olderPage = 5

    private var controller: Controller?
    private var started = false
    private var generation = 0
    private var eventTask: Task<Void, Never>?
    private var notificationsRequested = false
    private var lastPrompt: String?

    // MARK: Derived

    var host: String { profile?.server.host ?? "" }
    /// host:port as the operator typed it.
    var authority: String {
        guard let url = profile?.server, let host = url.host else { return "" }
        return url.port.map { "\(host):\($0)" } ?? host
    }
    /// The colleague this window talks to: "h-agent", or an office's lead.
    private(set) var agentName = "h-agent"
    /// Set when the server is an h-mesh office.
    private(set) var office: OfficeInfo?
    /// Live roster and presence of the office, when connected to one.
    private(set) var officeFeed: OfficeFeed?
    /// What the detail area shows in an office: the conversation or one of the office views.
    var section = OfficeSection.chat
    private(set) var board: BoardModel?
    @ObservationIgnored private var officeClient: MeshClient?
    @ObservationIgnored private var officeCapabilities: MeshCapabilities?
    /// Who the office says this token is; a paired device's name.
    private(set) var officeIdentity: MeshIdentity?
    /// A paired device has the office's least privilege: only what its grants allow is offered.
    var officeIsDevice: Bool { officeCapabilities?.isDevice == true }

    /// The port type (tmux, headless, openshell) of the colleague this window talks to.
    var agentPortType: String? { officeFeed?.roster.first { $0.name == agentName }?.portType }
    /// Tickets of this colleague that are not done, once the board has been read.
    var openTicketCount: Int? { board?.openCount(for: agentName) }

    /// Shows the board filtered to this colleague.
    func openTickets() {
        board?.filter = agentName
        section = .board
    }

    /// Whether an office view is available to this token.
    func offers(_ section: OfficeSection) -> Bool {
        guard let capabilities = officeCapabilities else { return section == .chat }
        switch section {
        case .chat: return true
        case .conversations: return capabilities.allows("messages_feed")
        case .alerts: return capabilities.allows("alerts")
        case .board: return capabilities.allows("board_read")
        }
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

    /// Runs once. The window may open and close any number of times; the
    /// connection, the transcript and a running turn belong to the app.
    func start() {
        guard !started else { return }
        started = true
        Notifier.shared.install()
        Notifier.shared.onReply = { [weak self] text in
            guard let self else { return }
            draft = text
            send()
        }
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

    /// Starts (or restarts) the session. With `colleague` set, the existing office connection is kept and
    /// only the colleague changes: no new TCP or TLS session, no new probe, the presence stream keeps running.
    func connect(colleague: MeshAgent? = nil) {
        guard let profile else { phase = .needsSetup; showConnect = true; return }
        generation += 1
        let current = generation
        let old = controller
        controller = nil
        eventTask?.cancel()
        chat.reset()
        usage = nil
        banner = nil
        if colleague == nil { phase = .connecting(host: profile.server.host ?? "") }

        Task {
            await old?.shutdown()
            guard current == generation else { return }
            do {
                var probed: BackendProbe.Result?
                let backend: AgentBackend
                if let colleague, let client = officeClient, let capabilities = officeCapabilities {
                    backend = HMeshBackend(client: client, agent: colleague, capabilities: capabilities)
                } else {
                    let probe = try await BackendProbe.make(server: profile.server, token: profile.token, pin: profile.pin,
                                                            agent: Preferences.lastColleague.isEmpty ? nil : Preferences.lastColleague)
                    probed = probe
                    backend = probe.backend
                }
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
                if let probe = probed {
                    office = probe.office
                    officeClient = probe.client
                    officeCapabilities = probe.capabilities
                    officeIdentity = probe.identity
                    officeFeed?.stop()
                    officeFeed = nil
                    board = (probe.capabilities?.allows("board_read") ?? true) ? probe.client.map(BoardModel.init) : nil
                    if let client = probe.client, let info = probe.office {
                        let feed = OfficeFeed(client: client, roster: info.roster, capabilities: probe.capabilities)
                        feed.onRevoked = { [weak self] in self?.tokenRefused() }
                        feed.start()
                        officeFeed = feed
                    }
                    agentName = probe.agent?.name ?? "h-agent"
                } else if let colleague {
                    agentName = colleague.name
                }
                chat.snapshot = initial
                chat.recover(started.recovery)
                history.fetch = { limit, before in try await started.history(limit: limit, before: before) }
                eventTask = Task {
                    for await event in stream { self.handle(event) }
                }
                phase = .ready
                hydrate(started, generation: current)
                await refreshUsage()
            } catch {
                guard current == generation else { return }
                phase = .failed(refusal(ConnectionState.from(error), status: (error as? ControllerError)?.status))
            }
        }
    }

    /// A 401 for a paired device means the host revoked it; for a typed-in token it is just a refused token.
    private func refusal(_ state: ConnectionState, status: Int?) -> ConnectionState {
        state == .unauthorised && status == 401 && profile?.deviceName != nil ? .revoked : state
    }

    /// The office stopped accepting the token while the app was connected.
    private func tokenRefused() {
        guard case .ready = phase else { return }
        generation += 1
        eventTask?.cancel()
        officeFeed?.stop()
        let old = controller
        controller = nil
        Task { await old?.shutdown() }
        phase = .failed(refusal(.unauthorised, status: 401))
    }

    /// Saves a connection from the sheet. Returns a problem to show, or nil.
    /// The old connection stays untouched until the new one has answered (capabilities read with the new token).
    func saveConnection(server: String, token: String, pin: String = "") async -> String? {
        do {
            let url = try ServerURL.parse(server)
            let secret = try ServerURL.validateToken(token)
            let fingerprint = try ServerURL.validatePin(pin)
            if fingerprint != nil, url.scheme != "https" { return "A certificate pin only applies to an https:// address." }
            do {
                _ = try await BackendProbe.make(server: url, token: secret, pin: fingerprint).backend.discover()
            } catch {
                let state = ConnectionState.from(error)
                return "\(state.title). \(state.detail) Your current connection was not changed."
            }
            guard ProfileStore.save(server: url, token: secret, pin: fingerprint) else {
                return "The connection could not be saved to the Keychain."
            }
            Preferences.lastServer = url.absoluteString
            Preferences.lastPin = fingerprint ?? ""
            profile = BackendProfile(server: url, token: secret, pin: fingerprint, fromEnvironment: false)
            showConnect = false
            connect()
            return nil
        } catch let problem as SetupError {
            return problem.message
        } catch {
            return "That input could not be used."
        }
    }

    /// Opens the Connect sheet from anywhere. A status sheet that is up is closed first, since two sheets cannot stack.
    func openConnect() {
        if showStatus {
            showStatus = false
            Task {
                try? await Task.sleep(nanoseconds: 450_000_000)
                connectMessage = nil
                showConnect = true
            }
        } else {
            connectMessage = nil
            showConnect = true
        }
    }

    /// Pairs this device with the agent from an invite, then connects. Returns a problem to show, or nil.
    /// One attempt only: the host spends the code on the first successful use.
    func pair(_ invite: PairingInvite) async -> String? {
        do {
            let result = try await Pairing.pair(invite, deviceName: DeviceName.current)
            guard ProfileStore.save(server: invite.server, token: result.token, pin: invite.pin, deviceID: result.deviceID, deviceName: result.name) else {
                return "The pairing worked, but it could not be saved to the Keychain. Pair again with a new code."
            }
            Preferences.lastServer = invite.server.absoluteString
            Preferences.lastPin = invite.pin
            profile = BackendProfile(server: invite.server, token: result.token, pin: invite.pin, fromEnvironment: false, deviceName: result.name)
            showConnect = false
            connect()
            return nil
        } catch let failure as PairingError {
            return failure.message
        } catch {
            return "Pairing failed."
        }
    }

    /// Opens a direct chat with another colleague of the office: the same conversation view, one colleague at a time.
    func openChat(with name: String) {
        guard office != nil else { return }
        if section != .chat { section = .chat }
        guard name != agentName else { return }
        Preferences.lastColleague = name
        if let agent = officeFeed?.colleagues.first(where: { $0.name == name }), officeClient != nil {
            connect(colleague: agent)
        } else {
            connect()
        }
    }

    func forget() {
        officeFeed?.stop()
        officeFeed = nil
        officeClient = nil
        officeCapabilities = nil
        officeIdentity = nil
        board = nil
        section = .chat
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
        Notifier.shared.badge(chat.activeTurn == nil ? 0 : 1, attention: pillState == .error)
        if case .turnTerminal(let turnID, let result, _) = event {
            var pills = 0
            var reply: String?
            for entry in chat.entries.reversed() {
                if case .assistant(let turn) = entry, turn.turnID == turnID { pills = turn.steps.count; reply = turn.text; break }
            }
            if let text = NotificationText.make(agent: agentName, session: chat.snapshot?.startupSession ?? "", prompt: lastPrompt,
                                                outcome: result.outcome, pills: pills, reply: reply, errorMessage: result.errorMessage,
                                                showPreview: Preferences.notificationPreview) {
                Notifier.shared.finished(text)
            }
            Task {
                await refreshUsage()
                if result.outcome == "completed", let run = usage?.lastRun { chat.setUsage(turnID, UsageSummary.text(run)) }
                await history.reload()
            }
        }
    }

    /// The transcript comes from the agent, so a relaunch is not an empty chat. The agent
    /// refuses history reads with 409 while a run is going (even one started elsewhere), so a
    /// busy answer is retried until the run is over.
    private func hydrate(_ controller: Controller, generation current: Int) {
        Task {
            for attempt in 0..<60 {
                guard current == generation else { return }
                do {
                    chat.prepend(try await controller.history(limit: Self.hydrateCount, before: nil), jumpToEnd: true)
                    return
                } catch let error as ControllerError where error.code == "busy" {
                    try? await Task.sleep(nanoseconds: UInt64(min(2 + attempt, 8)) * 1_000_000_000)
                } catch {
                    return
                }
            }
        }
    }

    /// Loads the next older page above the transcript (scroll-up).
    func loadOlder() {
        guard let controller, let cursor = chat.beginOlder() else { return }
        Task {
            do {
                chat.prepend(try await controller.history(limit: Self.olderPage, before: cursor))
            } catch {
                chat.failOlder()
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

enum UsageSummary {
    static func short(_ value: Int) -> String {
        value >= 1000 ? (Double(value) / 1000).formatted(.number.precision(.fractionLength(1))) + "k" : String(value)
    }

    static func tokens(_ run: RunUsage, _ suffix: String) -> Int? {
        for (key, value) in run.counters where key.lowercased().hasSuffix(suffix) {
            if case .int(let number) = value { return number }
            if case .double(let number) = value { return Int(number) }
        }
        return nil
    }

    /// "9.4k in / 2.3k out", or nil when the provider reported no token counts.
    static func text(_ run: RunUsage) -> String? {
        guard let input = tokens(run, "input_tokens"), let output = tokens(run, "output_tokens") else { return nil }
        return "\(short(input)) in / \(short(output)) out"
    }
}
