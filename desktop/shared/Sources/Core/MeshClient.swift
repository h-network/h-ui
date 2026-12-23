import Foundation

/// REST v2 + SSE client for an h-mesh office. Same trust rules as the h-agent backend: https only
/// (loopback http for labs), the pinned certificate checked on every connection (events included),
/// redirects refused, the bearer only ever in its own requests.
final class MeshClient {
    let base: URL
    private let token: String
    private let session: URLSession
    private let guardian: SessionGuard

    init(server: URL, token: String, pin: String?) throws {
        guard fullMatch("[!-~]+", token) else {
            throw ControllerError("configuration", "The token must be visible ASCII without spaces.")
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

    private func request(_ method: String, _ path: String, query: [(String, String)], body: JSON?, headers: [String: String],
                         stream: Bool) throws -> URLRequest {
        var components = URLComponents(url: base, resolvingAgainstBaseURL: false)
        components?.path = path
        if !query.isEmpty { components?.queryItems = query.map { URLQueryItem(name: $0.0, value: $0.1) } }
        guard let url = components?.url else { throw ControllerError("invalid_request", "Invalid request.") }
        var request = URLRequest(url: url, timeoutInterval: stream ? 30 : 15)
        request.httpMethod = method
        request.setValue(stream ? "text/event-stream" : "application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        if let body {
            request.httpBody = body.serialized()
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return request
    }

    private func transport(_ error: Error) -> Error {
        if error is ControllerError { return error }
        if guardian.pinMismatch { return ControllerError("tls_pin", "The server's certificate does not match the pinned certificate.") }
        if error is CancellationError { return error }
        if let url = error as? URLError {
            switch url.code {
            case .secureConnectionFailed, .serverCertificateHasBadDate, .serverCertificateUntrusted,
                 .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .clientCertificateRejected, .clientCertificateRequired:
                return ControllerError("tls", "The server's certificate was refused.")
            case .cancelled: return CancellationError()
            default: break
            }
        }
        return ControllerError("transport", "Backend connection interrupted.")
    }

    /// Fixed local error for a refused request. The server's `detail` is never shown.
    private func failure(_ status: Int) -> ControllerError {
        safeError(status: status, data: .object([]))
    }

    /// One request, one answer. `expect` lists the statuses that count as success.
    func json(_ method: String, _ path: String, query: [(String, String)] = [], body: JSON? = nil,
              headers: [String: String] = [:], expect: Set<Int> = [200]) async throws -> JSON {
        do {
            let (data, response) = try await session.data(for: try request(method, path, query: query, body: body, headers: headers, stream: false))
            guard let http = response as? HTTPURLResponse else { throw invalidResponse() }
            guard expect.contains(http.statusCode) else { throw failure(http.statusCode) }
            guard data.count <= 5 * 1024 * 1024, let value = try? JSON.parse(data), value.pairs != nil else { throw invalidResponse() }
            return value
        } catch {
            throw transport(error)
        }
    }

    /// An SSE stream. A 410 (cursor too old) surfaces as a `ControllerError` with status 410.
    func stream(_ path: String, query: [(String, String)] = []) -> AsyncThrowingStream<SSEFrame, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let (bytes, response) = try await self.session.bytes(for: try self.request("GET", path, query: query, body: nil, headers: [:], stream: true))
                    guard let http = response as? HTTPURLResponse else { throw invalidResponse() }
                    guard http.statusCode == 200 else { throw self.failure(http.statusCode) }
                    for try await frame in SSE.frames(bytes) { continuation.yield(frame) }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: self.transport(error))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

struct MeshCapabilities {
    let office: String
    let grants: Set<String>
    /// False when the server sent no `office_grants` at all; then nothing is hidden on its account.
    let grantsKnown: Bool
    /// `caller.role`: "operator" for the host's token, "device" for a paired one.
    let role: String
    let promptBytes: Int
    let envelopeBytes: Int

    var isDevice: Bool { role == "device" }

    /// Whether the token may use an office feature (`office_grants`). A paired device is least-privilege,
    /// so the UI shows only what its grants allow.
    func allows(_ grant: String) -> Bool { !grantsKnown || grants.contains(grant) }

    /// nil when the server is not an h-mesh office (so the caller can try h-agent).
    static func read(_ client: MeshClient) async throws -> MeshCapabilities? {
        let data: JSON
        do { data = try await client.json("GET", "/capabilities") } catch let error as ControllerError {
            if error.status == 404 || error.code == "invalid_response" { return nil }
            throw error
        }
        return parse(data)
    }

    static func parse(_ data: JSON) -> MeshCapabilities? {
        guard data["backend"]?.string == "mesh", data["api_version"]?.string?.hasPrefix("2.") == true else { return nil }
        let list = data["grants"]?["office_grants"]?.array ?? data["office_grants"]?.array
        let limits = data["limits"]
        return MeshCapabilities(office: data["office"]?.string ?? "office", grants: Set((list ?? []).compactMap(\.string)),
                                grantsKnown: list != nil, role: data["caller"]?["role"]?.string ?? "operator",
                                promptBytes: limits?["prompt_bytes"]?.int ?? 1_048_576,
                                envelopeBytes: limits?["envelope_bytes"]?.int ?? 1_048_576)
    }
}

/// Who the token belongs to (`GET /whoami`): for a paired device, its name and id.
struct MeshIdentity: Equatable {
    let kind: String?
    let deviceID: String?
    let deviceName: String?

    static func parse(_ data: JSON) -> MeshIdentity {
        MeshIdentity(kind: data["kind"]?.string, deviceID: data["device_id"]?.string, deviceName: data["device_name"]?.string)
    }

    /// Best effort: the name is a nicety, so a failure shows nothing instead of failing the connection.
    static func read(_ client: MeshClient) async -> MeshIdentity? {
        (try? await client.json("GET", "/whoami")).map(parse)
    }
}

/// One colleague in the office roster.
struct MeshAgent: Equatable {
    let name: String
    let portType: String
    let cli: String?
    let model: String?
    var presence: String
    var paused: Bool
    /// The office's own lead flag (`lead` in `agent_details`, and the top-level `lead` name). Never inferred from the name.
    var isLead = false

    var isColleague: Bool { !["api", "host", "relay", "switch", "watchdog", "office"].contains(name) && ["headless", "tmux", "openshell"].contains(portType) }

    static func roster(_ data: JSON) -> [MeshAgent] {
        let named = data["lead"]?.string
        return (data["agent_details"]?.array ?? []).compactMap { entry in
            guard let name = entry["agent"]?.string, let port = entry["port_type"]?.string else { return nil }
            var agent = MeshAgent(name: name, portType: port, cli: entry["cli"]?.string, model: entry["model"]?.string,
                                  presence: entry["presence"]?["state"]?.string ?? "unknown", paused: entry["paused"]?.bool == true)
            agent.isLead = entry["lead"]?.bool == true || (named != nil && named == name)
            return agent
        }
    }

    /// The persistent colleague the app opens on: the one the office flags as lead, else the first colleague.
    static func lead(_ roster: [MeshAgent]) -> MeshAgent? {
        let colleagues = roster.filter(\.isColleague)
        return colleagues.first(where: \.isLead) ?? colleagues.first
    }
}
