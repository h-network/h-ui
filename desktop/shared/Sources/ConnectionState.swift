import Foundation

/// What the wrapper tells the operator. Text is fixed; nothing from the
/// server or from errors is displayed raw. Busy and uncertain runs are shown
/// by the web app itself from the gateway's events.
enum ConnectionState: Equatable {
    case needsSetup
    case connecting(host: String)
    case connected
    case unreachable
    case untrustedCertificate
    case unauthorised
    case incompatible
    case failed

    var title: String {
        switch self {
        case .needsSetup: return "Connect to an h-agent"
        case .connecting(let host): return "Connecting to \(host)…"
        case .connected: return "Connected"
        case .unreachable: return "Server unreachable"
        case .untrustedCertificate: return "Certificate not trusted"
        case .unauthorised: return "Token refused"
        case .incompatible: return "Not a compatible h-agent"
        case .failed: return "Something went wrong"
        }
    }

    var detail: String {
        switch self {
        case .needsSetup:
            return "Enter the server address and the access token of your h-agent."
        case .connecting, .connected:
            return ""
        case .unreachable:
            return "The server did not answer. Check the address and your network, then retry."
        case .untrustedCertificate:
            return "The server's TLS certificate was refused. The app does not bypass this. Check the address or ask the operator to fix the certificate."
        case .unauthorised:
            return "The server refused the token. Edit the connection and enter a current token."
        case .incompatible:
            return "The server answered, but not like a supported h-agent single-serve API."
        case .failed:
            return "The connection could not be started. Retry or edit the connection."
        }
    }

    /// Why starting the gateway failed.
    static func from(_ error: Error) -> ConnectionState {
        guard let failure = error as? ControllerError else { return .failed }
        switch (failure.code, failure.status) {
        case ("tls", _): return .untrustedCertificate
        case ("transport", _): return .unreachable
        case (_, 401?), (_, 403?): return .unauthorised
        case ("invalid_response", _): return .incompatible
        default: return .failed
        }
    }
}
