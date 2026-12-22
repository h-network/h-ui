import Foundation
import Security

/// One ordered reducer and bounded replay window for the webview. Mirrors
/// `h_ui.surfaces.web.events.Feed`: the web app depends on its exact frames.
final class Feed {
    static let maxFrames = 512
    static let maxBytes = 4 * 1024 * 1024
    static let draftBytes = 64 * 1024

    enum Next {
        case frame(Data)
        case idle
        case reset
        case closed
    }

    private struct TurnView {
        var turnID: String
        var provider: String?
        var phase = "thinking"
        var accepted = false
        var segmentID: String?
        var draft = ""
        var draftTruncated = false
        var activity: [[(String, JSON)]] = []
        var terminal: [(String, JSON)]?

        var json: JSON {
            [
                "turn_id": .string(turnID), "provider": .optional(provider), "phase": .string(phase),
                "accepted": .bool(accepted), "segment_id": .optional(segmentID), "draft": .string(draft),
                "draft_truncated": .bool(draftTruncated), "activity": .array(activity.map { .object($0) }),
                "terminal": terminal.map { .object($0) } ?? .null,
            ]
        }
    }

    let epoch: String
    private let lock = NSLock()
    private var sequence = 0
    private var size = 0
    private var frames: [Data] = []
    private var checks: [String] = []
    private var turn: TurnView?
    private var snapshot: JSON = .null
    private var isClosed = false

    init() {
        var bytes = [UInt8](repeating: 0, count: 12)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        epoch = bytes.map { String(format: "%02x", $0) }.joined()
    }

    func start(snapshot first: ChatSnapshot, recovery: Pending?) {
        lock.lock()
        defer { lock.unlock() }
        snapshot = first.json
        guard let recovery else { return }
        let known = recovery.runID != nil
        var view = TurnView(turnID: recovery.turnID, provider: recovery.provider)
        view.phase = "uncertain"
        view.accepted = known
        let result = StatusCheckResult("uncertain", errorMessage: "Outcome unknown before restart. Check history or workspace.")
        view.terminal = UiEvent.turnTerminal(turn: recovery.turnID, result: result, canCheckStatus: known).pairs
        turn = view
        if known { checks.append(recovery.turnID) }
    }

    func close() {
        lock.lock()
        isClosed = true
        lock.unlock()
    }

    var cursor: String { "\(epoch):\(sequence)" }

    // MARK: Reducing

    func reduce(_ event: UiEvent) {
        lock.lock()
        defer { lock.unlock() }
        let id = event.turnID
        let current = turn != nil && id == turn!.turnID
        var data = event.pairs

        func set(_ key: String, _ value: JSON) {
            if let index = data.firstIndex(where: { $0.0 == key }) { data[index].1 = value } else { data.append((key, value)) }
        }

        switch event {
        case .stateChanged(let state):
            snapshot = state.json
            data = [("snapshot", snapshot)]
        case .turnStarted(let turnID, let provider, _):
            turn = TurnView(turnID: turnID, provider: provider)
        case .turnBusy:
            set("scope", .string(current ? "external" : "own"))
            if current { turn!.phase = "busy"; turn!.terminal = nil }
        case .turnRejected(let turnID, _, _):
            if !current { turn = TurnView(turnID: turnID, provider: snapshot["selected_provider"]?.string) }
            turn!.phase = "rejected"
            turn!.terminal = nil
        default:
            guard current, turn!.terminal == nil else { return }
            switch event {
            case .turnAccepted:
                if turn!.accepted { return }
                turn!.accepted = true
                if turn!.phase != "stopping" { turn!.phase = "accepted" }
            case .turnStopping:
                turn!.phase = "stopping"
            case .turnProgress:
                for name in ["call_id", "name", "state", "outcome"] {
                    if let value = data.first(where: { $0.0 == name })?.1.string,
                       fullMatch("[a-zA-Z0-9_.:/-]{1,160}", value) { continue }
                    set(name, .null)
                }
                var step = data.filter { $0.0 != "turn_id" }
                let callID = step.first(where: { $0.0 == "call_id" })?.1.string
                let match = callID.flatMap { call in
                    turn!.activity.firstIndex { $0.first(where: { $0.0 == "call_id" })?.1.string == call }
                }
                if let match {
                    if step.first(where: { $0.0 == "name" })?.1.string == nil,
                       let old = turn!.activity[match].first(where: { $0.0 == "name" })?.1,
                       let index = step.firstIndex(where: { $0.0 == "name" }) {
                        step[index].1 = old
                    }
                    turn!.activity[match] = step
                } else {
                    turn!.activity.append(step)
                    if turn!.activity.count > 12 { turn!.activity.removeFirst(turn!.activity.count - 12) }
                }
            case .turnTextDelta(_, let segment, let text), .turnTextReplace(_, let segment, let text):
                var append = false
                if case .turnTextDelta = event { append = segment == turn!.segmentID }
                let raw = Array(((append ? turn!.draft : "") + text).utf8)
                turn!.segmentID = segment
                turn!.draft = Feed.decodeTail(raw, limit: Feed.draftBytes)
                turn!.draftTruncated = raw.count > Feed.draftBytes || (append && turn!.draftTruncated)
            case .turnTerminal(let turnID, let result, let canCheck):
                turn!.phase = result.outcome
                turn!.terminal = data
                if result.outcome != "cancelled" { turn!.draft = ""; turn!.draftTruncated = false }
                if canCheck {
                    checks.append(turnID)
                    if checks.count > 16 { checks.removeFirst(checks.count - 16) }
                }
            default:
                return
            }
        }

        sequence += 1
        var frame = Data("id: \(cursor)\nevent: \(event.name)\ndata: ".utf8)
        frame.append(JSON.object(data).serialized())
        frame.append(Data("\n\n".utf8))
        frames.append(frame)
        size += frame.count
        while frames.count > Feed.maxFrames || size > Feed.maxBytes { size -= frames.removeFirst().count }
    }

    /// The last `limit` bytes as text, dropping a split character at the cut.
    static func decodeTail(_ raw: [UInt8], limit: Int) -> String {
        guard raw.count > limit else { return String(decoding: raw, as: UTF8.self) }
        var tail = Array(raw.suffix(limit))
        while let first = tail.first, first & 0xC0 == 0x80 { tail.removeFirst() }
        return String(decoding: tail, as: UTF8.self)
    }

    // MARK: Reading

    func view() -> JSON {
        lock.lock()
        defer { lock.unlock() }
        return ["snapshot": snapshot, "turn": turn?.json ?? .null, "checks": .strings(checks), "cursor": .string(cursor)]
    }

    func claimCheck(_ id: String) throws {
        lock.lock()
        defer { lock.unlock() }
        guard let index = checks.firstIndex(of: id) else {
            throw Problem(409, "stale", "This status check is unavailable.")
        }
        checks.remove(at: index)
        if turn?.turnID == id, let at = turn?.terminal?.firstIndex(where: { $0.0 == "can_check_status" }) {
            turn!.terminal![at].1 = .bool(false)
        }
    }

    func checked(_ id: String, _ result: StatusCheckResult) {
        lock.lock()
        defer { lock.unlock() }
        guard turn?.turnID == id, result.outcome != "running" else { return }
        turn!.phase = result.outcome
        turn!.terminal = result.pairs + [("turn_id", .string(id)), ("can_check_status", .bool(false))]
    }

    /// Cursor from `Last-Event-ID` or `?after=`. -1 means another epoch.
    func position(_ cursor: String) throws -> Int {
        guard fullMatch("[0-9a-f]{24}:(?:0|[1-9][0-9]{0,18})", cursor) else { throw Problem() }
        let parts = cursor.split(separator: ":")
        return parts[0] == epoch ? (Int(parts[1]) ?? -1) : -1
    }

    func next(position: Int) -> Next {
        lock.lock()
        defer { lock.unlock() }
        if isClosed { return .closed }
        let offset = position - (sequence - frames.count)
        if offset < 0 || position > sequence { return .reset }
        if position == sequence { return .idle }
        return .frame(frames[offset])
    }
}
