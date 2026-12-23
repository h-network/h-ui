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

/// How much of the office feed the app keeps and shows. The server has no "newest N" query (only
/// `after`, oldest first) but retains about the newest 1000, so one read is bounded by that.
enum MeshFeedWindow {
    static let first = 200
    static let step = 200
    static let retained = 1000

    /// Appends `incoming` (oldest first) to `existing`, skipping what is already held by
    /// (stream id, destination), and keeps only the newest `retained`.
    static func merge(_ existing: [MeshMessage], _ incoming: [MeshMessage]) -> [MeshMessage] {
        var seen = Set(existing.map(\.id))
        var all = existing
        for message in incoming where seen.insert(message.id).inserted { all.append(message) }
        return all.count > retained ? Array(all.suffix(retained)) : all
    }
}

/// A watchdog alert (`GET /alerts`, `/alerts/stream`, an `/events/stream` `alert` frame). Common fields:
/// `v`, `ts`, `kind` (blocked, stalled, credential), `writer`, `alert_id`, `cursor`. There is no severity and
/// no text: the sentence is built here from the structured fields. blocked and stalled are never marked
/// cleared by the office, so the view shows their age and the agent's live state next to them.
struct MeshAlert: Identifiable, Equatable {
    let id: String
    let cursor: String?
    let ts: Date?
    let kind: String
    let agent: String?
    // blocked
    let unconsumedSeconds: Int?
    // stalled
    let ticket: String?
    let doingAgeSeconds: Int?
    let noActivitySeconds: Int?
    let noOutputSeconds: Int?
    let lastTool: String?
    let blockedSeconds: Int?
    // credential (account level, no agent)
    let account: String?
    let cli: String?
    let status: String?
    let expires: Date?

    /// `source` says which stream the record came from: an alert with no `alert_id` is only unique
    /// by (stream, cursor), and one may arrive twice across streams.
    init?(_ json: JSON, source: String) {
        guard json.pairs != nil else { return nil }
        let cursor = json["cursor"]?.string
        if let id = json["alert_id"]?.string, !id.isEmpty {
            self.id = id
        } else if let cursor {
            self.id = source + "|" + cursor
        } else {
            return nil
        }
        self.cursor = cursor
        ts = json["ts"]?.string.flatMap(Dates.parse)
        kind = json["kind"]?.string.flatMap { $0.isEmpty ? nil : $0 } ?? "alert"
        agent = json["agent"]?.string
        unconsumedSeconds = json["unconsumed_s"]?.int
        ticket = json["ticket"]?.string
        doingAgeSeconds = json["doing_age_s"]?.int
        noActivitySeconds = json["no_activity_s"]?.int
        noOutputSeconds = json["no_output_s"]?.int
        lastTool = json["last_activity_tool"]?.string
        blockedSeconds = json["blocked"]?["unconsumed_s"]?.int
        account = json["account"]?.string
        cli = json["cli"]?.string
        status = json["status"]?.string
        expires = json["expires_ts"]?.string.flatMap(Dates.parse)
    }

    /// Who it is about: the agent, or for a credential the account.
    var subject: String? {
        if let agent { return agent }
        guard kind == "credential" else { return nil }
        return [cli, account].compactMap { $0 }.joined(separator: "/")
    }

    static func duration(_ seconds: Int) -> String {
        if seconds < 90 { return "\(max(seconds, 1)) s" }
        let minutes = Int((Double(seconds) / 60).rounded())
        if minutes < 60 { return "\(minutes) min" }
        let rest = minutes % 60
        return rest == 0 ? "\(minutes / 60) h" : "\(minutes / 60) h \(rest) min"
    }

    /// The one-line description, built from the structured fields only.
    func sentence(timeZone: TimeZone = .current) -> String {
        switch kind {
        case "blocked":
            return unconsumedSeconds.map { "message waiting \(Self.duration($0))" } ?? "message waiting"
        case "stalled":
            var line = ticket.map { "ticket \($0) " } ?? "work "
            if let idle = noActivitySeconds {
                line += "has had no activity for \(Self.duration(idle))"
            } else if let age = doingAgeSeconds {
                line += "has been in progress for \(Self.duration(age))"
            } else {
                line += "has stalled"
            }
            if let tool = lastTool, !tool.isEmpty { line += " (last tool: \(tool))" }
            if let waiting = blockedSeconds { line += "; a message has waited \(Self.duration(waiting))" }
            return line
        case "credential":
            let name = "Credential " + ([cli, account].compactMap { $0 }.joined(separator: "/"))
            switch status ?? "" {
            case "expiring":
                guard let expires else { return name + " expiring" }
                let formatter = DateFormatter()
                formatter.locale = Locale(identifier: "en_US_POSIX")
                formatter.timeZone = timeZone
                formatter.dateFormat = "HH:mm"
                return name + " expiring at " + formatter.string(from: expires)
            case "expired": return name + " expired"
            case "absent": return name + " missing"
            case "present": return name + " present again"
            default: return name + " status unknown"
            }
        default:
            return "alert"
        }
    }
}
