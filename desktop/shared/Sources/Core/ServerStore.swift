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
    /// Supplied by environment for development: never written back.
    let fromEnvironment: Bool
}

enum ProfileStore {
    static let serverAccount = "agent-url"
    static let tokenAccount = "agent-token"

    /// `H_UI_AGENT_URL` and `H_UI_AGENT_TOKEN` override the Keychain.
    static func load(environment: [String: String] = ProcessInfo.processInfo.environment) throws -> BackendProfile? {
        if let raw = environment["H_UI_AGENT_URL"], !raw.isEmpty {
            return BackendProfile(server: try ServerURL.parse(raw),
                                  token: try ServerURL.validateToken(environment["H_UI_AGENT_TOKEN"] ?? ""),
                                  fromEnvironment: true)
        }
        guard let raw = Keychain.read(serverAccount), let server = try? ServerURL.parse(raw),
              let token = Keychain.read(tokenAccount), (try? ServerURL.validateToken(token)) != nil else { return nil }
        return BackendProfile(server: server, token: token, fromEnvironment: false)
    }

    @discardableResult
    static func save(server: URL, token: String) -> Bool {
        Keychain.write(serverAccount, server.absoluteString) && Keychain.write(tokenAccount, token)
    }

    static func forget() {
        Keychain.delete(tokenAccount)
        Keychain.delete(serverAccount)
    }

    /// Private checkpoint folder: Application Support/H-UI/state.
    static func stateDirectory() throws -> URL {
        try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
            .appendingPathComponent("H-UI", isDirectory: true)
            .appendingPathComponent("state", isDirectory: true)
    }
}
