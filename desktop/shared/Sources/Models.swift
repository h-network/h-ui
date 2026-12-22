import Foundation

/// Only locally defined messages are suitable for display.
struct ControllerError: Error {
    let code: String
    let message: String
    let status: Int?

    init(_ code: String, _ message: String, status: Int? = nil) {
        self.code = code
        self.message = message
        self.status = status
    }
}

struct AccountInfo { let name: String; let state: String }

struct ProfileInfo { let name: String; let local: Bool; let historyTurns: Int? }

struct ProviderInfo {
    let name: String
    let installed: Bool
    let available: Bool
    let reason: String?
    let streaming: String
    let efforts: [String]
    let modelFixed: String?
    /// nil means any model is allowed; an empty list means none can be chosen.
    let modelAllowed: [String]?
    let modelPreferences: [String]
    let accounts: [AccountInfo]
    let profiles: [ProfileInfo]

    var json: JSON {
        var safeReason: String?
        if let reason {
            safeReason = reason.range(of: "^[a-zA-Z0-9_-]{1,80}$", options: .regularExpression) != nil ? reason : "unavailable"
        }
        return [
            "name": .string(name), "installed": .bool(installed), "available": .bool(available),
            "reason": .optional(safeReason), "streaming": .string(streaming), "efforts": .strings(efforts),
            "model_fixed": .optional(modelFixed),
            "model_allowed": modelAllowed.map(JSON.strings) ?? .null,
            "model_preferences": .strings(modelPreferences),
            "accounts": .array(accounts.map { ["name": .string($0.name), "state": .string($0.state)] }),
            "profiles": .array(profiles.map {
                ["name": .string($0.name), "local": .bool($0.local), "history_turns": .optional($0.historyTurns)]
            }),
        ]
    }
}

struct HostSettings {
    var skipPermissions = false
    var mcpInjection = false
    var capture = false
    var idleCompaction = false
    var claudeTools: [String]?
    var localEndpoint = false
    var startupProfile = ""
    var managementGroups: [String] = []

    var json: JSON {
        [
            "skip_permissions": .bool(skipPermissions), "mcp_injection": .bool(mcpInjection),
            "capture": .bool(capture), "idle_compaction": .bool(idleCompaction),
            "claude_tools": claudeTools.map(JSON.strings) ?? .null,
            "local_endpoint": .bool(localEndpoint), "startup_profile": .string(startupProfile),
            "management_groups": .strings(managementGroups),
        ]
    }
}

struct HistoryLimits {
    let turnsDefault: Int
    let turnsMax: Int
    let budgetBytesDefault: Int
    let budgetBytesMax: Int
    let ageSecondsDefault: Int?
    let ageSecondsMax: Int

    var json: JSON {
        [
            "turns_default": .int(turnsDefault), "turns_max": .int(turnsMax),
            "budget_bytes_default": .int(budgetBytesDefault), "budget_bytes_max": .int(budgetBytesMax),
            "age_seconds_default": .optional(ageSecondsDefault), "age_seconds_max": .int(ageSecondsMax),
        ]
    }
}

struct Tuning: Equatable {
    var model: String?
    var effort: String?
    var historyTurns: Int?
    var historyBudgetBytes: Int?
    var historyAge: String?

    var json: JSON {
        [
            "model": .optional(model), "effort": .optional(effort),
            "history_turns": .optional(historyTurns), "history_budget_bytes": .optional(historyBudgetBytes),
            "history_age": .optional(historyAge),
        ]
    }

    /// Request fields that are set, in the backend's order.
    var requestPairs: [(String, JSON)] {
        var pairs = [(String, JSON)]()
        if let model { pairs.append(("model", .string(model))) }
        if let effort { pairs.append(("effort", .string(effort))) }
        if let historyTurns { pairs.append(("history_turns", .int(historyTurns))) }
        if let historyBudgetBytes { pairs.append(("history_budget_bytes", .int(historyBudgetBytes))) }
        if let historyAge { pairs.append(("history_age", .string(historyAge))) }
        return pairs
    }
}

struct ChatSnapshot {
    let revision: Int
    let startupSession: String
    let defaultProvider: String
    let providers: [ProviderInfo]
    let settings: HostSettings
    let historyLimits: HistoryLimits
    let selectedProvider: String?
    let tuning: Tuning
    let activityEnabled: Bool
    let activeTurnID: String?
    let effectiveActions: Set<String>

    var json: JSON {
        [
            "revision": .int(revision), "startup_session": .string(startupSession),
            "default_provider": .string(defaultProvider),
            "providers": .array(providers.map(\.json)), "settings": settings.json,
            "history_limits": historyLimits.json, "selected_provider": .optional(selectedProvider),
            "tuning": tuning.json, "activity_enabled": .bool(activityEnabled),
            "active_turn_id": .optional(activeTurnID),
            "effective_actions": .strings(effectiveActions.sorted()),
        ]
    }
}

struct Exchange { let runID: String; let prompt: String; let response: String; let completedAt: String }

struct HistoryPage {
    let exchanges: [Exchange]
    let hasMore: Bool
    let nextCursor: String?

    /// What the webview receives: no run ids.
    var json: JSON {
        [
            "exchanges": .array(exchanges.map {
                ["prompt": .string($0.prompt), "response": .string($0.response), "completed_at": .string($0.completedAt)]
            }),
            "has_more": .bool(hasMore), "next_cursor": .optional(nextCursor),
        ]
    }
}

struct RunUsage {
    let provider: String
    let counters: [(String, JSON)]
    let usageIsIncomplete: Bool
    let model: String?
    let durationMS: Int?
    let historyTurnsIncluded: Int?
    let historyTruncated: Bool?
}

struct UsageSnapshot {
    let lastRun: RunUsage?
    let totals: [(String, [(String, JSON)])]

    var json: JSON {
        let last: JSON = lastRun.map { run in
            [
                "provider": .string(run.provider), "counters": .object(run.counters),
                "usage_is_incomplete": .bool(run.usageIsIncomplete), "model": .optional(run.model),
                "duration_ms": .optional(run.durationMS), "history_turns_included": .optional(run.historyTurnsIncluded),
                "history_truncated": run.historyTruncated.map(JSON.bool) ?? .null,
            ]
        } ?? .null
        return ["last_run": last, "session_totals_by_provider": .object(totals.map { ($0.0, .object($0.1)) })]
    }
}

struct StatusCheckResult {
    var outcome: String
    var finalText: String?
    var errorCode: String?
    var errorMessage: String?
    var storageFailed = false

    init(_ outcome: String, finalText: String? = nil, errorCode: String? = nil,
         errorMessage: String? = nil, storageFailed: Bool = false) {
        self.outcome = outcome
        self.finalText = finalText
        self.errorCode = errorCode
        self.errorMessage = errorMessage
        self.storageFailed = storageFailed
    }

    var pairs: [(String, JSON)] {
        [("outcome", .string(outcome)), ("final_text", .optional(finalText)), ("error_code", .optional(errorCode)),
         ("error_message", .optional(errorMessage)), ("storage_failed", .bool(storageFailed))]
    }
}

/// Events the controller emits. `name` is the SSE event name the web app binds.
enum UiEvent {
    case stateChanged(ChatSnapshot)
    case turnStarted(turn: String, provider: String, cancellable: Bool)
    case turnAccepted(turn: String)
    case turnBusy(turn: String)
    case turnRejected(turn: String, reason: String, message: String)
    case turnStopping(turn: String)
    case turnProgress(turn: String, kind: String, callID: String?, name: String?, state: String?, outcome: String?)
    case turnTextDelta(turn: String, segment: String, delta: String)
    case turnTextReplace(turn: String, segment: String, text: String)
    case turnTerminal(turn: String, result: StatusCheckResult, canCheckStatus: Bool)

    var name: String {
        switch self {
        case .stateChanged: return "StateChanged"
        case .turnStarted: return "TurnStarted"
        case .turnAccepted: return "TurnAccepted"
        case .turnBusy: return "TurnBusy"
        case .turnRejected: return "TurnRejected"
        case .turnStopping: return "TurnStopping"
        case .turnProgress: return "TurnProgress"
        case .turnTextDelta: return "TurnTextDelta"
        case .turnTextReplace: return "TurnTextReplace"
        case .turnTerminal: return "TurnTerminal"
        }
    }

    var turnID: String? {
        switch self {
        case .stateChanged: return nil
        case .turnStarted(let turn, _, _), .turnAccepted(let turn), .turnBusy(let turn), .turnRejected(let turn, _, _),
             .turnStopping(let turn), .turnProgress(let turn, _, _, _, _, _), .turnTextDelta(let turn, _, _),
             .turnTextReplace(let turn, _, _), .turnTerminal(let turn, _, _):
            return turn
        }
    }

    /// Pairs for the SSE payload. Chat and run ids never leave the gateway.
    var pairs: [(String, JSON)] {
        switch self {
        case .stateChanged(let snapshot):
            return [("snapshot", snapshot.json)]
        case .turnStarted(let turn, let provider, let cancellable):
            return [("turn_id", .string(turn)), ("provider", .string(provider)), ("cancellable", .bool(cancellable))]
        case .turnAccepted(let turn), .turnBusy(let turn), .turnStopping(let turn):
            return [("turn_id", .string(turn))]
        case .turnRejected(let turn, let reason, let message):
            return [("turn_id", .string(turn)), ("reason_code", .string(reason)), ("message", .string(message))]
        case .turnProgress(let turn, let kind, let callID, let name, let state, let outcome):
            return [("turn_id", .string(turn)), ("kind", .string(kind)), ("call_id", .optional(callID)),
                    ("name", .optional(name)), ("state", .optional(state)), ("outcome", .optional(outcome))]
        case .turnTextDelta(let turn, let segment, let delta):
            return [("turn_id", .string(turn)), ("segment_id", .string(segment)), ("delta", .string(delta))]
        case .turnTextReplace(let turn, let segment, let text):
            return [("turn_id", .string(turn)), ("segment_id", .string(segment)), ("text", .string(text))]
        case .turnTerminal(let turn, let result, let canCheck):
            return [("turn_id", .string(turn))] + result.pairs + [("can_check_status", .bool(canCheck))]
        }
    }
}
