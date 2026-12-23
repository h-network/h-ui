import Foundation
import Security

/// Server address and token live only in the Keychain. Never in files or
/// UserDefaults.
enum Keychain {
    static let service = "nl.h-network.h-ui"

    private static func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    static func read(_ account: String) -> String? {
        var request = query(account)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    @discardableResult
    static func write(_ account: String, _ value: String) -> Bool {
        SecItemDelete(query(account) as CFDictionary)
        var item = query(account)
        item[kSecValueData as String] = Data(value.utf8)
        item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }

    static func delete(_ account: String) {
        SecItemDelete(query(account) as CFDictionary)
    }
}

/// The one h-agent this app talks to.
struct BackendProfile {
    let server: URL
    let token: String
    /// SHA-256 of the agent's leaf certificate, for a self-signed agent.
    let pin: String?
    /// Supplied by environment for development: never written back.
    let fromEnvironment: Bool
    /// The name this device was given when it paired, if it paired.
    var deviceName: String?
}

enum ProfileStore {
    static let serverAccount = "agent-url"
    static let tokenAccount = "agent-token"
    static let pinAccount = "agent-pin"
    static let deviceAccount = "agent-device"
    static let deviceNameAccount = "agent-device-name"

    /// `H_UI_AGENT_URL`, `H_UI_AGENT_TOKEN` (or `H_UI_AGENT_TOKEN_FILE`) and `H_UI_AGENT_PIN` override the Keychain.
    static func load(environment: [String: String] = ProcessInfo.processInfo.environment) throws -> BackendProfile? {
        if let raw = environment["H_UI_AGENT_URL"], !raw.isEmpty {
            // `H_UI_AGENT_TOKEN_FILE` names a file holding the token, so it never has to appear in an argument list.
            let fromFile = environment["H_UI_AGENT_TOKEN_FILE"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) }
            return BackendProfile(server: try ServerURL.parse(raw),
                                  token: try ServerURL.validateToken(fromFile ?? environment["H_UI_AGENT_TOKEN"] ?? ""),
                                  pin: try ServerURL.validatePin(environment["H_UI_AGENT_PIN"] ?? ""),
                                  fromEnvironment: true)
        }
        importPairingFile()
        guard let raw = Keychain.read(serverAccount), let server = try? ServerURL.parse(raw),
              let token = Keychain.read(tokenAccount), (try? ServerURL.validateToken(token)) != nil else { return nil }
        return BackendProfile(server: server, token: token, pin: Keychain.read(pinAccount).flatMap(CertificatePin.normalize),
                              fromEnvironment: false, deviceName: Keychain.read(deviceNameAccount))
    }

    /// Development and device set-up: a file `h-ui-pairing.json` (`{"url", "token", "pin"}`) in the app's
    /// Documents folder (iOS) or Application Support/H-UI (Mac) is moved into the Keychain and deleted,
    /// so the operator need not type a token. The token is never printed or logged.
    static func importPairingFile() {
        #if os(iOS)
        let place = try? FileManager.default.url(for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: false)
        #else
        let place = try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: false)
            .appendingPathComponent("H-UI", isDirectory: true)
        #endif
        guard let file = place?.appendingPathComponent("h-ui-pairing.json"),
              let data = try? Data(contentsOf: file), let json = try? JSON.parse(data),
              let rawURL = json["url"]?.string, let url = try? ServerURL.parse(rawURL),
              let rawToken = json["token"]?.string, let token = try? ServerURL.validateToken(rawToken) else { return }
        let pin = (json["pin"]?.string).flatMap { try? ServerURL.validatePin($0) } ?? nil
        if save(server: url, token: token, pin: pin) { try? FileManager.default.removeItem(at: file) }
    }

    @discardableResult
    static func save(server: URL, token: String, pin: String? = nil, deviceID: String? = nil, deviceName: String? = nil) -> Bool {
        if let deviceName { Keychain.write(deviceNameAccount, deviceName) } else { Keychain.delete(deviceNameAccount) }
        if let deviceID { Keychain.write(deviceAccount, deviceID) } else { Keychain.delete(deviceAccount) }
        if let pin { Keychain.write(pinAccount, pin) } else { Keychain.delete(pinAccount) }
        return Keychain.write(serverAccount, server.absoluteString) && Keychain.write(tokenAccount, token)
    }

    static func forget() {
        Keychain.delete(tokenAccount)
        Keychain.delete(serverAccount)
        Keychain.delete(pinAccount)
        Keychain.delete(deviceAccount)
        Keychain.delete(deviceNameAccount)
    }

    /// Private checkpoint folder: Application Support/H-UI/state.
    static func stateDirectory() throws -> URL {
        try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
            .appendingPathComponent("H-UI", isDirectory: true)
            .appendingPathComponent("state", isDirectory: true)
    }
}
