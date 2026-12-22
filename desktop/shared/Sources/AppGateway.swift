import Foundation
import Security

struct GatewayRequest {
    let method: String
    let path: String
    let query: String?
    /// Lower-case names.
    let headers: [String: String]
    let body: Data
}

struct GatewayResponse {
    let status: Int
    let contentType: String?
    let body: Data
    /// Server-sent events: frames after the head, until the stream ends.
    let stream: AsyncStream<Data>?

    static func json(_ status: Int, _ value: JSON) -> GatewayResponse {
        let body = status == 204 ? Data() : value.serialized()
        return GatewayResponse(status: status, contentType: status == 204 ? nil : "application/json", body: body, stream: nil)
    }
}

/// Packaged web front end: path to (bytes, content type).
struct AppAssets {
    let files: [String: (Data, String)]

    static let routes = [("/", "index.html", "text/html"), ("/app.js", "app.js", "text/javascript"),
                         ("/app.css", "app.css", "text/css")]

    static func load(from directory: URL) throws -> AppAssets {
        var files = [String: (Data, String)]()
        for (path, name, mime) in routes {
            files[path] = (try Data(contentsOf: directory.appendingPathComponent(name)), mime + "; charset=utf-8")
        }
        return AppAssets(files: files)
    }
}

/// Native replacement for `h_ui.surfaces.web`. The same fixed same-origin
/// actions, answered in process: no listener, no proxy of arbitrary URLs. The
/// backend bearer never reaches the webview.
final class AppGateway {
    static let security: [String: String] = [
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            + "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "Cross-Origin-Resource-Policy": "same-origin",
    ]
    private static let base = "/api/connections/agent/"
    private static let reads: Set<String> = ["snapshot", "usage", "history", "events"]
    private static let choices: Set<String> = ["cli", "model", "effort", "memory", "activity"]
    private static let writes: Set<String> = ["send", "stop", "check"].union(choices)
    private static let maxStreams = 4

    private let controller: Controller
    private let feed: Feed
    private let assets: AppAssets
    private let lock = NSLock()
    private var launchToken: String?
    private var csrf: String?
    private var streams = 0

    /// Called after the web app signs out; the shell reloads with `newLaunchToken()`.
    var onSignedOut: (() -> Void)?

    private init(controller: Controller, feed: Feed, assets: AppAssets) {
        self.controller = controller
        self.feed = feed
        self.assets = assets
    }

    /// Discovers the backend and builds the controller. Throws a `ControllerError`.
    static func start(backend: AgentBackend, stateDirectory: URL, scope: [String], assets: AppAssets) async throws -> AppGateway {
        let caps = try await backend.discover()
        let store = try StateStore(directory: stateDirectory, scope: scope + [caps.session])
        let feed = Feed()
        let controller = try Controller(api: backend, caps: caps, store: store, emit: { feed.reduce($0) })
        let initial = await controller.snapshot()
        guard !initial.providers.isEmpty, initial.providers.contains(where: { $0.name == initial.defaultProvider }) else {
            throw invalidResponse()
        }
        feed.start(snapshot: initial, recovery: controller.recovery)
        return AppGateway(controller: controller, feed: feed, assets: assets)
    }

    func close() async {
        lock.lock()
        csrf = nil
        launchToken = nil
        lock.unlock()
        await controller.shutdown(timeout: 3)
        feed.close()
    }

    /// A fresh one-time token for the next page load.
    func newLaunchToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        let token = Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
        lock.lock()
        launchToken = token
        csrf = nil
        lock.unlock()
        return token
    }

    // MARK: Routing

    func handle(_ request: GatewayRequest) async -> GatewayResponse {
        do {
            return try await route(request)
        } catch let problem as Problem {
            return .json(problem.status, problem.body)
        } catch let error as ControllerError {
            let problem = Problem.translate(error)
            return .json(problem.status, problem.body)
        } catch {
            return .json(500, Problem(500, "internal", "Gateway error.").body)
        }
    }

    private func object(_ body: Data, limit: Int) throws -> [(String, JSON)] {
        if body.count > limit { throw Problem(413, "too_large", "Request too large.") }
        guard let value = try? JSON.parse(body, allowFloats: false, rejectDuplicates: true), let pairs = value.pairs else {
            throw Problem()
        }
        return pairs
    }

    private func route(_ request: GatewayRequest) async throws -> GatewayResponse {
        let path = request.path
        try require(fullMatch("/[a-zA-Z0-9/._-]*", path) && !path.contains("//") && !path.contains(".."))
        if let origin = request.headers["origin"] { try denyUnless(origin == "hui://app" || origin == "null") }

        let action = path.hasPrefix(Self.base) ? String(path.dropFirst(Self.base.count)) : nil
        let methods: [String]
        if assets.files[path] != nil || path == "/api/connections" || (action.map(Self.reads.contains) ?? false) {
            methods = ["GET"]
        } else if path == "/api/session" {
            methods = ["POST", "GET", "DELETE"]
        } else if let action, Self.writes.contains(action) {
            methods = ["POST"]
        } else {
            throw Problem(404, "not_found", "Not found.")
        }
        guard methods.contains(request.method) else { throw Problem(405, "method", "Method unavailable.") }

        let query = try parseQuery(request.query, allowed: action == "events" ? ["after"] : action == "history" ? ["limit", "before"] : [])
        var data = [(String, JSON)]()
        if request.method == "POST" {
            try require(!request.body.isEmpty)
            if request.body.count > (action == "send" ? 160 * 1024 : 4096) {
                throw Problem(413, "too_large", "Request too large.")
            }
            let type = (request.headers["content-type"] ?? "").lowercased()
            guard fullMatch("application/json(?:\\s*;\\s*charset=utf-8)?", type) else {
                throw Problem(415, "media_type", "Send UTF-8 JSON.")
            }
            data = try object(request.body, limit: action == "send" ? 160 * 1024 : 4096)
        } else {
            try require(request.body.isEmpty)
        }

        if let asset = assets.files[path] {
            return GatewayResponse(status: 200, contentType: asset.1, body: asset.0, stream: nil)
        }
        if path == "/api/session" && request.method == "POST" { return try login(data) }

        let token = try authorize(request, write: request.method != "GET")
        if path == "/api/session" {
            if request.method == "DELETE" {
                revoke()
                DispatchQueue.main.async { self.onSignedOut?() }
                return .json(204, .null)
            }
            return .json(200, ["csrf": .string(token)])
        }
        if path == "/api/connections" {
            return .json(200, ["connections": [["id": "agent", "kind": "h-agent", "label": "h-agent"]]])
        }
        guard let action else { throw Problem(404, "not_found", "Not found.") }
        if action == "events" { return try events(request, query) }
        if request.method == "GET" { return .json(200, try await read(action, query)) }
        return try await write(action, data)
    }

    private func denyUnless(_ condition: Bool) throws {
        if !condition { throw Problem(403, "origin", "Request denied.") }
    }

    private func parseQuery(_ raw: String?, allowed: [String]) throws -> [String: String] {
        guard let raw else { return [:] }
        try require(!allowed.isEmpty && !raw.isEmpty && !raw.contains("#"))
        var result = [String: String]()
        for part in raw.split(separator: "&", omittingEmptySubsequences: false) {
            let pieces = part.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            try require(pieces.count == 2)
            guard let key = String(pieces[0]).replacingOccurrences(of: "+", with: " ").removingPercentEncoding,
                  let value = String(pieces[1]).replacingOccurrences(of: "+", with: " ").removingPercentEncoding else {
                throw Problem()
            }
            try require(allowed.contains(key) && result[key] == nil)
            result[key] = value
        }
        return result
    }

    // MARK: Session. The webview is the only client of an in-process scheme,
    // so the launch token only ties one page load to one session.

    private func login(_ data: [(String, JSON)]) throws -> GatewayResponse {
        try require(data.count == 1 && data[0].0 == "launch_token")
        lock.lock()
        defer { lock.unlock() }
        guard let expected = launchToken, data[0].1.string == expected else {
            throw Problem(401, "invalid_launch", "Launch link expired or invalid.")
        }
        launchToken = nil
        var bytes = [UInt8](repeating: 0, count: 32)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        let secret = bytes.map { String(format: "%02x", $0) }.joined()
        csrf = secret
        return .json(200, ["csrf": .string(secret)])
    }

    private func revoke() {
        lock.lock()
        csrf = nil
        launchToken = nil
        lock.unlock()
    }

    private func authorize(_ request: GatewayRequest, write: Bool) throws -> String {
        lock.lock()
        defer { lock.unlock() }
        guard let secret = csrf else { throw Problem(401, "session_expired", "Browser session expired.") }
        if write && request.headers["x-h-ui-csrf"] != secret { throw Problem(403, "csrf", "Request denied.") }
        return secret
    }

    private var signedIn: Bool {
        lock.lock()
        defer { lock.unlock() }
        return csrf != nil
    }

    // MARK: Reads

    private func read(_ action: String, _ query: [String: String]) async throws -> JSON {
        switch action {
        case "snapshot":
            return feed.view()
        case "usage":
            return try await controller.usageSnapshot().json
        default:
            let limit = query["limit"] ?? "5"
            try require(fullMatch("[1-9][0-9]?|100", limit))
            let before = query["before"]
            try require(before == nil || (!before!.isEmpty && before!.count <= 1024
                                            && before!.unicodeScalars.allSatisfy { $0.value >= 0x20 && $0.value != 0x7f }))
            return try await controller.history(limit: Int(limit)!, before: before).json
        }
    }

    // MARK: Writes

    private func identifier(_ value: JSON?) throws -> String {
        guard let text = value?.string, fullMatch("[0-9a-f]{32}", text) else { throw Problem() }
        return text
    }

    private func write(_ action: String, _ data: [(String, JSON)]) async throws -> GatewayResponse {
        let fields = Dictionary(uniqueKeysWithValues: data)
        if action == "stop" || action == "check" {
            try require(data.count == 1 && fields["turn_id"] != nil)
            let id = try identifier(fields["turn_id"])
            if action == "stop" {
                if !(try await controller.cancel(turnID: id)) { throw Problem(409, "stale", "This turn is no longer active.") }
                return .json(202, ["stopping": true])
            }
            try feed.claimCheck(id)
            let result = try await controller.check(turnID: id)
            feed.checked(id, result)
            return .json(200, .object(result.pairs))
        }
        let send = action == "send"
        try require(Set(fields.keys) == ["dedup_key", "revision", send ? "text" : "value"] && data.count == 3)
        let key = try identifier(fields["dedup_key"])
        guard let revision = fields["revision"]?.int, revision >= 0 else { throw Problem() }
        if send {
            guard let text = fields["text"]?.string else { throw Problem() }
            let id = try await controller.send(text: text, key: key, revision: revision)
            return .json(202, ["turn_id": .string(id)])
        }
        let snapshot = try await controller.change(action: action, value: fields["value"] ?? .null, key: key, revision: revision)
        return .json(200, ["snapshot": snapshot.json])
    }

    // MARK: Events

    private func events(_ request: GatewayRequest, _ query: [String: String]) throws -> GatewayResponse {
        var position = try feed.position(request.headers["last-event-id"] ?? query["after"] ?? "")
        lock.lock()
        guard streams < Self.maxStreams else { lock.unlock(); throw Problem(503, "stream_limit", "Too many streams.") }
        streams += 1
        lock.unlock()
        let stream = AsyncStream<Data> { continuation in
            let task = Task {
                var heartbeat = Date().addingTimeInterval(15)
                loop: while !Task.isCancelled && self.signedIn {
                    switch self.feed.next(position: position) {
                    case .closed:
                        break loop
                    case .reset:
                        continuation.yield(Data("event: reset\ndata: {}\n\n".utf8))
                        break loop
                    case .idle:
                        if Date() >= heartbeat {
                            continuation.yield(Data(": keepalive\n\n".utf8))
                            heartbeat = Date().addingTimeInterval(15)
                        }
                        try? await Task.sleep(nanoseconds: 40_000_000)
                    case .frame(let frame):
                        continuation.yield(frame)
                        position += 1
                        heartbeat = Date().addingTimeInterval(15)
                    }
                }
                continuation.finish()
            }
            continuation.onTermination = { [weak self] _ in
                task.cancel()
                self?.lock.lock()
                self?.streams -= 1
                self?.lock.unlock()
            }
        }
        return GatewayResponse(status: 200, contentType: "text/event-stream; charset=utf-8", body: Data(), stream: stream)
    }
}
