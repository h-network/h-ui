import Foundation

/// One record of the office feed (`GET /messages` or an `event: message` frame).
struct MeshMessage: Identifiable, Equatable {
    let cursor: String
    let ts: Date?
    let streamID: String
    let correlationID: String?
    let inReplyTo: String?
    let source: String
    let destination: String
    let context: String?
    let text: String

    /// A broadcast is one copy per recipient with one stream id, so both parts are the identity.
    var id: String { streamID + "|" + destination }

    init?(_ json: JSON) {
        guard let cursor = json["cursor"]?.string, let stream = json["stream_id"]?.string,
              let source = json["source"]?.string, let destination = json["destination"]?.string else { return nil }
        self.cursor = cursor
        ts = json["ts"]?.string.flatMap(Dates.parse)
        streamID = stream
        correlationID = json["correlation_id"]?.string
        inReplyTo = json["in_reply_to"]?.string
        self.source = source
        self.destination = destination
        context = json["context"]?.string
        text = json["text"]?.string ?? ""
    }
}

/// A conversation as the app derives it: the office has no thread list, so messages are grouped by the
/// pair of participants. It covers only the messages that were loaded.
struct MeshThread: Identifiable, Equatable {
    let id: String
    let participants: [String]
    let messages: [MeshMessage]

    var last: MeshMessage? { messages.last }

    /// "You" for the operator's own participant.
    static func label(_ name: String) -> String { name == "api" ? "You" : name }

    var title: String { participants.map(Self.label).joined(separator: " ↔ ") }
}

enum MeshThreads {
    /// Threads newest first, each with its messages oldest first. `filter` matches text and participants.
    static func group(_ messages: [MeshMessage], matching filter: String = "") -> [MeshThread] {
        var buckets: [String: [MeshMessage]] = [:]
        for message in messages {
            let pair = [message.source, message.destination].sorted()
            buckets[pair.joined(separator: "|"), default: []].append(message)
        }
        let query = filter.trimmingCharacters(in: .whitespaces)
        return buckets.compactMap { key, items -> MeshThread? in
            let sorted = items.sorted { ($0.ts ?? .distantPast, $0.cursor) < ($1.ts ?? .distantPast, $1.cursor) }
            let people = key.split(separator: "|").map(String.init)
            if !query.isEmpty, !sorted.contains(where: { $0.text.localizedCaseInsensitiveContains(query) }),
               !people.contains(where: { $0.localizedCaseInsensitiveContains(query) }) { return nil }
            return MeshThread(id: key, participants: people, messages: sorted)
        }
        .sorted { ($0.last?.ts ?? .distantPast) > ($1.last?.ts ?? .distantPast) }
    }
}
