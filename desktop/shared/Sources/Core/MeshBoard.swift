import Foundation

enum TicketLane: String, CaseIterable, Identifiable {
    case doing, todo, hold, done
    var id: String { rawValue }
    var title: String { rawValue.capitalized }
}

/// One ticket from an agent's own board. Read-only here: the app never creates, moves or deletes tickets.
struct MeshTicket: Identifiable, Equatable {
    let id: String
    let agent: String
    let lane: TicketLane
    let title: String
    let description: String
    let priority: String?
    let createdBy: String?
    let created: Date?
    let started: Date?
    let held: Date?
    let done: Date?
    let holdReason: String?
    let outcome: String?
    let authority: String?
    let related: [String]
    let notes: [String]

    /// The time that matters for this lane, for "2h" style ages.
    var laneDate: Date? {
        switch lane {
        case .todo: return created
        case .doing: return started ?? created
        case .hold: return held ?? created
        case .done: return done ?? created
        }
    }

    init?(_ json: JSON, agent: String, lane: TicketLane) {
        guard let id = json["id"]?.string, let title = json["title"]?.string else { return nil }
        self.id = id
        self.agent = agent
        self.lane = lane
        self.title = title
        description = json["description"]?.string ?? ""
        priority = json["priority"]?.string
        createdBy = json["created_by"]?.string
        created = json["created_ts"]?.string.flatMap(Dates.parse)
        started = json["started_ts"]?.string.flatMap(Dates.parse)
        held = json["held_ts"]?.string.flatMap(Dates.parse)
        done = json["done_ts"]?.string.flatMap(Dates.parse)
        holdReason = json["hold_reason"]?.string
        outcome = json["outcome"]?.string
        authority = json["authority"]?.string
        related = (json["related"]?.array ?? []).compactMap(\.string)
        // Notes are shown as text; an object form with a text field is accepted too.
        notes = (json["notes"]?.array ?? []).compactMap { $0.string ?? $0["text"]?.string }
    }
}

enum MeshBoard {
    /// Every ticket of every agent from `GET /board` (or one agent's `GET /agents/{agent}/board`).
    static func tickets(_ data: JSON) -> [MeshTicket] {
        let boards = data["agents"]?.array ?? [data]
        return boards.flatMap { board -> [MeshTicket] in
            guard let agent = board["agent"]?.string else { return [] }
            return TicketLane.allCases.flatMap { lane in
                (board[lane.rawValue]?.array ?? []).compactMap { MeshTicket($0, agent: agent, lane: lane) }
            }
        }
    }
}
