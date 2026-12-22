import CryptoKit
import Foundation

struct Pending: Equatable {
    let turnID: String
    let provider: String
    var runID: String?
}

/// The only thing remembered across launches. No transcript, no credential,
/// no message text.
struct ClientState {
    var selected: String?
    var revision = 0
    var activity = true
    var tuning = Tuning()
    var recent: [String] = []
    var pending: Pending?

    /// Records an update key. A key seen before is the caller's duplicate test.
    func claim(_ key: String) throws -> ClientState {
        guard fullMatch("[a-zA-Z0-9._:-]{1,128}", key) else {
            throw ControllerError("invalid_key", "Invalid update identifier.")
        }
        var next = self
        next.recent = Array((recent + [key]).suffix(512))
        return next
    }
}

private func stateFailure() -> ControllerError {
    ControllerError("state_failed", "Cannot safely access private client state.")
}

/// One atomic checkpoint file per server and session, mode 0600 in a 0700 folder.
final class StateStore {
    private let url: URL

    init(directory: URL, scope: [String]) throws {
        let digest = SHA256.hash(data: Data(scope.joined(separator: "\n").utf8))
        let name = digest.map { String(format: "%02x", $0) }.joined()
        url = directory.appendingPathComponent(name + ".json")
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            let attributes = try FileManager.default.attributesOfItem(atPath: directory.path)
            guard let mode = attributes[.posixPermissions] as? Int, mode & 0o077 == 0,
                  attributes[.type] as? FileAttributeType == .typeDirectory else { throw stateFailure() }
        } catch {
            throw stateFailure()
        }
    }

    func load(defaultProvider: String?) throws -> ClientState {
        guard FileManager.default.fileExists(atPath: url.path) else { return ClientState(selected: defaultProvider) }
        do {
            let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
            guard attributes[.type] as? FileAttributeType == .typeRegular,
                  let mode = attributes[.posixPermissions] as? Int, mode & 0o077 == 0,
                  let size = attributes[.size] as? Int, size <= 256 * 1024 else { throw stateFailure() }
            let raw = try JSON.parse(try Data(contentsOf: url))
            guard raw["version"]?.int == 1, let revision = raw["revision"]?.int, let activity = raw["activity"]?.bool,
                  let recent = raw["recent"]?.array, recent.count <= 512, let tuning = raw["tuning"],
                  tuning.pairs != nil else { throw stateFailure() }
            let keys = recent.compactMap(\.string)
            guard keys.count == recent.count else { throw stateFailure() }
            var selected: String?
            if let value = raw["selected"], !value.isNull {
                guard let name = value.string else { throw stateFailure() }
                selected = name
            }
            var pending: Pending?
            if let value = raw["pending"], !value.isNull {
                var run: String?
                if let id = value["run_id"], !id.isNull {
                    guard let text = id.string, fullMatch("[0-9a-f]{32}", text) else { throw stateFailure() }
                    run = text
                }
                guard let turn = value["turn_id"]?.string, fullMatch("[0-9a-f]{32}", turn),
                      let provider = value["provider"]?.string else { throw stateFailure() }
                pending = Pending(turnID: turn, provider: provider, runID: run)
            }
            func optionalString(_ key: String) throws -> String? {
                guard let value = tuning[key], !value.isNull else { return nil }
                guard let text = value.string else { throw stateFailure() }
                return text
            }
            func optionalInt(_ key: String) throws -> Int? {
                guard let value = tuning[key], !value.isNull else { return nil }
                guard let number = value.int else { throw stateFailure() }
                return number
            }
            let loaded = Tuning(model: try optionalString("model"), effort: try optionalString("effort"),
                                historyTurns: try optionalInt("history_turns"),
                                historyBudgetBytes: try optionalInt("history_budget_bytes"),
                                historyAge: try optionalString("history_age"))
            return ClientState(selected: selected, revision: revision, activity: activity, tuning: loaded,
                               recent: keys, pending: pending)
        } catch {
            throw stateFailure()
        }
    }

    func save(_ state: ClientState) throws {
        let pending: JSON = state.pending.map {
            ["turn_id": .string($0.turnID), "provider": .string($0.provider), "run_id": .optional($0.runID)]
        } ?? .null
        let document: JSON = [
            "version": 1, "selected": .optional(state.selected), "revision": .int(state.revision),
            "activity": .bool(state.activity), "tuning": state.tuning.json, "recent": .strings(state.recent),
            "pending": pending,
        ]
        do {
            try document.serialized().write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        } catch {
            throw stateFailure()
        }
    }
}
