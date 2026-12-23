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
    /// The office feed as loaded: oldest first, deduplicated by (stream id, destination).
    private(set) var messages: [MeshMessage] = []
    /// The conversation open in the Conversations view; kept here so it survives a section switch.
    var selectedThread: String?
    private(set) var deliveries: [String: String] = [:]
    @ObservationIgnored private var known: Set<String> = []
    @ObservationIgnored private let client: MeshClient
    @ObservationIgnored private var task: Task<Void, Never>?

    init(client: MeshClient, roster: [MeshAgent]) {
        self.client = client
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

    private func add(_ message: MeshMessage) {
        guard known.insert(message.id).inserted else { return }
        messages.append(message)
        if messages.count > 3000 { messages.removeFirst(messages.count - 3000) }
    }

    /// Reads the whole retained feed (the server keeps about the newest 1000 records).
    private func loadMessages() async throws {
        var cursor: String?
        var fresh: [MeshMessage] = []
        while true {
            var query = [("limit", "1000")]
            if let cursor { query.append(("after", cursor)) }
            let page = try await client.json("GET", "/messages", query: query)
            let items = (page["messages"]?.array ?? []).compactMap(MeshMessage.init)
            fresh += items
            guard !items.isEmpty, let next = page["next_cursor"]?.string else { break }
            cursor = next
        }
        known = []
        messages = []
        fresh.forEach(add)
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
                try await loadMessages()
                for try await frame in client.stream("/events/stream", query: cursor.map { [("after", $0)] } ?? []) {
                    connected = true
                    delay = 1
                    if frame.event == "presence" { apply(presence: frame.data) }
                    if frame.event == "message", let message = MeshMessage(frame.data) { add(message) }
                }
            } catch is CancellationError {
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
