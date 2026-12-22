import Foundation

/// Everything the gateway needs from an agent backend. `HAgentBackend` speaks
/// the h-agent single-serve `/api/v1`; `HMeshBackend` is the slot for the
/// h-mesh office API (REST v2), not designed into the app yet.
protocol AgentBackend {
    func discover() async throws -> Discovery
    func history(session: String, limit: Int, before: String?) async throws -> HistoryPage
    func submit(body: Data) async throws -> String
    /// Treats "already finished" (409 finished) as success.
    func cancel(runID: String) async throws
    /// The terminal event, or nil while the run is still going.
    func lookup(runID: String, provider: String) async throws -> JSON?
    /// Validated, ordered run events starting after `after`.
    func events(runID: String, provider: String, after: Int) -> AsyncThrowingStream<JSON, Error>
}

let terminalEvents = ["run.completed", "run.cancelled", "run.failed"]

func fullMatch(_ pattern: String, _ text: String) -> Bool {
    text.range(of: "\\A(?:\(pattern))\\z", options: .regularExpression) != nil
}

private let messages: [String: String] = [
    "busy": "Still working. Use Stop or /cancel before starting another run.",
    "provider_unavailable": "Provider is unavailable. Select another CLI.",
    "model_fixed": "Model is fixed by the backend.",
    "account_missing": "Account is unavailable.",
    "account_conflict": "Account conflicts with the selected provider.",
    "invalid_cursor": "History cursor expired. Run /history again.",
    "not_found": "The agent no longer has this run, possibly after a restart. Check history or the workspace.",
    "history_unavailable": "History is currently unavailable.",
    "exchange_too_large": "Saved exchange is too large to display.",
    "prompt_too_large": "Message exceeds the backend prompt limit.",
    "body_too_large": "Encoded request exceeds the backend body limit.",
    "invalid_prompt": "Send a nonblank text prompt without NUL characters.",
    "invalid_effort": "Choose an advertised effort level.",
    "invalid_model": "Choose a model allowed by the selected CLI.",
    "invalid_history": "Memory setting is outside the advertised limits.",
    "storage_failed": "Could not save this exchange.",
    "runner_failed": "The runner stopped unexpectedly.",
    "auth_required": "The provider requires authentication on the host.",
    "rate_limited": "The provider rate-limited the request.",
    "provider_error": "The provider reported a server error.",
    "missing_vendor": "The CLI executable is unavailable.",
    "invalid_vendor_output": "The CLI returned an invalid result.",
    "launch_failed": "The CLI could not start.",
    "vendor_failed": "The CLI exited unsuccessfully.",
    "vendor_error": "The CLI could not finish this turn.",
    "execution_error": "The run failed during execution.",
    "max_turns": "The run reached its turn limit.",
    "budget_exceeded": "The run reached its budget limit.",
    "refused": "The provider declined to answer.",
    "limit_reached": "The provider reached a usage or turn limit.",
]

private let knownCodes: Set<String> = Set(messages.keys).union([
    "finished", "invalid_request", "invalid_profile", "invalid_account", "not_found",
    "replay_expired", "invalid_provider", "invalid_session", "run_failed", "cancelled",
    "invalid_response", "invalid_output", "runner_unavailable", "stopping", "startup_timeout",
])

func safeMessage(_ code: String) -> String? { messages[code] }

/// Maps a backend error body to a fixed local message. Nothing from the body
/// except a known error code is kept.
func safeError(status: Int?, data: JSON) -> ControllerError {
    let code = data["error"]?["code"]?.string
    if status == 401 { return ControllerError("unauthorized", "Backend authentication failed.", status: status) }
    if status == 403 { return ControllerError("forbidden", "Capability disabled by the backend service.", status: status) }
    var resolved = code ?? ""
    if code == nil || !knownCodes.contains(resolved) {
        resolved = status.map { "http_\($0)" } ?? "run_failed"
    }
    var fallback = status != nil ? "Request rejected by the backend." : "The run failed."
    if status == 413 { fallback = "Message is too large for the backend limit." }
    return ControllerError(resolved, messages[resolved] ?? fallback, status: status)
}

func invalidResponse() -> ControllerError {
    ControllerError("invalid_response", "Invalid backend response.")
}

func validateEvent(_ event: JSON, runID: String, provider: String) throws {
    guard event.pairs != nil, event["run_id"]?.string == runID, event["provider"]?.string == provider,
          let sequence = event["sequence"]?.int, sequence >= 1, let kind = event["type"]?.string else {
        throw invalidResponse()
    }
    if terminalEvents.contains(kind), event["status"]?.string != String(kind.dropFirst(4)) { throw invalidResponse() }
    if kind == "run.completed", event["response"]?.string == nil { throw invalidResponse() }
}

// MARK: Discovery

struct Discovery {
    let session: String
    let provider: String
    let providers: [ProviderInfo]
    let settings: HostSettings
    let history: HistoryLimits
    let promptBytes: Int
    let bodyBytes: Int

    func usable(_ name: String?) -> ProviderInfo? {
        guard let name else { return nil }
        return providers.first { $0.name == name && $0.installed && $0.available }
    }

    func validate(provider: String?, tuning: Tuning) throws {
        guard let cli = usable(provider) else {
            throw ControllerError("provider_unavailable", messages["provider_unavailable"]!, status: 409)
        }
        if let model = tuning.model {
            if cli.modelFixed != nil, !(cli.modelFixed ?? "").isEmpty {
                throw ControllerError("model_fixed", messages["model_fixed"]!)
            }
            let bad = !fullMatch("[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}", model) || model.contains("..")
                || (cli.modelAllowed != nil && !cli.modelAllowed!.contains(model))
            if bad { throw ControllerError("invalid_model", messages["invalid_model"]!) }
        }
        if let effort = tuning.effort, !cli.efforts.contains(effort) {
            throw ControllerError("invalid_effort", messages["invalid_effort"]!)
        }
        for (value, maximum) in [(tuning.historyTurns, history.turnsMax), (tuning.historyBudgetBytes, history.budgetBytesMax)] {
            if let value, !(0...maximum).contains(value) {
                throw ControllerError("invalid_history", messages["invalid_history"]!)
            }
        }
        if let age = tuning.historyAge, age != "0" {
            let units = ["s": 1, "m": 60, "h": 3600, "d": 86400]
            guard fullMatch("[1-9][0-9]{0,8}[smhd]", age), let count = Int(age.dropLast()),
                  count * units[String(age.last!)]! <= history.ageSecondsMax else {
                throw ControllerError("invalid_history", messages["invalid_history"]!)
            }
        }
    }

    /// The `POST /runs` body, after every local check.
    func encode(provider: String?, tuning: Tuning, prompt: String) throws -> Data {
        try validate(provider: provider, tuning: tuning)
        if prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || prompt.contains("\u{0}") {
            throw ControllerError("invalid_prompt", messages["invalid_prompt"]!)
        }
        var pairs = tuning.requestPairs
        pairs.append(("prompt", .string(prompt)))
        if provider != self.provider, let provider { pairs.append(("provider", .string(provider))) }
        if prompt.utf8.count > promptBytes {
            throw ControllerError("prompt_too_large", messages["prompt_too_large"]!, status: 413)
        }
        let raw = JSON.object(pairs).serialized()
        if raw.count > bodyBytes { throw ControllerError("body_too_large", messages["body_too_large"]!, status: 413) }
        return raw
    }

    // MARK: Parsing /capabilities

    static func parse(_ data: JSON, fetch: (String) async throws -> JSON) async throws -> Discovery {
        guard let session = data["session"]?.string, data["mode"]?.string == "standalone",
              fullMatch("[A-Za-z0-9_-][A-Za-z0-9_.-]{0,199}", session), !session.contains(".."),
              let provider = data["provider"]?.string, !provider.isEmpty else { throw invalidResponse() }
        let management = data["management"] ?? .object([])

        func read(_ name: String) async throws -> [JSON] {
            let enabled = (management["operations"]?.array ?? []).contains {
                $0["id"]?.string == name + ".list" && $0["state"]?.string == "enabled"
                    && $0["method"]?.string == "GET" && $0["path"]?.string == "/api/v1/" + name
            }
            guard enabled else { return [] }
            guard let items = try await fetch("/" + name)[name]?.array else { throw invalidResponse() }
            return items
        }

        let accounts = try await read("accounts")
        let profiles = try await read("profiles")
        guard let entries = data["providers"]?.pairs else { throw invalidResponse() }
        let providers = try entries.map { try Self.provider($0.0, $0.1, accounts, profiles) }

        guard let rawSettings = data["settings"], rawSettings.pairs != nil else { throw invalidResponse() }
        func flag(_ key: String) -> Bool { rawSettings[key]?.bool == true }
        let tools = Self.strings(rawSettings["claude_tools"])
        let host = HostSettings(
            skipPermissions: flag("skip_permissions"), mcpInjection: flag("mcp_injection"),
            capture: flag("capture"), idleCompaction: flag("idle_compaction"),
            claudeTools: tools.isEmpty ? nil : tools, localEndpoint: flag("local_endpoint"),
            startupProfile: rawSettings["startup_profile"]?.string ?? "",
            managementGroups: Self.strings(management["enabled"]))

        guard let limits = data["limits"], let history = limits["history"] else { throw invalidResponse() }
        func limit(_ kind: String, _ key: String) -> JSON? { history[kind]?[key] }
        var maxima = [String: Int]()
        for kind in ["turns", "budget_bytes", "age_seconds"] {
            guard let maximum = limit(kind, "max")?.int, maximum >= 0, let value = limit(kind, "default") else {
                throw invalidResponse()
            }
            maxima[kind] = maximum
            if kind == "age_seconds", value.isNull { continue }
            guard let number = value.int, (0...maximum).contains(number) else { throw invalidResponse() }
        }
        guard let promptBytes = limits["prompt_bytes"]?.int, promptBytes > 0,
              let bodyBytes = limits["body_bytes"]?.int, bodyBytes > 0 else { throw invalidResponse() }
        let hist = HistoryLimits(
            turnsDefault: limit("turns", "default")?.int ?? 0, turnsMax: maxima["turns"]!,
            budgetBytesDefault: limit("budget_bytes", "default")?.int ?? 0, budgetBytesMax: maxima["budget_bytes"]!,
            ageSecondsDefault: limit("age_seconds", "default")?.int, ageSecondsMax: maxima["age_seconds"]!)
        return Discovery(session: session, provider: provider, providers: providers, settings: host,
                         history: hist, promptBytes: promptBytes, bodyBytes: bodyBytes)
    }

    private static func strings(_ value: JSON?) -> [String] {
        guard let items = value?.array else { return [] }
        let strings = items.compactMap(\.string)
        return strings.count == items.count ? strings : []
    }

    private static func provider(_ name: String, _ item: JSON, _ accounts: [JSON], _ profiles: [JSON]) throws -> ProviderInfo {
        guard item.pairs != nil else { throw invalidResponse() }
        let model = item["model"] ?? .object([])
        let efforts = strings(item["efforts"])
        let accountNames = Set((item["accounts"]?.array ?? []).compactMap { $0["name"]?.string })
        let profileNames = Set((item["profiles"]?.array ?? []).compactMap { $0["name"]?.string })
        let allowed: [String]? = model["allowed"].map { $0.isNull ? nil : strings($0) } ?? []
        var reason: String?
        if let raw = item["reason"], !raw.isNull { reason = raw.string ?? "unavailable" }
        return ProviderInfo(
            name: name, installed: item["installed"]?.bool == true, available: item["available"]?.bool == true,
            reason: reason, streaming: item["streaming"]?.string ?? "",
            efforts: efforts.first == "" ? efforts : [],
            modelFixed: model["fixed"]?.string, modelAllowed: allowed,
            modelPreferences: (model["preferences"]?.array ?? []).compactMap { $0["model"]?.string },
            accounts: try accounts.compactMap { entry in
                guard entry["provider"]?.string == name, let accountName = entry["name"]?.string,
                      accountNames.contains(accountName) else { return nil }
                guard let state = entry["state"]?.string else { throw invalidResponse() }
                return AccountInfo(name: accountName, state: state)
            },
            profiles: try profiles.compactMap { entry in
                guard let profileName = entry["name"]?.string, profileNames.contains(profileName) else { return nil }
                guard let local = entry["local"]?.bool else { throw invalidResponse() }
                return ProfileInfo(name: profileName, local: local, historyTurns: entry["history"]?["turns"]?.int)
            })
    }
}

// MARK: h-agent single-serve

/// Refuses redirects so the bearer can never follow one to another host, and
/// enforces the certificate pin when there is one.
private final class SessionGuard: NSObject, URLSessionTaskDelegate {
    let pin: String?
    private let lock = NSLock()
    private var refused = false

    init(pin: String?) { self.pin = pin }

    var pinMismatch: Bool {
        lock.lock()
        defer { lock.unlock() }
        return refused
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust, let pin else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first
        guard let leaf, CertificatePin.matches(der: SecCertificateCopyData(leaf) as Data, pin: pin) else {
            lock.lock(); refused = true; lock.unlock()
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        // The pinned leaf is the trust decision; the system's chain and host checks do not apply to it.
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

final class HAgentBackend: AgentBackend {
    private static let maxBytes = 5 * 1024 * 1024
    private let base: URL
    private let token: String
    private let session: URLSession
    private let guardian: SessionGuard

    /// `server` is a validated origin from `ServerURL.parse`. `pin` is the
    /// SHA-256 of the leaf certificate for a self-signed agent.
    init(server: URL, token: String, pin: String? = nil) throws {
        guard fullMatch("[!-~]+", token) else {
            throw ControllerError("configuration", "The token must be visible ASCII without spaces.")
        }
        if let pin, CertificatePin.normalize(pin) == nil {
            throw ControllerError("configuration", "The certificate pin must be 64 hex characters.")
        }
        base = server
        self.token = token
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        guardian = SessionGuard(pin: pin.flatMap(CertificatePin.normalize))
        session = URLSession(configuration: configuration, delegate: guardian, delegateQueue: nil)
    }

    private func request(_ method: String, _ path: String, body: Data?, stream: Bool) throws -> URLRequest {
        guard let url = URL(string: base.absoluteString + "/api/v1" + path) else {
            throw ControllerError("invalid_request", "Invalid request.")
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = (stream || !(body ?? Data()).isEmpty) ? 15 : 5
        request.setValue(stream ? "text/event-stream" : "application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        if let body, !body.isEmpty {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        } else if method == "POST" {
            request.httpBody = Data()
        }
        return request
    }

    /// Any transport failure becomes one fixed error. Certificate failures are
    /// told apart so the app can say so; they are never bypassed.
    private func transport(_ error: Error) -> Error {
        if error is ControllerError { return error }
        if guardian.pinMismatch {
            return ControllerError("tls_pin", "The server's certificate does not match the pinned certificate.")
        }
        if error is CancellationError { return error }
        if let url = error as? URLError {
            switch url.code {
            case .secureConnectionFailed, .serverCertificateHasBadDate, .serverCertificateUntrusted,
                 .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .clientCertificateRejected,
                 .clientCertificateRequired:
                return ControllerError("tls", "The server's certificate was refused.")
            case .cancelled:
                return CancellationError()
            default: break
            }
        }
        return ControllerError("transport", "Backend connection interrupted.")
    }

    private func failure(status: Int, body: Data) -> ControllerError {
        let data = (try? JSON.parse(body.prefix(65536))) ?? .object([])
        return safeError(status: status, data: data.pairs != nil ? data : .object([]))
    }

    private func json(_ path: String, body: Data? = nil, status expected: Int = 200) async throws -> JSON {
        do {
            let (data, response) = try await session.data(for: try request(body == nil ? "GET" : "POST", path, body: body, stream: false))
            guard let http = response as? HTTPURLResponse else { throw invalidResponse() }
            guard http.statusCode == expected else { throw failure(status: http.statusCode, body: data) }
            guard data.count <= Self.maxBytes, let value = try? JSON.parse(data), value.pairs != nil else {
                throw invalidResponse()
            }
            return value
        } catch {
            throw transport(error)
        }
    }

    func discover() async throws -> Discovery {
        let data = try await json("/capabilities")
        return try await Discovery.parse(data) { try await self.json($0) }
    }

    func history(session name: String, limit: Int, before: String?) async throws -> HistoryPage {
        guard (1...100).contains(limit) else { throw ControllerError("invalid_limit", "Invalid history page size.") }
        let unreserved = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        func quote(_ text: String) -> String { text.addingPercentEncoding(withAllowedCharacters: unreserved) ?? "" }
        var path = "/sessions/\(quote(name))/history?limit=\(limit)"
        if let before { path += "&before=" + quote(before) }
        let data: JSON
        do { data = try await json(path) } catch let error as ControllerError {
            if error.status == 404 { return HistoryPage(exchanges: [], hasMore: false, nextCursor: nil) }
            throw error
        }
        guard data["conversation_id"]?.string == name, let hasMore = data["has_more"]?.bool,
              let rows = data["exchanges"]?.array, rows.count <= limit else { throw invalidResponse() }
        let exchanges: [Exchange] = try rows.map {
            guard let run = $0["run_id"]?.string, let prompt = $0["prompt"]?.string,
                  let response = $0["response"]?.string, let at = $0["completed_at"]?.string else { throw invalidResponse() }
            return Exchange(runID: run, prompt: prompt, response: response, completedAt: at)
        }
        let cursor = data["next_cursor"]
        if hasMore, (cursor?.string ?? "").isEmpty { throw invalidResponse() }
        return HistoryPage(exchanges: exchanges, hasMore: hasMore, nextCursor: cursor?.string)
    }

    func submit(body: Data) async throws -> String {
        let data = try await json("/runs", body: body, status: 202)
        guard data["status"]?.string == "running", let id = data["run_id"]?.string, fullMatch("[0-9a-f]{32}", id) else {
            throw invalidResponse()
        }
        return id
    }

    func cancel(runID: String) async throws {
        do { _ = try await json("/runs/\(runID)/cancel", body: Data(), status: 202) } catch let error as ControllerError {
            if !(error.status == 409 && error.code == "finished") { throw error }
        }
    }

    func lookup(runID: String, provider: String) async throws -> JSON? {
        let data = try await json("/runs/\(runID)")
        guard data["run_id"]?.string == runID else { throw invalidResponse() }
        if data["status"]?.string == "running" { return nil }
        guard let event = data["result"] else { throw invalidResponse() }
        try validateEvent(event, runID: runID, provider: provider)
        guard data["status"]?.string == event["status"]?.string, terminalEvents.contains(event["type"]?.string ?? "") else {
            throw invalidResponse()
        }
        return event
    }

    func events(runID: String, provider: String, after: Int) -> AsyncThrowingStream<JSON, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let (bytes, response) = try await self.session.bytes(
                        for: try self.request("GET", "/runs/\(runID)/events?after=\(after)", body: nil, stream: true))
                    guard let http = response as? HTTPURLResponse else { throw invalidResponse() }
                    if http.statusCode != 200 {
                        var body = Data()
                        for try await byte in bytes { body.append(byte); if body.count >= 65536 { break } }
                        throw self.failure(status: http.statusCode, body: body)
                    }
                    var line = [UInt8]()
                    var id: String?
                    var payload = [String]()
                    var size = 0
                    for try await byte in bytes {
                        size += 1
                        if size > Self.maxBytes { throw invalidResponse() }
                        if byte != 0x0a { line.append(byte); continue }
                        if line.last == 0x0d { line.removeLast() }
                        guard let text = String(bytes: line, encoding: .utf8) else { throw invalidResponse() }
                        line.removeAll(keepingCapacity: true)
                        if !text.isEmpty {
                            let parts = text.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
                            let key = String(parts[0])
                            var value = parts.count > 1 ? String(parts[1]) : ""
                            if value.hasPrefix(" ") { value.removeFirst() }
                            if key == "data" { payload.append(value) } else if key == "id" {
                                id = value.trimmingCharacters(in: .whitespaces)
                            }
                            continue
                        }
                        if !payload.isEmpty {
                            guard let event = try? JSON.parse(Data(payload.joined(separator: "\n").utf8)) else {
                                throw invalidResponse()
                            }
                            try validateEvent(event, runID: runID, provider: provider)
                            guard id == String(event["sequence"]?.int ?? -1) else { throw invalidResponse() }
                            continuation.yield(event)
                        }
                        id = nil
                        payload = []
                        size = 0
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: self.transport(error))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// Slot for the h-mesh office API (REST v2). Not designed into the app yet:
/// every call says so instead of guessing at a contract.
struct HMeshBackend: AgentBackend {
    private func unsupported() -> ControllerError {
        ControllerError("unsupported", "h-mesh is not supported by this build.")
    }

    func discover() async throws -> Discovery { throw unsupported() }
    func history(session: String, limit: Int, before: String?) async throws -> HistoryPage { throw unsupported() }
    func submit(body: Data) async throws -> String { throw unsupported() }
    func cancel(runID: String) async throws { throw unsupported() }
    func lookup(runID: String, provider: String) async throws -> JSON? { throw unsupported() }
    func events(runID: String, provider: String, after: Int) -> AsyncThrowingStream<JSON, Error> {
        AsyncThrowingStream { $0.finish(throwing: unsupported()) }
    }
}
