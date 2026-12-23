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
                for try await frame in client.stream("/events/stream", query: cursor.map { [("after", $0)] } ?? []) {
                    connected = true
                    delay = 1
                    if frame.event == "presence" { apply(presence: frame.data) }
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
