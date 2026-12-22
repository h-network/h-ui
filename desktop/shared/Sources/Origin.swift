import Foundation

enum SetupError: Error, Equatable {
    case invalidServer(String)
    case invalidToken(String)

    var message: String {
        switch self {
        case .invalidServer(let text), .invalidToken(let text): return text
        }
    }
}

/// Parses and normalises the h-agent address the operator types.
enum ServerURL {
    static func isLoopback(_ host: String) -> Bool { host == "127.0.0.1" || host == "localhost" }

    /// Returns the bare origin (`https://host[:port]`). https only; plain http is
    /// accepted for loopback so a local agent can be tried without TLS.
    static func parse(_ raw: String) throws -> URL {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { throw SetupError.invalidServer("Enter the server address.") }
        if !text.contains("://") { text = "https://" + text }
        guard var parts = URLComponents(string: text),
              let scheme = parts.scheme?.lowercased(),
              let host = parts.host?.lowercased(), !host.isEmpty,
              host.unicodeScalars.allSatisfy({ $0.isASCII }) else {
            throw SetupError.invalidServer("That is not a valid server address.")
        }
        guard scheme == "https" || (scheme == "http" && isLoopback(host)) else {
            throw SetupError.invalidServer("Use an https:// address. Plain http is only allowed for loopback.")
        }
        guard parts.user == nil, parts.password == nil else {
            throw SetupError.invalidServer("The address must not contain a user name or password.")
        }
        guard parts.query == nil, parts.fragment == nil, parts.path.isEmpty || parts.path == "/" else {
            throw SetupError.invalidServer("Enter only the server address, without a path or query.")
        }
        if let port = parts.port, !(1...65535).contains(port) {
            throw SetupError.invalidServer("The port must be between 1 and 65535.")
        }
        let isDefault = (scheme == "https" && parts.port == 443) || (scheme == "http" && parts.port == 80)
        parts.scheme = scheme
        parts.host = host
        parts.path = ""
        parts.port = isDefault ? nil : parts.port
        guard let url = parts.url else { throw SetupError.invalidServer("That is not a valid server address.") }
        return url
    }

    static func validateToken(_ token: String) throws -> String {
        let trimmed = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard fullMatch("[!-~]+", trimmed) else {
            throw SetupError.invalidToken("The token must be visible ASCII without spaces.")
        }
        return trimmed
    }
}

/// The webview may load only the app's own scheme. The network is reached
/// only by the native gateway.
enum AppOrigin {
    static let scheme = "hui"
    static let host = "app"
    static let prefix = "hui://app/"

    static func allows(_ url: URL) -> Bool {
        url.absoluteString.lowercased().hasPrefix(prefix)
    }

    static func entryURL(launchToken: String) -> URL {
        URL(string: "\(prefix)#launch=\(launchToken)")!
    }

    /// WebKit content rules: block every http(s) load. Second line of defence
    /// behind the navigation delegate and the page's own CSP.
    static let contentRules = """
    [{"trigger":{"url-filter":".*"},"action":{"type":"block"}},\
    {"trigger":{"url-filter":"^hui://app/"},"action":{"type":"ignore-previous-rules"}}]
    """
}

enum ExternalLink {
    /// Links that leave the app go to the default browser or mail client.
    static func opensExternally(_ url: URL) -> Bool {
        guard let scheme = url.scheme?.lowercased() else { return false }
        return ["http", "https", "mailto"].contains(scheme)
    }
}
