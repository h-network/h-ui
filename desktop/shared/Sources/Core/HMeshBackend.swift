import Foundation

/// Replies and prompts of one office, read incrementally. The api participant's mailbox holds the
/// authoritative reply text; the office feed holds what the operator sent.
private actor MeshReplies {
    struct Reply { let text: String; let ts: String; let source: String }
    struct Prompt { let text: String; let ts: String; let agent: String }

    private let client: MeshClient
    private var replies: [String: Reply] = [:]
    private var prompts: [String: Prompt] = [:]
    private var mailboxCursor: String?
    private var feedCursor: String?

    init(client: MeshClient) { self.client = client }

    private func page(_ path: String, key: String, after: String?, _ consume: (JSON) -> Void) async throws -> String? {
        var cursor = after
        while true {
            var query = [("limit", "1000")]
            if let cursor { query.append(("after", cursor)) }
            let data = try await client.json("GET", path, query: query)
            let items = data[key]?.array ?? []
            items.forEach(consume)
            if let next = data["next_cursor"]?.string { cursor = next }
            if items.count < 1000 { return cursor }
        }
    }

    func refreshMailbox() async throws {
        mailboxCursor = try await page("/agents/api/messages", key: "messages", after: mailboxCursor) { record in
            guard let source = record["l2"]?["source"]?.string, let to = record["in_reply_to"]?.string,
                  let text = record["payload"]?["text"]?.string else { return }
            replies[to] = Reply(text: text, ts: record["ts"]?.string ?? "", source: source)
        }
    }

    func refreshFeed() async throws {
        feedCursor = try await page("/messages", key: "messages", after: feedCursor) { record in
            guard record["source"]?.string == "api", let id = record["stream_id"]?.string, let agent = record["destination"]?.string,
                  let text = record["text"]?.string else { return }
            prompts[id] = Prompt(text: text, ts: record["ts"]?.string ?? "", agent: agent)
        }
    }

    func reply(to streamID: String, from agent: String) async throws -> Reply? {
        if let known = replies[streamID], known.source == agent { return known }
        try await refreshMailbox()
        return replies[streamID].flatMap { $0.source == agent ? $0 : nil }
    }

    /// Finished exchanges with one agent, oldest first.
    func exchanges(with agent: String) async throws -> [Exchange] {
        try await refreshFeed()
        try await refreshMailbox()
        return prompts.compactMap { id, prompt -> Exchange? in
            guard prompt.agent == agent, let reply = replies[id], reply.source == agent else { return nil }
            return Exchange(runID: id, prompt: prompt.text, response: reply.text, completedAt: reply.ts.isEmpty ? prompt.ts : reply.ts)
        }.sorted { $0.completedAt < $1.completedAt }
    }
}

/// One office colleague seen as an `AgentBackend`, so today's conversation view, controller and
/// state machine work unchanged on an h-mesh office. A prompt is an envelope; the run is followed on
/// the agent's run stream; the final text is read from the mailbox, since terminal run events never
/// carry it.
final class HMeshBackend: AgentBackend {
    let client: MeshClient
    let agent: MeshAgent
    private let capabilities: MeshCapabilities
    private let replies: MeshReplies
    /// How long a finished run's reply may take to show up in the mailbox.
    var replyWait: TimeInterval = 12

    init(client: MeshClient, agent: MeshAgent, capabilities: MeshCapabilities) {
        self.client = client
        self.agent = agent
        self.capabilities = capabilities
        replies = MeshReplies(client: client)
    }

    private var providerName: String { agent.cli ?? "claude" }
    private var live: Bool { agent.portType == "headless" || agent.portType == "openshell" }

    func discover() async throws -> Discovery {
        let detail = try await client.json("GET", "/agents/" + agent.name)
        guard detail["agent"]?.string == agent.name else { throw invalidResponse() }
        let provider = ProviderInfo(name: providerName, installed: true, available: true, reason: nil, streaming: "deltas", efforts: [],
                                    modelFixed: agent.model, modelAllowed: [], modelPreferences: [], accounts: [], profiles: [])
        // Model, effort and memory are the office's settings for this colleague: shown, not changed, from here.
        let limits = HistoryLimits(turnsDefault: 0, turnsMax: 0, budgetBytesDefault: 0, budgetBytesMax: 0, ageSecondsDefault: nil, ageSecondsMax: 0)
        return Discovery(session: agent.name, provider: providerName, providers: [provider], settings: HostSettings(),
                         history: limits, promptBytes: min(capabilities.promptBytes, 512 * 1024), bodyBytes: capabilities.envelopeBytes)
    }

    func history(session: String, limit: Int, before: String?) async throws -> HistoryPage {
        guard (1...100).contains(limit) else { throw ControllerError("invalid_limit", "Invalid history page size.") }
        let saved = try await replies.exchanges(with: agent.name)
        let upper = min(before.flatMap(Int.init) ?? saved.count, saved.count)
        let lower = max(0, upper - limit)
        return HistoryPage(exchanges: Array(saved[lower..<upper]), hasMore: lower > 0, nextCursor: lower > 0 ? String(lower) : nil)
    }

    func submit(body: Data) async throws -> String {
        guard let prompt = (try? JSON.parse(body))?["prompt"]?.string else { throw invalidResponse() }
        let envelope: JSON = live
            ? ["kind": "Message", "payload": ["text": .string(prompt), "context": "h-ui"]]
            : ["text": .string(prompt)]
        // One key per user action. Controller never retries a submit, so a lost reply stays uncertain.
        let key = randomHex(bytes: 16)
        let answer = try await client.json("POST", "/agents/\(agent.name)/envelopes", body: envelope,
                                           headers: ["Idempotency-Key": key], expect: [202])
        guard let id = answer["stream_id"]?.string, fullMatch("[0-9a-f]{32}", id) else { throw invalidResponse() }
        return id
    }

    func cancel(runID: String) async throws {
        _ = try await client.json("POST", "/agents/\(agent.name)/runs/\(runID)/cancel", expect: [202])
    }

    /// A terminal event shaped like h-agent's, with the reply text in `response`.
    private func terminal(runID: String, sequence: Int, status: String, response: String?, code: String? = nil, extra: [(String, JSON)] = []) -> JSON {
        var pairs: [(String, JSON)] = [("run_id", .string(runID)), ("provider", .string(providerName)), ("sequence", .int(sequence)),
                                       ("type", .string("run." + status)), ("status", .string(status))]
        if let response { pairs.append(("response", .string(response))) }
        if let code { pairs.append(("error", ["code": .string(code)])) }
        return .object(pairs + extra)
    }

    func lookup(runID: String, provider: String) async throws -> JSON? {
        if let reply = try await replies.reply(to: runID, from: agent.name) {
            return terminal(runID: runID, sequence: 1_000_000, status: "completed", response: reply.text)
        }
        let delivery = try await client.json("GET", "/deliveries/" + runID)
        switch delivery["state"]?.string {
        case "failed":
            return terminal(runID: runID, sequence: 1_000_000, status: "failed", response: nil, code: "delivery_failed")
        case "delivered":
            // Delivered, not running, and no reply: the run ended without one.
            let detail = try await client.json("GET", "/agents/" + agent.name)
            if detail["presence"]?["state"]?.string == "idle" {
                return terminal(runID: runID, sequence: 1_000_000, status: "failed", response: nil, code: "reply_unavailable")
            }
            return nil
        default:
            return nil
        }
    }

    func events(runID: String, provider: String, after: Int) -> AsyncThrowingStream<JSON, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let frames = client.stream("/agents/\(agent.name)/runs/stream", query: [("stream_id", runID)])
                    for try await frame in frames where frame.event == "run" {
                        guard var pairs = frame.data.pairs, let sequence = frame.data["sequence"]?.int, sequence >= 1,
                              let type = frame.data["type"]?.string, frame.data["stream_id"]?.string == runID else { continue }
                        pairs.removeAll { $0.0 == "run_id" || $0.0 == "provider" }
                        pairs += [("run_id", .string(runID)), ("provider", .string(provider))]
                        if type == "run.completed" {
                            let deadline = Date().addingTimeInterval(replyWait)
                            var reply: MeshReplies.Reply?
                            repeat {
                                reply = try await replies.reply(to: runID, from: agent.name)
                                if reply == nil { try await Task.sleep(nanoseconds: 400_000_000) }
                            } while reply == nil && Date() < deadline
                            guard let reply else {
                                continuation.yield(terminal(runID: runID, sequence: sequence, status: "failed", response: nil, code: "reply_unavailable"))
                                break
                            }
                            pairs.append(("response", .string(reply.text)))
                            pairs.removeAll { $0.0 == "status" }
                            pairs.append(("status", "completed"))
                        } else if type == "run.failed" || type == "run.cancelled" {
                            pairs.removeAll { $0.0 == "status" }
                            pairs.append(("status", .string(String(type.dropFirst(4)))))
                        }
                        continuation.yield(.object(pairs))
                        if terminalEvents.contains(type) { break }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// What the app learns about a server before it builds a session.
struct OfficeInfo: Equatable {
    let name: String
    let roster: [MeshAgent]
    let lead: MeshAgent
}

enum BackendProbe {
    struct Result {
        let backend: AgentBackend
        /// Set for an h-mesh office; nil for a single h-agent.
        let office: OfficeInfo?
        /// The office connection, for roster and live presence.
        let client: MeshClient?
        /// The colleague this session talks to.
        let agent: MeshAgent?
        let capabilities: MeshCapabilities?
        /// Who the token is (a paired device's name), when the office said.
        var identity: MeshIdentity?
    }

    /// Asks the server what it is: `GET /capabilities` answers `backend: "mesh"` for an office. Anything
    /// else is treated as a single h-agent.
    static func make(server: URL, token: String, pin: String?, agent preferred: String? = nil) async throws -> Result {
        let client = try MeshClient(server: server, token: token, pin: pin)
        if let capabilities = try await MeshCapabilities.read(client) {
            let roster = MeshAgent.roster(try await client.json("GET", "/agents"))
            guard let lead = MeshAgent.lead(roster) else {
                throw ControllerError("invalid_response", "The office has no colleague to talk to.")
            }
            let chosen = roster.first { $0.name == preferred && $0.isColleague } ?? lead
            return Result(backend: HMeshBackend(client: client, agent: chosen, capabilities: capabilities),
                          office: OfficeInfo(name: capabilities.office, roster: roster, lead: lead), client: client, agent: chosen,
                          capabilities: capabilities, identity: capabilities.isDevice ? await MeshIdentity.read(client) : nil)
        }
        return Result(backend: try HAgentBackend(server: server, token: token, pin: pin), office: nil, client: nil, agent: nil, capabilities: nil)
    }
}
