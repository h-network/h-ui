import Foundation

/// Fixed local API error. Request bodies and backend exceptions never escape.
struct Problem: Error {
    let status: Int
    let code: String
    let message: String
    let extra: [(String, JSON)]

    init(_ status: Int = 400, _ code: String = "invalid_request", _ message: String = "Invalid request.",
         extra: [(String, JSON)] = []) {
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra
    }

    var body: JSON {
        ["error": .object([("code", .string(code)), ("message", .string(message))] + extra)]
    }

    /// Controller failures as the status codes the web app already handles.
    static func translate(_ error: ControllerError) -> Problem {
        if error.status == 401 || error.status == 403 { return Problem(502, "backend_access", "Backend access denied.") }
        if error.code == "invalid_response" { return Problem(503, "unavailable", "Backend response unavailable.") }
        if error.code == "state_failed" || error.code == "closed" {
            return Problem(503, "state_failed", "Private state is unavailable.")
        }
        if [400, 409, 413, 422].contains(error.status ?? 0) || error.code.hasPrefix("invalid_")
            || error.code == "stale" || error.code == "busy" {
            var status = [409, 413].contains(error.status ?? 0) ? error.status! : 400
            if error.code == "stale" || error.code == "busy" { status = 409 }
            return Problem(status, error.code, error.message)
        }
        return Problem(503, "unavailable", "Backend request unavailable.")
    }
}

func require(_ condition: Bool) throws {
    if !condition { throw Problem() }
}
