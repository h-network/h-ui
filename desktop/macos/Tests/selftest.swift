// Logic self-test for desktop/shared. Run with: desktop/macos/build.sh --test
// Compiled as main.swift together with the shared sources. No network.
import Foundation

var failures = 0
var checks = 0

func expect(_ condition: Bool, _ what: String, line: Int = #line) {
    checks += 1
    if !condition { failures += 1; print("FAIL line \(line): \(what)") }
}

func text(_ data: Data) -> String { String(decoding: data, as: UTF8.self) }

// MARK: JSON

do {
    let source = #"{"b":1,"a":[true,null,"x\u00e9\ud83d\ude00"],"c":{"z":1.5,"y":-2}}"#
    let value = try JSON.parse(Data(source.utf8))
    expect(value.keys == ["b", "a", "c"], "key order kept")
    expect(value["a"]?.array?.count == 3, "array parsed")
    expect(value["a"]?.array?[2].string == "xé😀", "unicode escapes")
    expect(value["c"]?["y"]?.int == -2, "negative int")
    expect(text(value.serialized()) == #"{"b":1,"a":[true,null,"xé😀"],"c":{"z":1.5,"y":-2}}"#, "round trip, non-ASCII kept")
    expect((try? JSON.parse(Data("{\"a\":1,\"a\":2}".utf8), rejectDuplicates: true)) == nil, "duplicate keys refused")
    expect((try? JSON.parse(Data("{\"a\":1.5}".utf8), allowFloats: false)) == nil, "floats refused on request")
    expect((try? JSON.parse(Data("\"\\ud800\"".utf8))) == nil, "lone surrogate refused")
    expect((try? JSON.parse(Data("[1,]".utf8))) == nil, "trailing comma refused")
    expect((try? JSON.parse(Data("NaN".utf8))) == nil, "NaN refused")
    expect((try? JSON.parse(Data("{} x".utf8))) == nil, "trailing garbage refused")
    expect((try? JSON.parse(Data("true".utf8))) != nil, "bool value parses")
} catch {
    expect(false, "JSON parse threw \(error)")
}

// MARK: Server addresses and origin

func parses(_ input: String) -> URL? { try? ServerURL.parse(input) }
expect(parses("https://agent.example.org")?.absoluteString == "https://agent.example.org", "plain https")
expect(parses("Agent.Example.org")?.absoluteString == "https://agent.example.org", "bare host gets https, lower case")
expect(parses("https://a.example.org:443/")?.absoluteString == "https://a.example.org", "default port dropped")
expect(parses("https://a.example.org:8443")?.absoluteString == "https://a.example.org:8443", "port kept")
expect(parses("http://127.0.0.1:8765")?.absoluteString == "http://127.0.0.1:8765", "loopback http allowed")
expect(parses("http://example.org") == nil, "remote http refused")
expect(parses("https://u:p@example.org") == nil, "userinfo refused")
expect(parses("https://example.org/path") == nil, "path refused")
expect(parses("https://example.org/?a=1") == nil, "query refused")
expect(parses("https://exämple.org") == nil, "non-ascii host refused")
expect(parses("ftp://example.org") == nil, "other schemes refused")
expect((try? ServerURL.validateToken("abc def")) == nil, "token with space refused")
expect((try? ServerURL.validateToken("  abc-123_DEF  ")) == "abc-123_DEF", "token trimmed")

expect(AppOrigin.allows(URL(string: "hui://app/")!), "app root allowed")
expect(AppOrigin.allows(URL(string: "hui://app/api/x?y=1#z")!), "app path allowed")
expect(!AppOrigin.allows(URL(string: "hui://appx/")!), "sibling host refused")
expect(!AppOrigin.allows(URL(string: "https://app/")!), "other scheme refused")
expect(!AppOrigin.allows(URL(string: "https://evil.org/hui://app/")!), "embedded origin refused")
expect(((try? JSON.parse(Data(AppOrigin.contentRules.utf8)))?.array?.count) == 2, "content rules are JSON")

// MARK: Error mapping

expect(ConnectionState.from(ControllerError("transport", "x")) == .unreachable, "transport is unreachable")
expect(ConnectionState.from(ControllerError("tls", "x")) == .untrustedCertificate, "tls is certificate")
expect(ConnectionState.from(ControllerError("unauthorized", "x", status: 401)) == .unauthorised, "401 is unauthorised")
expect(ConnectionState.from(ControllerError("invalid_response", "x")) == .incompatible, "bad shape is incompatible")
expect(safeError(status: 409, data: ["error": ["code": "busy"]]).code == "busy", "known code kept")
expect(safeError(status: 500, data: ["error": ["code": "<script>"]]).code == "http_500", "unknown code replaced")
expect(safeError(status: 401, data: .object([])).code == "unauthorized", "401 fixed")

// MARK: Scripted backend

let capabilities = #"""
{"mode":"standalone","session":"s1","provider":"claude",
 "providers":{"claude":{"installed":true,"available":true,"streaming":"deltas","efforts":["","low","high"],
   "model":{"allowed":["m1","m2"],"preferences":[{"model":"m1"}]},"accounts":[],"profiles":[]},
  "codex":{"installed":false,"available":false,"reason":"not_installed"}},
 "settings":{"startup_profile":""},"management":{"enabled":[],"operations":[]},
 "limits":{"history":{"turns":{"default":3,"max":10},"budget_bytes":{"default":1000,"max":5000},
   "age_seconds":{"default":null,"max":86400}},"prompt_bytes":1000,"body_bytes":2000}}
"""#

final class ScriptedBackend: AgentBackend {
    var submitError: ControllerError?
    var submitted: [Data] = []
    let runID = String(repeating: "a", count: 32)

    func discover() async throws -> Discovery {
        try await Discovery.parse(try JSON.parse(Data(capabilities.utf8))) { _ in .object([]) }
    }

    func history(session: String, limit: Int, before: String?) async throws -> HistoryPage {
        HistoryPage(exchanges: [Exchange(runID: runID, prompt: "p", response: "r", completedAt: "t")], hasMore: false, nextCursor: nil)
    }

    func submit(body: Data) async throws -> String {
        if let submitError { throw submitError }
        submitted.append(body)
        return runID
    }

    func cancel(runID: String) async throws {}

    private func event(_ sequence: Int, _ type: String, _ extra: [(String, JSON)] = []) -> JSON {
        var pairs: [(String, JSON)] = [("run_id", .string(runID)), ("provider", "claude"), ("sequence", .int(sequence)), ("type", .string(type))]
        if type.hasPrefix("run.") && type != "run.started" { pairs.append(("status", .string(String(type.dropFirst(4))))) }
        return .object(pairs + extra)
    }

    func lookup(runID: String, provider: String) async throws -> JSON? {
        event(4, "run.completed", [("response", "hello"), ("usage", ["input_tokens": 3, "output_tokens": 2])])
    }

    func events(runID: String, provider: String, after: Int) -> AsyncThrowingStream<JSON, Error> {
        AsyncThrowingStream { continuation in
            continuation.yield(self.event(1, "run.started"))
            continuation.yield(self.event(2, "assistant.delta", [("text", "hel")]))
            continuation.yield(self.event(3, "assistant.delta", [("text", "lo")]))
            continuation.yield(self.event(4, "run.completed", [("response", "hello"),
                                                              ("usage", ["input_tokens": 3, "output_tokens": 2])]))
            continuation.finish()
        }
    }
}

func request(_ method: String, _ path: String, query: String? = nil, headers: [String: String] = [:], body: JSON? = nil) -> GatewayRequest {
    var all = headers
    if body != nil { all["content-type"] = "application/json" }
    return GatewayRequest(method: method, path: path, query: query, headers: all, body: body?.serialized() ?? Data())
}

func json(_ response: GatewayResponse) -> JSON { (try? JSON.parse(response.body)) ?? .null }

let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("h-ui-selftest-\(UUID().uuidString)")
defer { try? FileManager.default.removeItem(at: temporary) }
let assets = AppAssets(files: ["/": (Data("<html></html>".utf8), "text/html; charset=utf-8"),
                               "/app.js": (Data("1".utf8), "text/javascript"), "/app.css": (Data("a{}".utf8), "text/css")])
let backend = ScriptedBackend()
let key1 = String(repeating: "1", count: 32)
let key2 = String(repeating: "2", count: 32)

do {
    let gateway = try await AppGateway.start(backend: backend, stateDirectory: temporary, scope: ["https://t.example"], assets: assets)

    // Assets and policy
    var response = await gateway.handle(request("GET", "/"))
    expect(response.status == 200 && text(response.body) == "<html></html>", "index served")
    response = await gateway.handle(request("GET", "/api/connections/agent/snapshot"))
    expect(response.status == 401, "snapshot needs a session")
    response = await gateway.handle(request("GET", "/api/../x"))
    expect(response.status == 400, "path traversal refused")
    response = await gateway.handle(request("POST", "/app.js"))
    expect(response.status == 405, "assets are GET only")
    response = await gateway.handle(request("GET", "/api/session", headers: ["origin": "https://evil.example"]))
    expect(response.status == 403, "foreign origin refused")
    response = await gateway.handle(request("GET", "/nothing"))
    expect(response.status == 404, "unknown route")

    // Login once
    let launch = gateway.newLaunchToken()
    response = await gateway.handle(request("POST", "/api/session", body: ["launch_token": "wrong"]))
    expect(response.status == 401, "wrong launch token refused")
    response = await gateway.handle(request("POST", "/api/session", body: ["launch_token": .string(launch)]))
    let csrf = json(response)["csrf"]?.string ?? ""
    expect(response.status == 200 && !csrf.isEmpty, "launch token exchanged")
    response = await gateway.handle(request("POST", "/api/session", body: ["launch_token": .string(launch)]))
    expect(response.status == 401, "launch token is single use")
    let auth = ["x-h-ui-csrf": csrf]

    // Snapshot shape
    response = await gateway.handle(request("GET", "/api/connections/agent/snapshot"))
    var view = json(response)
    let snapshot = view["snapshot"]
    expect(snapshot?["selected_provider"]?.string == "claude", "default provider selected")
    expect(snapshot?["providers"]?.array?.count == 2, "providers kept in order")
    expect(snapshot?["effective_actions"]?.array?.compactMap(\.string).contains("submit") == true, "submit available")
    expect(snapshot?["tuning"]?["history_turns"]?.isNull == true, "tuning nulls present")
    let cursor = view["cursor"]?.string ?? ""
    expect(cursor.count > 24, "cursor present")

    // Writes need CSRF and valid bodies
    let sendBody: JSON = ["dedup_key": .string(key1), "revision": 0, "text": "hi"]
    response = await gateway.handle(request("POST", "/api/connections/agent/send", body: sendBody))
    expect(response.status == 403, "write without csrf refused")
    response = await gateway.handle(request("POST", "/api/connections/agent/send", headers: auth, body: ["text": "hi"]))
    expect(response.status == 400, "wrong fields refused")
    response = await gateway.handle(request("POST", "/api/connections/agent/send", headers: auth,
                                            body: ["dedup_key": .string(key1), "revision": 5, "text": "hi"]))
    expect(response.status == 409 && json(response)["error"]?["code"]?.string == "stale_revision", "stale revision")

    // Send and follow to completion
    response = await gateway.handle(request("POST", "/api/connections/agent/send", headers: auth, body: sendBody))
    let turn = json(response)["turn_id"]?.string ?? ""
    expect(response.status == 202 && turn.count == 32, "send accepted")
    response = await gateway.handle(request("POST", "/api/connections/agent/send", headers: auth, body: sendBody))
    expect(response.status == 409 && json(response)["error"]?["code"]?.string == "duplicate", "duplicate key refused")
    var phase = ""
    for _ in 0..<100 {
        view = json(await gateway.handle(request("GET", "/api/connections/agent/snapshot")))
        phase = view["turn"]?["phase"]?.string ?? ""
        if phase == "completed" { break }
        try await Task.sleep(nanoseconds: 20_000_000)
    }
    expect(phase == "completed", "turn completed, phase \(phase)")
    expect(view["turn"]?["terminal"]?["final_text"]?.string == "hello", "final text")
    expect(view["turn"]?["draft"]?.string == "", "draft cleared")
    expect(backend.submitted.count == 1 && text(backend.submitted[0]).contains("\"prompt\":\"hi\""), "backend got the prompt")
    expect(!text(backend.submitted[0]).contains("\"provider\""), "default provider not repeated")

    // Event replay from the first cursor
    response = await gateway.handle(request("GET", "/api/connections/agent/events", query: "after=" + cursor))
    var names = [String]()
    if let stream = response.stream {
        for await frame in stream {
            let frameText = text(frame)
            if let line = frameText.split(separator: "\n").first(where: { $0.hasPrefix("event: ") }) { names.append(String(line.dropFirst(7))) }
            if names.contains("TurnTerminal") && names.last == "StateChanged" { break }
        }
    }
    expect(names.contains("TurnStarted") && names.contains("TurnTextDelta") && names.contains("TurnTerminal"), "events replayed: \(names)")
    response = await gateway.handle(request("GET", "/api/connections/agent/events", query: "after=" + String(repeating: "0", count: 24) + ":0"))
    var firstFrame = ""
    if let stream = response.stream { for await frame in stream { firstFrame = text(frame); break } }
    expect(firstFrame.hasPrefix("event: reset"), "unknown epoch resets")

    // Usage and history
    response = await gateway.handle(request("GET", "/api/connections/agent/usage"))
    expect(json(response)["session_totals_by_provider"]?["claude"]?["input_tokens"]?.int == 3, "usage totals")
    response = await gateway.handle(request("GET", "/api/connections/agent/history", query: "limit=5"))
    let rows = json(response)["exchanges"]?.array
    expect(rows?.count == 1 && rows?[0]["run_id"] == nil, "history hides run ids")
    response = await gateway.handle(request("GET", "/api/connections/agent/history", query: "limit=0"))
    expect(response.status == 400, "bad limit refused")

    // Settings
    let revision = json(await gateway.handle(request("GET", "/api/connections/agent/snapshot")))["snapshot"]?["revision"]?.int ?? -1
    response = await gateway.handle(request("POST", "/api/connections/agent/model", headers: auth,
                                            body: ["dedup_key": .string(key2), "revision": .int(revision), "value": "m2"]))
    expect(response.status == 200 && json(response)["snapshot"]?["tuning"]?["model"]?.string == "m2", "model set")
    response = await gateway.handle(request("POST", "/api/connections/agent/model", headers: auth,
                                            body: ["dedup_key": .string(String(repeating: "3", count: 32)), "revision": .int(revision + 1), "value": "nope"]))
    expect(response.status == 400, "model outside the allowed list refused")

    // Uncertain outcome when the submit is lost
    backend.submitError = ControllerError("transport", "Backend connection interrupted.")
    let revision2 = json(await gateway.handle(request("GET", "/api/connections/agent/snapshot")))["snapshot"]?["revision"]?.int ?? -1
    response = await gateway.handle(request("POST", "/api/connections/agent/send", headers: auth,
                                            body: ["dedup_key": .string(String(repeating: "4", count: 32)), "revision": .int(revision2), "text": "again"]))
    expect(response.status == 202, "second send accepted")
    for _ in 0..<100 {
        view = json(await gateway.handle(request("GET", "/api/connections/agent/snapshot")))
        phase = view["turn"]?["phase"]?.string ?? ""
        if phase == "uncertain" { break }
        try await Task.sleep(nanoseconds: 20_000_000)
    }
    expect(phase == "uncertain", "lost submit is uncertain, phase \(phase)")
    expect(view["turn"]?["terminal"]?["can_check_status"]?.bool == false, "no status check without a run id")
    expect(backend.submitted.count == 1, "uncertain send is never retried")

    // Sign out ends the session
    response = await gateway.handle(request("DELETE", "/api/session", headers: auth))
    expect(response.status == 204, "sign out")
    response = await gateway.handle(request("GET", "/api/connections/agent/snapshot"))
    expect(response.status == 401, "session gone after sign out")

    await gateway.close()
} catch {
    expect(false, "gateway scenario threw \(error)")
}

// MARK: Draft tail

let tail = Feed.decodeTail(Array(("é" + String(repeating: "a", count: 10)).utf8), limit: 10)
expect(tail == String(repeating: "a", count: 10), "split character dropped at the cut")

print("\(checks) checks, \(failures) failed")
exit(failures == 0 ? 0 : 1)
