import Foundation
import Observation

/// The roster of an h-mesh office and its live presence. A snapshot of `GET /agents`, then
/// `/events/stream` from that snapshot's `events_cursor`. Any gap (a dropped stream, a 410) is
/// handled the same way: read the snapshot again and reconnect. Presence frames only update state;
/// nothing here sends anything.
@MainActor
@Observable
final class OfficeFeed {
    private(set) var roster: [MeshAgent]
    private(set) var syncedAt: Date?
    private(set) var connected = false
    /// Every message read so far, oldest first, deduplicated by (stream id, destination), at most the
    /// newest `MeshFeedWindow.retained`.
    private(set) var loaded: [MeshMessage] = []
    /// How many of the newest loaded messages the Conversations view uses; "Load older" raises it.
    private(set) var shown = MeshFeedWindow.first
    var messages: [MeshMessage] { Array(loaded.suffix(shown)) }
    var hasOlder: Bool { loaded.count > shown }
    /// The conversation open in the Conversations view; kept here so it survives a section switch.
    var selectedThread: String?
    private(set) var deliveries: [String: String] = [:]
    /// Alerts newest first, deduplicated by `alert_id` (or by stream and cursor when an old one has none).
    private(set) var alerts: [MeshAlert] = []
    /// How many alerts had been seen when the Alerts view was last open; the badge counts the ones after.
    private(set) var alertsRead = 0
    var unreadAlerts: Int { max(0, alerts.count - alertsRead) }
    @ObservationIgnored private var alertIDs: Set<String> = []
    @ObservationIgnored private var alertsPrimed = false
    @ObservationIgnored private var lastCursor: String?
    @ObservationIgnored private let client: MeshClient
    @ObservationIgnored private let capabilities: MeshCapabilities?
    /// Called once when the office answers 401: the token is no longer valid (a paired device was revoked).
    @ObservationIgnored var onRevoked: (() -> Void)?
    @ObservationIgnored private var task: Task<Void, Never>?

    init(client: MeshClient, roster: [MeshAgent], capabilities: MeshCapabilities? = nil) {
        self.client = client
        self.capabilities = capabilities
        self.roster = roster
    }

    var colleagues: [MeshAgent] { roster.filter(\.isColleague) }

    func start() {
        stop()
        task = Task { await run() }
    }

    func stop() {
        task?.cancel()
        task = nil
        connected = false
    }

    /// Foreground again: take a fresh snapshot and reconnect.
    func resync() { start() }

    /// The Alerts view is on screen: everything so far counts as seen.
    func markAlertsRead() { alertsRead = alerts.count }

    private func add(alert: MeshAlert) {
        guard alertIDs.insert(alert.id).inserted else { return }
        alerts.insert(alert, at: alerts.firstIndex { ($0.ts ?? .distantPast) < (alert.ts ?? .distantPast) } ?? alerts.endIndex)
        if alerts.count > MeshFeedWindow.retained { alerts.removeLast() }
        // Insertion in the middle (an older alert arriving late) must not turn a read alert into an unread one.
        if !alertsPrimed { alertsRead = alerts.count }
    }

    /// Reads what the office holds. Alerts present when the app connects are not "new".
    private func loadAlerts() async throws {
        var cursor: String?
        for _ in 0..<3 {
            var query = [("limit", String(MeshFeedWindow.retained))]
            if let cursor { query.append(("after", cursor)) }
            let page = try await client.json("GET", "/alerts", query: query)
            let items = (page["alerts"]?.array ?? []).compactMap { MeshAlert($0, source: "alerts") }
            items.forEach { add(alert: $0) }
            guard !items.isEmpty, let next = page["next_cursor"]?.string else { break }
            cursor = next
        }
        alertsPrimed = true
    }

    func loadOlder() { shown += MeshFeedWindow.step }

    private func add(_ message: MeshMessage) {
        let before = loaded.count
        loaded = MeshFeedWindow.merge(loaded, [message])
        if loaded.count != before || loaded.last == message { lastCursor = loaded.last?.cursor }
    }

    /// Reads what the office holds, at most `retained` messages (`GET /messages` only pages forward, so
    /// a full read is one 1000-message page, plus a second only if the first was full). After a gap it
    /// continues from the last cursor instead of starting over.
    private func loadMessages() async throws {
        do {
            try await readPages(after: lastCursor)
        } catch where lastCursor != nil {
            loaded = []
            lastCursor = nil
            try await readPages(after: nil)
        }
    }

    private func readPages(after start: String?) async throws {
        var cursor = start
        var fresh: [MeshMessage] = []
        for _ in 0..<3 {
            var query = [("limit", String(MeshFeedWindow.retained))]
            if let cursor { query.append(("after", cursor)) }
            let page = try await client.json("GET", "/messages", query: query)
            let items = (page["messages"]?.array ?? []).compactMap(MeshMessage.init)
            fresh += items
            guard !items.isEmpty, let next = page["next_cursor"]?.string else { break }
            cursor = next
        }
        loaded = MeshFeedWindow.merge(loaded, fresh)
        if let last = fresh.last { lastCursor = last.cursor }
    }

    /// Where a message is according to the office's custody records. Asked on demand; a settled answer is kept, the others are asked again.
    nonisolated static let settled: Set<String> = ["delivered", "failed"]

    func delivery(of streamID: String) async {
        if let known = deliveries[streamID], Self.settled.contains(known) { return }
        if let state = try? await client.json("GET", "/deliveries/" + streamID)["state"]?.string { deliveries[streamID] = state }
    }

    func apply(presence frame: JSON) {
        guard let name = frame["agent"]?.string, let state = frame["state"]?.string,
              let index = roster.firstIndex(where: { $0.name == name }) else { return }
        roster[index].presence = state
    }

    private func run() async {
        var delay: UInt64 = 1
        while !Task.isCancelled {
            do {
                let snapshot = try await client.json("GET", "/agents")
                roster = MeshAgent.roster(snapshot)
                syncedAt = Date()
                let cursor = snapshot["events_cursor"]?.string
                if capabilities?.allows("messages_feed") ?? true { try await loadMessages() }
                if capabilities?.allows("alerts") ?? true { try await loadAlerts() }
                for try await frame in client.stream("/events/stream", query: cursor.map { [("after", $0)] } ?? []) {
                    connected = true
                    delay = 1
                    if frame.event == "presence" { apply(presence: frame.data) }
                    if frame.event == "alert", let alert = MeshAlert(frame.data, source: "events") { add(alert: alert) }
                    if frame.event == "message", let message = MeshMessage(frame.data) { add(message) }
                }
            } catch is CancellationError {
                return
            } catch let error as ControllerError where error.status == 401 {
                // The stream ended (a revoked device's streams are closed) and the office no longer knows the token.
                connected = false
                onRevoked?()
                return
            } catch {
                // 410 and every other failure: the next pass reads the snapshot again.
            }
            connected = false
            try? await Task.sleep(nanoseconds: delay * 1_000_000_000)
            delay = min(delay * 2, 30)
        }
    }
}
