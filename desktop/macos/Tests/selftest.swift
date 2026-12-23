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


// MARK: Certificate pin

let der = Data("not a real certificate, just bytes".utf8)
let digest = CertificatePin.fingerprint(der)
expect(digest.count == 64 && digest == digest.lowercased(), "fingerprint is 64 lower-case hex")
expect(CertificatePin.matches(der: der, pin: digest), "exact pin matches")
expect(CertificatePin.matches(der: der, pin: digest.uppercased()), "case does not matter")
let colons = stride(from: 0, to: 64, by: 2).map { String(Array(digest)[$0..<$0 + 2]) }.joined(separator: ":")
expect(CertificatePin.matches(der: der, pin: colons), "colon-separated pin matches")
expect(!CertificatePin.matches(der: Data("other".utf8), pin: digest), "another certificate does not match")
expect(CertificatePin.normalize("abc") == nil && CertificatePin.normalize(String(repeating: "z", count: 64)) == nil, "bad pins refused")
var emptyMeansNone = false
do { emptyMeansNone = try ServerURL.validatePin("  ") == nil } catch {}
expect(emptyMeansNone, "empty pin means none")
expect((try? ServerURL.validatePin("12")) == nil, "short pin refused")
expect(ConnectionState.from(ControllerError("tls_pin", "x")) == .pinMismatch, "pin mismatch is its own state")

// MARK: Mermaid

if let loop = FlowDiagram.parse("graph LR\n  A[Write code] --> B{Compiles?}\n  B -->|No| A\n  B -->|Yes| C[Ship it]") {
    let layout = FlowLayout(loop)
    let layers = Dictionary(uniqueKeysWithValues: layout.placed.map { ($0.node.id, $0.layer) })
    expect(layers["A"] == 0 && layers["B"] == 1 && layers["C"] == 2, "a loop-back edge does not reorder the layers: \(layers)")
    expect(loop.edges.count == 3 && loop.edges.contains { $0.from == "B" && $0.to == "A" && $0.label == "No" }, "edges and labels parsed")
} else {
    expect(false, "flowchart with a loop parses")
}
expect(FlowDiagram.parse("sequenceDiagram\n A->>B: hi") == nil, "other diagram types are not previewed")

// MARK: Notification text

do {
    let reply = "## Result\n\nAll **CSP gates** pass under `default-src 'self'` and the contrast audit of the matte chips finished clean in both light and dark mode, with no regressions anywhere else."
    let done = NotificationText.make(agent: "h-agent", session: "mac", prompt: "audit", outcome: "completed", pills: 4,
                                     reply: reply, errorMessage: nil, showPreview: true)
    expect(done?.title == "h-agent finished", "title says finished")
    expect(done?.body.hasPrefix("Done · 4 pills — Result All CSP gates pass") == true, "state, pills and plain preview: \(done?.body ?? "nil")")
    expect((done?.body.count ?? 999) < 200 && done?.body.hasSuffix("…") == true, "preview is cut at a word with an ellipsis")
    expect(done?.body.contains("**") == false && done?.body.contains("`") == false, "markup is stripped from the preview")
    let hidden = NotificationText.make(agent: "h-agent", session: "mac", prompt: "audit", outcome: "completed", pills: 4,
                                       reply: reply, errorMessage: nil, showPreview: false)
    expect(hidden?.body == "“audit” completed in mac.", "no reply text when the preview is off: \(hidden?.body ?? "nil")")
    let failed = NotificationText.make(agent: "h-agent", session: "mac", prompt: "x", outcome: "failed", pills: 1,
                                       reply: nil, errorMessage: "The provider rate-limited the request.", showPreview: true)
    expect(failed?.body == "Failed · 1 pill — The provider rate-limited the request.", "failure carries the fixed reason")
    expect(NotificationText.make(agent: "a", session: "s", prompt: nil, outcome: "cancelled", pills: 0, reply: nil, errorMessage: nil, showPreview: true) == nil,
           "a stop the operator asked for is silent")
    expect(NotificationText.make(agent: "a", session: "s", prompt: nil, outcome: "uncertain", pills: 0, reply: "secret", errorMessage: nil, showPreview: true)?.body
           == "Run outcome uncertain — check status.", "uncertain never quotes text")
}

// MARK: History grouping

do {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "UTC")!
    let now = Dates.parse("2026-12-22T12:00:00Z")!
    func exchange(_ stamp: String, _ n: Int) -> Exchange { Exchange(runID: "r\(n)", prompt: "p\(n)", response: "a", completedAt: stamp) }
    let list = [exchange("2026-12-22T11:58:00Z", 1), exchange("2026-12-22T01:00:00Z", 2), exchange("2026-12-21T23:30:00Z", 3),
                exchange("2026-12-18T10:00:00Z", 4), exchange("not a date", 5)]
    let sections = HistoryGrouping.sections(list, now: now, calendar: calendar)
    expect(sections.map(\.day) == [.today, .yesterday, .earlier], "sections in order: \(sections.map(\.day))")
    expect(sections[0].items.count == 2 && sections[1].items.count == 1 && sections[2].items.count == 2, "exchanges per section")
    expect(sections[0].items.map(\.exchange.runID) == ["r1", "r2"], "newest first inside a section")
    expect(HistoryGrouping.relative("2026-12-22T11:59:40Z", now: now) == "now", "under a minute is now")
    expect(HistoryGrouping.relative("2026-12-22T11:58:00Z", now: now) == "2m", "minutes")
    expect(HistoryGrouping.relative("2026-12-22T10:30:00Z", now: now) == "1h", "hours")
    expect(HistoryGrouping.relative("garbage", now: now) == "garbage", "unreadable stamps pass through")
    expect(HistoryGrouping.sections([], now: now, calendar: calendar).isEmpty, "no sections when empty")
}

// MARK: Diff

let patch = """
diff --git a/desktop/Phone.swift b/desktop/Phone.swift
index 1a2b3c4..5d6e7f8 100644
--- a/desktop/Phone.swift
+++ b/desktop/Phone.swift
@@ -14,5 +14,4 @@ struct Phone
 keep one
 keep two
-removed a
-removed b
+added a
 keep three
\\ No newline at end of file
diff --git a/tools/run.py b/tools/run.py
--- a/tools/run.py
+++ b/tools/run.py
@@ -1,2 +1,3 @@
 import os
+import sys
 print(1)
"""
let parsed = DiffParser.parse(patch)
expect(parsed.count == 2, "two files, got \(parsed.count)")
if parsed.count == 2 {
    expect(parsed[0].name == "desktop/Phone.swift" && parsed[1].name == "tools/run.py", "file names from the +++ headers")
    expect(parsed[0].added == 1 && parsed[0].removed == 2, "counts for the first file: +\(parsed[0].added) -\(parsed[0].removed)")
    let removedA = parsed[0].lines.first { $0.text == "removed a" }
    expect(removedA?.kind == .removed && removedA?.old == 16 && removedA?.new == nil, "removed line keeps its old number")
    let addedA = parsed[0].lines.first { $0.text == "added a" }
    expect(addedA?.kind == .added && addedA?.new == 16 && addedA?.old == nil, "added line takes the next new number")
    expect(parsed[0].lines.contains { $0.kind == .note }, "no-newline marker kept as a note")
    expect(parsed[1].language == "python" && parsed[0].language == "swift", "language from the extension")
    expect(parsed[0].patch.contains("removed a") && !parsed[0].patch.contains("import sys"), "Copy Patch is per file")
    expect(DiffParser.totals(parsed) == (2, 2), "turn totals")
}
let bare = DiffParser.parse("-old line\n+new line\n+another")
expect(bare.count == 1 && bare[0].added == 2 && bare[0].removed == 1 && bare[0].name == nil, "a bare diff without headers still parses")
expect(DiffParser.parse("not a diff at all").isEmpty, "plain text is not a diff")
expect(DiffParser.parse("<script>alert(1)</script>").isEmpty, "markup is only ever text")

// MARK: Step card and Jump pill

do {
    let store = ChatStore()
    let turn = String(repeating: "8", count: 32)
    store.apply(.turnStarted(turn: turn, provider: "claude", cancellable: true))
    let before = store.streamedItems
    store.apply(.turnProgress(turn: turn, kind: "tool", callID: "c1", name: "Read", state: "started", outcome: nil))
    store.apply(.turnTextDelta(turn: turn, segment: "0", delta: "hello"))
    expect(store.streamedItems == before + 2, "a step and the first text count as streamed items")
    store.apply(.turnTextDelta(turn: turn, segment: "0", delta: " more"))
    expect(store.streamedItems == before + 2, "more text in the same paragraph is not a new item")
    store.apply(.turnTextDelta(turn: turn, segment: "0", delta: " end.\n\nNext paragraph"))
    expect(store.streamedItems == before + 3, "a new paragraph is a new item")
    store.apply(.turnProgress(turn: turn, kind: "tool", callID: "c1", name: "Read", state: "completed", outcome: "ok"))
    if case .assistant(let running)? = store.entries.last, let step = running.steps.first {
        expect(!step.isRunning && step.duration != nil && step.duration! >= 0, "a settled step has a duration")
        expect(running.steps.count == 1, "the same call id updates one step")
    } else {
        expect(false, "assistant turn present")
    }
    expect(!store.openSteps.contains(turn), "step card is collapsed by default")
    store.toggleSteps(turn)
    expect(store.openSteps.contains(turn), "step card state is kept in the store")
    store.apply(.turnProgress(turn: turn, kind: "tool", callID: "c2", name: "Write", state: "started", outcome: nil))
    expect(store.openSteps.contains(turn), "new steps do not collapse the card")
    store.reset()
    expect(store.openSteps.isEmpty, "reset clears card state")
}

// MARK: Dates

expect(Dates.parse("2026-12-22T16:31:20.448821Z") != nil, "fractional seconds parse")
expect(Dates.parse("2026-12-22T16:31:20Z") != nil, "whole seconds parse")
expect(Dates.parse("yesterday") == nil, "junk does not parse")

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

    /// Seven saved exchanges. Like the real agent: a page is oldest to newest, the first page is the
    /// latest, and the cursor names the exchanges before it.
    func history(session: String, limit: Int, before: String?) async throws -> HistoryPage {
        let saved = (1...7).map {
            Exchange(runID: String(format: "%032d", $0), prompt: "question \($0)", response: "answer \($0)", completedAt: "2026-12-22T10:0\($0):00.123456Z")
        }
        let upper = before.flatMap(Int.init) ?? saved.count
        let lower = max(0, upper - limit)
        return HistoryPage(exchanges: Array(saved[lower..<upper]), hasMore: lower > 0, nextCursor: lower > 0 ? String(lower) : nil)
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

let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("h-ui-selftest-\(UUID().uuidString)")
defer { try? FileManager.default.removeItem(at: temporary) }
let backend = ScriptedBackend()
let key1 = String(repeating: "1", count: 32)
let key2 = String(repeating: "2", count: 32)

func settle(_ condition: @MainActor () -> Bool) async -> Bool {
    for _ in 0..<150 {
        if await condition() { return true }
        try? await Task.sleep(nanoseconds: 20_000_000)
    }
    return false
}

do {
    let caps = try await backend.discover()
    let store = try StateStore(directory: temporary, scope: ["https://t.example", caps.session])
    let (stream, continuation) = AsyncStream<UiEvent>.makeStream()
    let controller = try Controller(api: backend, caps: caps, store: store, emit: { continuation.yield($0) })
    let chat = ChatStore()
    let reader = Task { for await event in stream { chat.apply(event) } }

    let first = await controller.snapshot()
    expect(first.selectedProvider == "claude" && first.providers.map(\.name) == ["claude", "codex"], "default provider, order kept")
    expect(first.effectiveActions.contains("submit") && first.effectiveActions.contains("model"), "actions offered")
    expect(first.json["tuning"]?["history_turns"]?.isNull == true, "tuning nulls in the snapshot JSON")

    // A send, followed to completion through the reducer
    chat.addUser("hi")
    var turnID = ""
    do { turnID = try await controller.send(text: "hi", key: key1, revision: 0) } catch { expect(false, "send threw \(error)") }
    expect(turnID.count == 32, "send returns a turn id")
    let done = await settle { if case .assistant(let turn)? = chat.entries.last { return turn.phase == .completed }; return false }
    expect(done, "turn completed")
    if case .assistant(let turn)? = chat.entries.last {
        expect(turn.text == "hello" && turn.message == nil, "final text shown, got \(turn.text)")
        expect(turn.provider == "claude" && turn.accepted, "provider and admission recorded")
    }
    if case .user(let message)? = chat.entries.first { expect(message.turnID == turnID, "user message bound to its turn") }
    let sent = String(decoding: backend.submitted.first ?? Data(), as: UTF8.self)
    expect(sent.contains("\"prompt\":\"hi\"") && !sent.contains("\"provider\""), "backend got the prompt, default provider not repeated")

    // Guards
    do { _ = try await controller.send(text: "again", key: key1, revision: 1); expect(false, "duplicate key should throw") }
    catch let problem as Problem { expect(problem.code == "duplicate", "duplicate key refused") } catch { expect(false, "wrong error \(error)") }
    do { _ = try await controller.send(text: "again", key: key2, revision: 0); expect(false, "stale revision should throw") }
    catch let problem as Problem { expect(problem.code == "stale_revision", "stale revision refused") } catch { expect(false, "wrong error \(error)") }
    do { _ = try await controller.send(text: "   ", key: key2, revision: 99); expect(false, "blank text should throw") }
    catch { expect(true, "blank or stale text refused") }

    // Usage and history
    let usage = try await controller.usageSnapshot()
    expect(usage.json["session_totals_by_provider"]?["claude"]?["input_tokens"]?.int == 3, "usage totals")
    let page = try await controller.history(limit: 5, before: nil)
    expect(page.exchanges.count == 5 && page.json["exchanges"]?.array?[0]["run_id"] == nil, "history page, run ids hidden")

    // Settings
    let revision = await controller.snapshot().revision
    let changed = try await controller.change(action: "model", value: "m2", key: String(repeating: "3", count: 32), revision: revision)
    expect(changed.tuning.model == "m2", "model set")
    do { _ = try await controller.change(action: "model", value: "nope", key: String(repeating: "4", count: 32), revision: changed.revision); expect(false, "bad model should throw") }
    catch let error as ControllerError { expect(error.code == "invalid_model", "model outside the allowed list refused") } catch { expect(false, "wrong error \(error)") }

    // Uncertain outcome when the submit is lost, never retried
    backend.submitError = ControllerError("transport", "Backend connection interrupted.")
    chat.addUser("again")
    let revision2 = await controller.snapshot().revision
    _ = try await controller.send(text: "again", key: String(repeating: "5", count: 32), revision: revision2)
    let uncertain = await settle { if case .assistant(let turn)? = chat.entries.last { return turn.phase == .uncertain }; return false }
    expect(uncertain, "lost submit is uncertain")
    if case .assistant(let turn)? = chat.entries.last { expect(!turn.canCheckStatus, "no status check without a run id") }
    expect(backend.submitted.count == 1, "uncertain send is never retried")

    // Saved exchanges shown above must not capture the binding of a new turn.
    let hydratedFirst = ChatStore()
    hydratedFirst.prepend(try await controller.history(limit: 2, before: nil), jumpToEnd: true)
    let freshID = hydratedFirst.addUser("fresh")
    hydratedFirst.apply(.turnStarted(turn: String(repeating: "7", count: 32), provider: "claude", cancellable: true))
    hydratedFirst.apply(.turnBusy(turn: String(repeating: "7", count: 32)))
    expect(hydratedFirst.entries.contains { if case .user(let message) = $0 { return message.id == freshID && message.refusal != nil }; return false },
           "a busy refusal lands on the new message, not on a saved one")
    expect(!hydratedFirst.entries.contains { if case .user(let message) = $0 { return message.id != freshID && message.refusal != nil }; return false },
           "saved messages are never marked refused")

    // Another client holds the agent: 409 busy leaves no running turn behind.
    backend.submitError = ControllerError("busy", "Still working.", status: 409)
    let busyUser = chat.addUser("while busy")
    let revision3 = await controller.snapshot().revision
    _ = try await controller.send(text: "while busy", key: String(repeating: "6", count: 32), revision: revision3)
    let settledBusy = await settle { chat.activeTurn == nil && chat.entries.contains { if case .notice = $0 { return true }; return false } }
    expect(settledBusy, "busy refusal leaves no active turn and shows a notice")
    expect(!chat.entries.contains { if case .assistant(let turn) = $0 { return turn.text.isEmpty && turn.phase == .thinking }; return false },
           "no stuck Working card after busy")
    expect(chat.entries.contains { if case .user(let message) = $0 { return message.id == busyUser && message.refusal != nil }; return false },
           "the busy message is marked not sent")
    let afterBusy = await controller.snapshot()
    expect(afterBusy.activeTurnID == nil && afterBusy.effectiveActions.contains("submit"), "the agent accepts the next prompt")

    reader.cancel()
    await controller.shutdown(timeout: 1)
} catch {
    expect(false, "controller scenario threw \(error)")
}

// MARK: Reopen and hydrate

do {
    let caps = try await backend.discover()
    let store = try StateStore(directory: temporary, scope: ["https://hydrate.example", caps.session])
    let controller = try Controller(api: backend, caps: caps, store: store, emit: { _ in })

    // Connect: the latest four exchanges, oldest at the top, newest at the bottom.
    let window = ChatStore()
    window.prepend(try await controller.history(limit: AppModel.hydrateCount, before: nil))
    func texts(_ chat: ChatStore) -> [String] {
        chat.entries.map { entry in
            switch entry {
            case .user(let message): return message.text
            case .assistant(let turn): return turn.text
            case .notice(let notice): return notice.text
            }
        }
    }
    expect(texts(window) == ["question 4", "answer 4", "question 5", "answer 5", "question 6", "answer 6", "question 7", "answer 7"],
           "hydrated newest at the bottom: \(texts(window))")
    expect(window.hasOlder && window.olderCursor == "3", "older pages remain")

    // Scroll up: pages of five continue from the cursor, with no overlap.
    let cursor = window.beginOlder()
    expect(cursor == "3" && window.beginOlder() == nil, "one older load at a time")
    window.prepend(try await controller.history(limit: AppModel.olderPage, before: cursor))
    expect(texts(window).first == "question 1" && texts(window).count == 14, "older page prepended, \(texts(window).count) rows")
    expect(Array(texts(window).prefix(6)) == ["question 1", "answer 1", "question 2", "answer 2", "question 3", "answer 3"], "older page keeps its order")
    expect(Set(window.entries.map(\.id)).count == window.entries.count, "no duplicate rows")
    expect(!window.hasOlder && window.beginOlder() == nil, "nothing older left")

    // Reopen: a new window over the same app-level store keeps the transcript; a
    // relaunch hydrates the same exchanges again from the agent.
    expect(texts(window).count == 14, "transcript kept while the window is closed")
    let relaunched = ChatStore()
    relaunched.prepend(try await controller.history(limit: AppModel.hydrateCount, before: nil))
    expect(texts(relaunched) == Array(texts(window).suffix(8)), "relaunch shows the last exchanges, not an empty chat")

    // The app model starts once: opening the window again must not reconnect and reset.
    setenv("H_UI_AGENT_URL", "http://127.0.0.1:9", 1)
    setenv("H_UI_AGENT_TOKEN", "selftest-token", 1)
    let model = AppModel()
    model.start()
    model.chat.addNotice("kept")
    model.start()
    expect(texts(model.chat) == ["kept"], "second start() leaves the transcript alone")
    await model.shutdown()
    unsetenv("H_UI_AGENT_URL")
    unsetenv("H_UI_AGENT_TOKEN")
    await controller.shutdown(timeout: 1)
} catch {
    expect(false, "hydrate scenario threw \(error)")
}

// MARK: Markdown

let blocks = Markdown.parse("""
# Title

Some *text* with `code`.

- one
- two

1. first
2. second

```swift
let x = 1
```

| a | b |
| - | - |
| 1 | 2 |

> quoted
---
```unterminated
tail
""")
expect(blocks.count == 9, "block count \(blocks.count)")
expect(blocks.first == .heading(level: 1, text: "Title"), "heading")
expect(blocks.contains(.bullets(["one", "two"])), "bullets")
expect(blocks.contains(.numbered(start: 1, items: ["first", "second"])), "numbered")
expect(blocks.contains(.code(language: "swift", text: "let x = 1")), "fenced code")
expect(blocks.contains(.table(header: ["a", "b"], rows: [["1", "2"]])), "table")
expect(blocks.contains(.rule), "rule")
expect(blocks.last == .code(language: "unterminated", text: "tail"), "unterminated fence is code")

// MARK: Draft tail

let tail = Feed.decodeTail(Array(("é" + String(repeating: "a", count: 10)).utf8), limit: 10)
expect(tail == String(repeating: "a", count: 10), "split character dropped at the cut")

// MARK: h-mesh office

do {
    let agents = try JSON.parse(Data(#"""
    {"agents":["api","coder","host","lead","reviewer"],"events_cursor":null,"agent_details":[
     {"agent":"api","port_type":"api","cli":null,"presence":{"state":"unknown"},"paused":false},
     {"agent":"coder","port_type":"headless","cli":"claude","model":"m1","presence":{"state":"idle"},"paused":false},
     {"agent":"host","port_type":"office","presence":{"state":"unknown"},"paused":false},
     {"agent":"lead","port_type":"headless","cli":"claude","model":"m1","presence":{"state":"working"},"paused":false},
     {"agent":"reviewer","port_type":"tmux","cli":"codex","presence":{"state":"unknown"},"paused":true}]}
    """#.utf8))
    let roster = MeshAgent.roster(agents)
    expect(roster.count == 5, "roster keeps every participant")
    expect(roster.filter(\.isColleague).map(\.name) == ["coder", "lead", "reviewer"], "api and host are not colleagues")
    expect(MeshAgent.lead(roster)?.name == "coder", "with no lead flag, a colleague named lead is not special: the first colleague")
    expect(MeshAgent.lead(roster.filter { $0.name != "lead" })?.name == "coder", "otherwise the first colleague")
    expect(MeshAgent.lead(roster.filter { !$0.isColleague }) == nil, "no colleague, no lead")
    expect(roster.first { $0.name == "reviewer" }?.paused == true && roster.first { $0.name == "lead" }?.presence == "working", "presence and paused are read")
}

do {
    // The office names its lead; it need not be called "lead" and may be a tmux colleague.
    let flagged = try JSON.parse(Data(#"""
    {"agents":["coder","lead","pane"],"lead":"pane","agent_details":[
     {"agent":"coder","port_type":"headless","lead":false,"presence":{"state":"idle"}},
     {"agent":"lead","port_type":"headless","lead":false,"presence":{"state":"idle"}},
     {"agent":"pane","port_type":"tmux","lead":true,"presence":{"state":"working"}}]}
    """#.utf8))
    let roster = MeshAgent.roster(flagged)
    expect(MeshAgent.lead(roster)?.name == "pane", "the office's lead flag wins over a colleague named lead")
    expect(roster.filter(\.isLead).map(\.name) == ["pane"], "only the flagged agent carries the lead badge")
    let topLevelOnly = MeshAgent.roster(try JSON.parse(Data(#"{"lead":"reviewer","agent_details":[{"agent":"coder","port_type":"headless"},{"agent":"reviewer","port_type":"headless"}]}"#.utf8)))
    expect(MeshAgent.lead(topLevelOnly)?.name == "reviewer", "the top-level lead name is enough")
    let apiLead = MeshAgent.roster(try JSON.parse(Data(#"{"lead":"host","agent_details":[{"agent":"host","port_type":"office"},{"agent":"coder","port_type":"headless"}]}"#.utf8)))
    expect(MeshAgent.lead(apiLead)?.name == "coder", "a flagged non-colleague is skipped; fall back to the first colleague")
}

// MARK: Board

do {
    let board = try JSON.parse(Data(#"""
    {"agents":[
      {"agent":"coder","todo":[],"doing":[{"id":"a1","title":"Fix the timezone bug","description":"Jobs fire late.","created_by":"api","status":"doing","created_ts":"2026-12-23T00:27:14.460Z","started_ts":"2026-12-23T00:29:18.880Z","done_ts":null,"held_ts":null,"priority":"normal"}],
       "hold":[{"id":"a2","title":"Parked","description":"","status":"hold","created_ts":"2026-12-23T00:00:00Z","held_ts":"2026-12-23T00:10:00Z","hold_reason":"Waiting for the key","priority":"low"}],
       "done":[{"id":"a3","title":"Shipped","description":"x","status":"done","created_ts":"2026-12-22T10:00:00Z","done_ts":"2026-12-22T11:00:00Z","notes":["first",{"text":"second"}]}]},
      {"agent":"lead","todo":[{"id":"b1","title":"Plan","description":"y","status":"todo","created_ts":"2026-12-23T00:20:00Z","priority":"high","related":["a1"]},{"title":"no id"}],"doing":[],"hold":[],"done":[]}]}
    """#.utf8))
    let tickets = MeshBoard.tickets(board)
    expect(tickets.count == 4, "four valid tickets, the one without an id is skipped: \(tickets.count)")
    expect(tickets.first { $0.id == "a1" }?.lane == .doing && tickets.first { $0.id == "a1" }?.agent == "coder", "lane and owner")
    expect(tickets.first { $0.id == "a2" }?.holdReason == "Waiting for the key", "hold reason")
    expect(tickets.first { $0.id == "a3" }?.notes == ["first", "second"], "notes in both forms")
    expect(tickets.first { $0.id == "b1" }?.related == ["a1"] && tickets.first { $0.id == "b1" }?.priority == "high", "related and priority")
    expect(tickets.first { $0.id == "a1" }?.laneDate == Dates.parse("2026-12-23T00:29:18.880Z"), "doing uses the start time")
    let single = MeshBoard.tickets(try JSON.parse(Data(#"{"agent":"x","todo":[{"id":"c","title":"t"}],"doing":[],"hold":[],"done":[]}"#.utf8)))
    expect(single.count == 1 && single[0].lane == .todo, "one agent's board has the same shape")
}

// MARK: Office conversations

do {
    func msg(_ stream: String, _ source: String, _ destination: String, _ ts: String, _ text: String, cursor: String) throws -> MeshMessage? {
        MeshMessage(try JSON.parse(Data(#"{"cursor":"\#(cursor)","ts":"\#(ts)","stream_id":"\#(stream)","source":"\#(source)","destination":"\#(destination)","text":"\#(text)"}"#.utf8)))
    }
    let all = try [
        msg("s1", "api", "lead", "2026-12-23T10:00:00Z", "plan it", cursor: "1-0"),
        msg("s2", "lead", "api", "2026-12-23T10:01:00Z", "planned", cursor: "2-0"),
        msg("s3", "lead", "coder", "2026-12-23T10:02:00Z", "fix the Bug", cursor: "3-0"),
        msg("s3", "lead", "reviewer", "2026-12-23T10:02:00Z", "fix the Bug", cursor: "4-0"),
        msg("s4", "coder", "lead", "2026-12-23T10:03:00Z", "done", cursor: "5-0"),
    ].compactMap { $0 }
    expect(all.count == 5, "five messages parse")
    expect(Set(all.map(\.id)).count == 5, "a broadcast keeps one identity per recipient")
    let threads = MeshThreads.group(all)
    expect(threads.count == 3, "three participant pairs: \(threads.count)")
    expect(threads.first?.participants == ["coder", "lead"], "newest conversation first")
    expect(threads.first { $0.participants == ["api", "lead"] }?.messages.map(\.text) == ["plan it", "planned"], "both directions in one thread, oldest first")
    expect(threads.first { $0.participants == ["api", "lead"] }?.title == "You ↔ lead", "operator participant reads as You")
    expect(MeshThreads.group(all, matching: "bug").count == 2, "search matches message text, any case")
    expect(MeshThreads.group(all, matching: "reviewer").count == 1, "search matches a participant")
    let merged = MeshFeedWindow.merge(Array(all.prefix(3)), Array(all.suffix(3)))
    expect(merged.count == 5 && merged.map(\.cursor) == ["1-0", "2-0", "3-0", "4-0", "5-0"], "merge skips what is held, keeps order")
    let many = try (0..<1200).compactMap { try msg("m\($0)", "a", "b", "2026-12-23T10:00:00Z", "x", cursor: "\($0)-0") }
    let capped = MeshFeedWindow.merge([], many)
    expect(capped.count == MeshFeedWindow.retained && capped.last?.streamID == "m1199" && capped.first?.streamID == "m200", "merge keeps the newest 1000")
    expect(MeshMessage(try JSON.parse(Data(#"{"cursor":"1","source":"a"}"#.utf8))) == nil, "a record without a stream id is skipped")
}

// MARK: Device capabilities

do {
    let device = try JSON.parse(Data(#"{"backend":"mesh","api_version":"2.0","office":"o","caller":{"role":"device","participant":null,"kinds":["Message"]},"grants":{"office_grants":["overview","board_read","alerts"]}}"#.utf8))
    let caps = MeshCapabilities.parse(device)
    expect(caps?.isDevice == true && caps?.allows("board_read") == true && caps?.allows("messages_feed") == false, "device grants gate features")
    expect(caps?.allows("agents_admin") == false, "a device is never offered admin")
    let operatorCaps = MeshCapabilities.parse(try JSON.parse(Data(#"{"backend":"mesh","api_version":"2.0","office":"o","caller":{"role":"operator"},"grants":{"office_grants":["board_read","agents_admin"]}}"#.utf8)))
    expect(operatorCaps?.isDevice == false && operatorCaps?.allows("agents_admin") == true, "operator role")
    let bare = MeshCapabilities.parse(try JSON.parse(Data(#"{"backend":"mesh","api_version":"2.0"}"#.utf8)))
    expect(bare?.allows("alerts") == true && bare?.role == "operator", "no grants in the answer hides nothing")
    expect(MeshCapabilities.parse(try JSON.parse(Data(#"{"backend":"agent"}"#.utf8))) == nil, "not an office")
    let who = MeshIdentity.parse(try JSON.parse(Data(#"{"kind":"device","device_id":"0123456789abcdef","device_name":"Halil's iPhone"}"#.utf8)))
    expect(who.deviceName == "Halil's iPhone" && who.kind == "device", "whoami device identity")
    expect(ConnectionState.revoked.title == "This device was revoked", "revoked text")
}

// MARK: Office alerts

do {
    func alert(_ text: String, source: String = "events") throws -> MeshAlert? { MeshAlert(try JSON.parse(Data(text.utf8)), source: source) }
    let blocked = try alert(#"{"v":1,"ts":"2026-12-23T00:10:00.000Z","kind":"blocked","agent":"coder","since":"2026-12-23T00:05:00.000Z","stream_id":"1766448300000-0","unconsumed_s":300,"writer":"watchdog","alert_id":"a1b2c3d4e5f60718293a4b5c6d7e8f90","cursor":"1766448600000-0"}"#)
    expect(blocked?.id == "a1b2c3d4e5f60718293a4b5c6d7e8f90" && blocked?.subject == "coder", "blocked alert, keyed by alert_id")
    expect(blocked?.sentence() == "message waiting 5 min", "blocked sentence: \(blocked?.sentence() ?? "")")
    let stalled = try alert(#"{"v":1,"ts":"2026-12-23T00:15:00.000Z","kind":"stalled","agent":"coder","ticket":"Implement parser","doing_age_s":1800,"no_activity_s":900,"no_output_s":900,"unchecked":[],"blocked":{"since":"2026-12-23T00:05:00.000Z","stream_id":"x","unconsumed_s":600},"last_activity_kind":"tool","last_activity_tool":"Bash","writer":"watchdog","alert_id":"b2c3d4e5f60718293a4b5c6d7e8f90a1","cursor":"1766448900000-0"}"#)
    expect(stalled?.sentence() == "ticket Implement parser has had no activity for 15 min (last tool: Bash); a message has waited 10 min", "stalled sentence: \(stalled?.sentence() ?? "")")
    let idle = try alert(#"{"kind":"stalled","agent":"a","ticket":"T","doing_age_s":5400,"no_activity_s":null,"alert_id":"x1"}"#)
    expect(idle?.sentence() == "ticket T has been in progress for 1 h 30 min", "stalled without activity data: \(idle?.sentence() ?? "")")
    let expiring = try alert(#"{"v":1,"ts":"2026-12-23T00:20:00.000Z","kind":"credential","account":"default","cli":"claude","status":"expiring","expires_ts":"2026-12-23T01:00:00.000Z","writer":"watchdog","alert_id":"c3","cursor":"9-0"}"#)
    expect(expiring?.agent == nil && expiring?.subject == "claude/default", "a credential alert is about an account, not an agent")
    expect(expiring?.sentence(timeZone: TimeZone(identifier: "UTC")!) == "Credential claude/default expiring at 01:00", "credential sentence: \(expiring?.sentence(timeZone: TimeZone(identifier: "UTC")!) ?? "")")
    let back = try alert(#"{"kind":"credential","account":"default","cli":"claude","status":"present","alert_id":"c4"}"#)
    expect(back?.sentence() == "Credential claude/default present again", "recovery follow-up")
    let old = try alert(#"{"kind":"blocked","agent":"x","unconsumed_s":30,"cursor":"7-0"}"#, source: "alerts")
    expect(old?.id == "alerts|7-0" && old?.sentence() == "message waiting 30 s", "a legacy alert is keyed by stream and cursor")
    expect(try alert(#"{"kind":"stalled"}"#) == nil, "no id and no cursor is skipped")
    expect(MeshAlert.duration(89) == "89 s" && MeshAlert.duration(90) == "2 min" && MeshAlert.duration(3600) == "1 h", "durations")
}

// MARK: Connection rows

expect(CertificatePin.short(String(repeating: "ab", count: 32)) == "abababab…abab", "short fingerprint")
expect(CertificatePin.short("not a pin") == "not a pin", "unreadable pin passes through")

// MARK: Pairing (pure)

do {
    let pin = String(repeating: "ab", count: 32)
    let good = #"{"v":1,"url":"https://agent.lan:8765","cert_sha256":"\#(pin)","code":"ABCD2345EF"}"#
    let invite = try? Pairing.parseQR(good)
    expect(invite?.server.absoluteString == "https://agent.lan:8765" && invite?.pin == pin && invite?.code == "ABCD2345EF", "QR parses")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "ABCD2345EF", with: "abcd2-345ef")))?.code == "ABCD2345EF", "code is case and hyphen tolerant")
    expect((try? Pairing.parseQR(#"{"v":1,"url":"https://a.lan","cert_sha256":"\#(pin)","code":"ABCD2345EF","extra":[1,2]}"#)) != nil, "unknown keys are ignored")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: #""v":1"#, with: #""v":2"#))) == nil, "version 2 refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: #""v":1"#, with: #""v":1.0"#))) == nil, "non-integer version refused")
    expect((try? Pairing.parseQR(good.dropLast() + #","code":"ZZZZZ22222"}"#)) == nil, "duplicate keys refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "\"code\":\"ABCD2345EF\"", with: "\"code\":\"ABCD2345E\""))) == nil, "short code refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "ABCD2345EF", with: "ABCD2345IO"))) == nil, "characters outside the alphabet refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "https://agent.lan:8765", with: "http://agent.lan:8765"))) == nil, "http refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "https://agent.lan:8765", with: "https://agent.lan:8765/x"))) == nil, "path refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "https://agent.lan:8765", with: "https://u:p@agent.lan"))) == nil, "userinfo refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: "https://agent.lan:8765", with: "https://agent.lan:8765?a=1"))) == nil, "query refused")
    expect((try? Pairing.parseQR(good.replacingOccurrences(of: pin, with: "abc"))) == nil, "bad pin refused")
    expect((try? Pairing.parseQR("not json")) == nil && (try? Pairing.parseQR("{}")) == nil, "garbage refused")
    expect(PairingCode.normalize("abcde-23456") == "ABCDE23456" && PairingCode.normalize("ABCDE 23456") == "ABCDE23456", "code spellings")
    expect(PairingCode.normalize("ABCDE2345") == nil && PairingCode.normalize("ABCDE234567") == nil, "code length")
    expect(Pairing.validName("Halil-iPhone") && !Pairing.validName(" lead") && !Pairing.validName("trail ") && !Pairing.validName("") && !Pairing.validName(String(repeating: "x", count: 65)) && !Pairing.validName("café"), "device name rules")
    expect(Pairing.sanitizedName("Halil’s iPhone 📱", fallback: "H-UI iPhone") == "Halils iPhone", "curly quote and emoji dropped: \(Pairing.sanitizedName("Halil’s iPhone 📱", fallback: "x"))")
    expect(Pairing.sanitizedName("📱", fallback: "H-UI iPhone") == "H-UI iPhone", "fallback when nothing printable is left")
    expect(PairingError.failure(code: "code_spent", status: 410).message.contains("already used"), "fixed texts for errors")
}

// MARK: Pairing against the fixture (only when H_UI_PAIR_QR is set; see Tests/pairing.sh)

if let qr = ProcessInfo.processInfo.environment["H_UI_PAIR_QR"] {
    let scenario = ProcessInfo.processInfo.environment["H_UI_PAIR_SCENARIO"] ?? "ok"
    do {
        let invite = try Pairing.parseQR(qr)
        func attempt(_ candidate: PairingInvite) async -> Result<PairingResult, PairingError> {
            do { return .success(try await Pairing.pair(candidate, deviceName: "Selftest-Mac")) }
            catch let failure as PairingError { return .failure(failure) }
            catch { return .failure(.invalidResponse) }
        }
        switch scenario {
        case "ok":
            let wrongPin = PairingInvite(server: invite.server, pin: String(repeating: "0", count: 64), code: invite.code)
            if case .failure(let error) = await attempt(wrongPin) { expect(error == .pinMismatch, "wrong pin is a hard failure: \(error)") } else { expect(false, "wrong pin must fail") }
            let wrongCode = PairingInvite(server: invite.server, pin: invite.pin, code: "ZZZZZ22222")
            if case .failure(let error) = await attempt(wrongCode) { expect(error == .failure(code: "invalid_code", status: 401), "wrong code is 401: \(error)") } else { expect(false, "wrong code must fail") }
            switch await attempt(invite) {
            case .success(let result):
                expect(result.token.count >= 32 && result.deviceID.count == 16 && result.name == "Selftest-Mac", "pairing returns token, device id and name (the pin check came first, so the code was still valid)")
                // The token works on the paired origin with the pin, and not without it.
                func status(pin: String?, token: String) async -> Int? {
                    let guardian = SessionGuard(pin: pin)
                    let session = URLSession(configuration: .ephemeral, delegate: guardian, delegateQueue: nil)
                    defer { session.invalidateAndCancel() }
                    var request = URLRequest(url: invite.server.appendingPathComponent("api/v1/capabilities"))
                    request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
                    return (try? await session.data(for: request)).flatMap { ($0.1 as? HTTPURLResponse)?.statusCode }
                }
                expect(await status(pin: invite.pin, token: result.token) == 200, "the new token opens the API over the pinned connection")
                expect(await status(pin: String(repeating: "1", count: 64), token: result.token) == nil, "a changed pin fails the connection, whatever the token")
                expect(await status(pin: invite.pin, token: "wrong") == 401, "a wrong token is 401")
            case .failure(let error):
                expect(false, "pairing failed: \(error)")
            }
            if case .failure(let error) = await attempt(invite) { expect(error == .failure(code: "code_spent", status: 410), "a used code is 410: \(error)") } else { expect(false, "reuse must fail") }
        case "mesh":
            // The same pairing, against an h-mesh office: the paired token is a least-privilege device token.
            switch await attempt(invite) {
            case .success(let result):
                do {
                    let probe = try await BackendProbe.make(server: invite.server, token: result.token, pin: invite.pin)
                    expect(probe.office?.name == "fixture/office" && probe.client != nil, "a paired token opens the office (backend mesh, unprefixed routes)")
                    expect(probe.capabilities?.isDevice == true && probe.capabilities?.role == "device", "the caller is a device")
                    expect(probe.identity?.deviceName == "Selftest-Mac" && probe.identity?.deviceID == result.deviceID, "whoami gives the device name and id")
                    let caps = probe.capabilities
                    expect(caps?.allows("board_read") == true && caps?.allows("alerts") == true, "granted features are offered")
                    expect(caps?.allows("agents_admin") == false && caps?.allows("offices") == false && caps?.allows("coops") == false && caps?.allows("memory") == false, "admin is not offered")
                    // The host revokes the device: the token is 401 from the next request on.
                    var revoke = URLRequest(url: invite.server.appendingPathComponent("__revoke")); revoke.httpMethod = "POST"
                    let session = URLSession(configuration: .ephemeral, delegate: SessionGuard(pin: invite.pin), delegateQueue: nil)
                    _ = try? await session.data(for: revoke)
                    session.invalidateAndCancel()
                    do { _ = try await probe.client?.json("GET", "/agents"); expect(false, "a revoked token must be refused") }
                    catch let error as ControllerError { expect(error.status == 401, "a revoked device gets 401: \(String(describing: error.status))") }
                } catch {
                    expect(false, "office probe with a device token failed: \(error)")
                }
            case .failure(let error):
                expect(false, "mesh pairing failed: \(error)")
            }
        case "expired", "used":
            if case .failure(let error) = await attempt(invite) { expect(error == .failure(code: "code_spent", status: 410), "\(scenario) code is 410: \(error)") } else { expect(false, "\(scenario) must fail") }
        case "throttled":
            if case .failure(let error) = await attempt(invite) { expect(error == .failure(code: "pairing_throttled", status: 429), "throttled is 429: \(error)") } else { expect(false, "throttled must fail") }
        default:
            expect(false, "unknown scenario")
        }
    } catch {
        expect(false, "pairing fixture scenario threw \(error)")
    }
}

print("\(checks) checks, \(failures) failed")
exit(failures == 0 ? 0 : 1)
