import Foundation
import Observation

enum AppPhase: Equatable {
    case needsSetup
    case connecting(host: String)
    case ready
    case failed(ConnectionState)
}

/// What the views and the platform shell talk to: the saved connections (one
/// `ConnectionSession` each), which one is shown, and window-level state. The
/// views are single-server today, so per-connection members forward to the
/// shown session; the menu-bar pill, the Dock badge and notifications
/// aggregate over all of them.
@MainActor
@Observable
final class AppModel {
    private(set) var sessions: [ConnectionSession] = [ConnectionSession(profile: nil)]
    var activeID: String?

    var showHistory = false
    var showHost = false
    var showConnect = false
    var showActivityBottle = true
    var connectMessage: String?
    var notificationsEnabled = Preferences.notifications {
        didSet { Preferences.notifications = notificationsEnabled }
    }

    let agentName = "h-agent"

    /// The connection shown in the window.
    var session: ConnectionSession {
        sessions.first { $0.id == activeID } ?? sessions[0]
    }

    // MARK: Forwarded to the shown connection

    var phase: AppPhase { session.phase }
    var profile: BackendProfile? { session.profile }
    var chat: ChatStore { session.chat }
    var history: HistoryModel { session.history }
    var usage: UsageSnapshot? { session.usage }
    var banner: String? {
        get { session.banner }
        set { session.banner = newValue }
    }
    var draft: String {
        get { session.draft }
        set { session.draft = newValue }
    }
    var host: String { session.host }
    var authority: String { session.authority }
    var pillState: PillState { session.pillState }
    var bottleSteps: [ActivityStep] { session.bottleSteps }
    var effortTitle: String { session.effortTitle }
    var modelTitle: String { session.modelTitle }
    var statusCheckTurn: String? { session.statusCheckTurn }
    var actions: Set<String> { session.actions }
    var isWorking: Bool { session.isWorking }
    var canSend: Bool { session.canSend }
    var selectedProvider: ProviderInfo? { session.selectedProvider }

    func send() { session.send() }
    func stop() { session.stop() }
    func change(_ action: String, _ value: JSON) { session.change(action, value) }
    func check(_ turnID: String) { session.check(turnID) }
    func refreshUsage() async { await session.refreshUsage() }
    func connect() {
        if session.profile == nil { showConnect = true } else { session.connect() }
    }

    // MARK: Aggregates over every connection

    /// Runs in progress anywhere.
    var workingCount: Int { sessions.filter(\.isWorking).count }
    var needsAttention: Bool { sessions.contains { $0.pillState == .error } }
    var aggregateState: PillState {
        if needsAttention { return .error }
        return workingCount > 0 ? .working : .idle
    }
    /// Pills in flight across all connections, for the menu-bar count.
    var aggregateSteps: Int { sessions.filter(\.isWorking).reduce(0) { $0 + $1.bottleSteps.count } }

    // MARK: Lifecycle

    func start() {
        Notifier.shared.install()
        Notifier.shared.onReply = { [weak self] text in
            guard let self else { return }
            draft = text
            send()
        }
        var profiles = [BackendProfile]()
        do {
            profiles = try ProfileStore.load()
        } catch let problem as SetupError {
            connectMessage = problem.message
        } catch {}
        if profiles.isEmpty {
            sessions = [adopt(ConnectionSession(profile: nil))]
            showConnect = true
        } else {
            sessions = profiles.map { adopt(ConnectionSession(profile: $0)) }
            activeID = sessions.first?.id
            sessions.forEach { $0.connect() }
        }
    }

    private func adopt(_ session: ConnectionSession) -> ConnectionSession {
        session.onChange = { [weak self] in self?.refreshBadge() }
        session.onFinished = { [weak self] finished, outcome, prompt in
            guard let self else { return }
            let name = sessions.count > 1 ? "\(agentName) · \(finished.profile?.connection.name ?? "")" : agentName
            Notifier.shared.finished(agent: name, session: finished.chat.snapshot?.startupSession ?? "",
                                     prompt: prompt, outcome: outcome)
        }
        return session
    }

    private func refreshBadge() {
        Notifier.shared.badge(workingCount, attention: needsAttention)
    }

    /// Saves the connection from the sheet (single-server UI: it replaces the primary one).
    /// Returns a problem to show, or nil.
    func saveConnection(server: String, token: String) -> String? {
        do {
            let url = try ServerURL.parse(server)
            let secret = try ServerURL.validateToken(token)
            let connection = Connection(id: session.profile?.connection.id ?? ProfileStore.primaryID,
                                        name: url.host ?? "agent", server: url)
            guard ProfileStore.save(connection, token: secret) else {
                return "The connection could not be saved to the Keychain."
            }
            let profile = BackendProfile(connection: connection, token: secret, fromEnvironment: false)
            let fresh = adopt(ConnectionSession(profile: profile))
            let old = session
            sessions = sessions.filter { $0 !== old } + [fresh]
            activeID = fresh.id
            Task { await old.close() }
            showConnect = false
            fresh.connect()
            return nil
        } catch let problem as SetupError {
            return problem.message
        } catch {
            return "That input could not be used."
        }
    }

    /// Removes the shown connection and its Keychain items.
    func forget() {
        let old = session
        if let id = old.profile?.connection.id, old.profile?.fromEnvironment == false { ProfileStore.forget(id) }
        sessions = sessions.filter { $0 !== old }
        if sessions.isEmpty { sessions = [adopt(ConnectionSession(profile: nil))] }
        activeID = sessions.first?.id
        Task { await old.close() }
        refreshBadge()
        if session.profile == nil { showConnect = true }
    }

    /// Graceful quit: cancels this app's own runs within the shutdown budget.
    func shutdown() async {
        for session in sessions { await session.close() }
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
