import Foundation

/// What a run-finished notification says. Pure text, so it can be tested without a notification centre.
enum NotificationText {
    struct Content: Equatable {
        let title: String
        let body: String
    }

    /// Up to about two lines of the reply as plain words, cut at a word boundary.
    static func preview(_ reply: String, limit: Int = 140) -> String {
        let plain = Markdown.plain(reply).split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard plain.count > limit else { return plain }
        let cut = plain.prefix(limit)
        let words = cut.split(separator: " ", omittingEmptySubsequences: true).dropLast()
        return words.joined(separator: " ") + "…"
    }

    /// nil when no notification should be shown (a stop the operator asked for).
    static func make(agent: String, session: String, prompt: String?, outcome: String, pills: Int,
                     reply: String?, errorMessage: String?, showPreview: Bool) -> Content? {
        let quoted = prompt.map { "“" + String($0.prefix(60)).replacingOccurrences(of: "\n", with: " ") + ($0.count > 60 ? "…" : "") + "”" }
        let pillText = pills > 0 ? " · \(pills) pill\(pills == 1 ? "" : "s")" : ""
        switch outcome {
        case "completed":
            let snippet = showPreview ? reply.map { preview($0) } : nil
            if let snippet, !snippet.isEmpty {
                return Content(title: "\(agent) finished", body: "Done\(pillText) — \(snippet)")
            }
            return Content(title: "\(agent) finished", body: quoted.map { "\($0) completed in \(session)." } ?? "A run completed in \(session).")
        case "cancelled":
            return nil
        case "uncertain":
            return Content(title: "\(agent) needs you", body: "Run outcome uncertain — check status.")
        default:
            let reason = showPreview ? errorMessage : nil
            return Content(title: "\(agent) could not finish",
                           body: reason.map { "Failed\(pillText) — \($0)" } ?? (quoted.map { "\($0) failed in \(session)." } ?? "A run failed in \(session)."))
        }
    }
}
