import Foundation

/// Pairing v1: a device trades a short-lived code for its own bearer token. See docs/pairing.md in h-agent.
struct PairingInvite: Equatable {
    let server: URL
    let pin: String
    let code: String
}

struct PairingResult {
    let deviceID: String
    let name: String
    let token: String
}

enum PairingCode {
    static let alphabet = Set("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")

    /// Ten characters from the code alphabet. Case and one middle hyphen or spaces are forgiven.
    static func normalize(_ text: String) -> String? {
        let cleaned = text.uppercased().filter { $0 != "-" && !$0.isWhitespace }
        guard cleaned.count == 10, cleaned.allSatisfy({ alphabet.contains($0) }) else { return nil }
        return cleaned
    }
}

enum PairingError: Error, Equatable {
    case invalidQR(String)
    case invalidName
    case failure(code: String, status: Int?)
    case pinMismatch
    case unreachable
    case certificate
    case invalidResponse

    /// Fixed text for each outcome. Nothing the server sends is shown.
    var message: String {
        switch self {
        case .invalidQR(let why): return why
        case .invalidName: return "The device name must be 1 to 64 printable characters."
        case .pinMismatch: return "The server's certificate does not match the pinned fingerprint. Nothing was sent."
        case .unreachable: return "The server did not answer. Check the address and your network."
        case .certificate: return "The server's certificate was refused."
        case .invalidResponse: return "The server answered, but not like a pairing endpoint."
        case .failure(let code, _):
            switch code {
            case "invalid_code": return "That code is not right. Check it and try again."
            case "code_spent": return "That code was already used or has expired. Ask for a new one on the host."
            case "pairing_throttled": return "Too many wrong codes. Wait a minute, then get a fresh code on the host."
            case "pairing_unavailable": return "The host cannot store the pairing. Ask the operator to check the service."
            case "invalid_request": return "The host refused the request. Check the code and the device name."
            default: return "Pairing failed."
            }
        }
    }
}

enum Pairing {
    /// Reads the QR JSON. Strict: integer version 1, all four fields, no duplicate keys; unknown keys are ignored.
    static func parseQR(_ text: String) throws -> PairingInvite {
        let bad = { PairingError.invalidQR("That is not a pairing code from your agent.") }
        guard let data = text.trimmingCharacters(in: .whitespacesAndNewlines).data(using: .utf8),
              let json = try? JSON.parse(data, allowFloats: false, rejectDuplicates: true), json.pairs != nil else { throw bad() }
        guard let version = json["v"]?.int else { throw bad() }
        guard version == 1 else { throw PairingError.invalidQR("This pairing code needs a newer app version.") }
        guard let rawURL = json["url"]?.string, let rawPin = json["cert_sha256"]?.string, let rawCode = json["code"]?.string,
              let pin = CertificatePin.normalize(rawPin), let code = PairingCode.normalize(rawCode) else { throw bad() }
        return PairingInvite(server: try origin(rawURL), pin: pin, code: code)
    }

    /// An https origin: a name or IPv4 address, an optional port, nothing else.
    static func origin(_ raw: String) throws -> URL {
        let refused = PairingError.invalidQR("The address must be an https:// origin without a path.")
        let text = raw.trimmingCharacters(in: .whitespaces)
        guard text.lowercased().hasPrefix("https://") else { throw refused }
        let rest = text.dropFirst(8)
        let hostPort = rest.hasSuffix("/") ? rest.dropLast() : rest
        guard !hostPort.isEmpty, !hostPort.contains("/"), !hostPort.contains("?"), !hostPort.contains("#"), !hostPort.contains("@"),
              !hostPort.contains("["), let url = try? ServerURL.parse(text), url.scheme == "https" else { throw refused }
        return url
    }

    /// 1 to 64 printable ASCII characters, no leading or trailing space.
    static func validName(_ name: String) -> Bool {
        guard (1...64).contains(name.count), name == name.trimmingCharacters(in: .whitespaces) else { return false }
        return name.unicodeScalars.allSatisfy { (0x20...0x7e).contains($0.value) }
    }

    /// A device name the host accepts, from whatever the system calls the device.
    static func sanitizedName(_ raw: String, fallback: String) -> String {
        let ascii = String(raw.unicodeScalars.filter { (0x20...0x7e).contains($0.value) }).trimmingCharacters(in: .whitespaces)
        let cut = String(ascii.prefix(64)).trimmingCharacters(in: .whitespaces)
        return validName(cut) ? cut : fallback
    }

    /// Posts the code. The pinned certificate is checked during the TLS handshake, before any
    /// request byte (and so before the code) leaves the device. Redirects are refused. There
    /// is exactly one attempt: a lost reply is never retried.
    static func pair(_ invite: PairingInvite, deviceName: String) async throws -> PairingResult {
        guard validName(deviceName) else { throw PairingError.invalidName }
        let guardian = SessionGuard(pin: invite.pin)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        let session = URLSession(configuration: configuration, delegate: guardian, delegateQueue: nil)
        defer { session.invalidateAndCancel() }

        guard let url = URL(string: invite.server.absoluteString + "/api/v1/pair") else { throw PairingError.invalidResponse }
        var request = URLRequest(url: url, timeoutInterval: 15)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.httpBody = JSON.object([("code", .string(invite.code)), ("name", .string(deviceName))]).serialized()

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            if guardian.pinMismatch { throw PairingError.pinMismatch }
            if let url = error as? URLError {
                switch url.code {
                case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate,
                     .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid: throw PairingError.certificate
                default: break
                }
            }
            throw PairingError.unreachable
        }
        guard let http = response as? HTTPURLResponse, data.count <= 64 * 1024 else { throw PairingError.invalidResponse }
        let body = try? JSON.parse(data)
        guard http.statusCode == 201 else {
            if (300..<400).contains(http.statusCode) { throw PairingError.invalidResponse }
            throw PairingError.failure(code: body?["error"]?["code"]?.string ?? "", status: http.statusCode)
        }
        guard let deviceID = body?["device_id"]?.string, fullMatch("[0-9a-f]{16}", deviceID),
              let name = body?["name"]?.string, validName(name),
              let rawToken = body?["token"]?.string, let token = try? ServerURL.validateToken(rawToken) else {
            throw PairingError.invalidResponse
        }
        return PairingResult(deviceID: deviceID, name: name, token: token)
    }
}
