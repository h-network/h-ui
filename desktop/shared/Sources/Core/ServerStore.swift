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

/// One saved h-agent. The index (id, name, address) is not secret; the token
/// has its own Keychain item named by `tokenAccount`.
struct Connection: Identifiable, Equatable {
    let id: String
    var name: String
    var server: URL

    var tokenAccount: String { "token.\(id)" }

    var json: JSON { ["id": .string(id), "name": .string(name), "url": .string(server.absoluteString)] }
}

/// A connection with its token in hand.
struct BackendProfile {
    let connection: Connection
    let token: String
    /// Supplied by environment for development: never written back.
    let fromEnvironment: Bool

    var server: URL { connection.server }
}

enum ProfileStore {
    /// Keychain item holding the connection index as JSON.
    static let indexAccount = "connections"
    /// The single-server UI keeps using this connection.
    static let primaryID = "primary"
    private static let legacyServer = "agent-url"
    private static let legacyToken = "agent-token"

    private static func readIndex() -> [Connection] {
        guard let text = Keychain.read(indexAccount), let list = (try? JSON.parse(Data(text.utf8)))?.array else { return [] }
        return list.compactMap { entry in
            guard let id = entry["id"]?.string, let name = entry["name"]?.string,
                  let raw = entry["url"]?.string, let url = try? ServerURL.parse(raw) else { return nil }
            return Connection(id: id, name: name, server: url)
        }
    }

    private static func writeIndex(_ list: [Connection]) -> Bool {
        Keychain.write(indexAccount, String(decoding: JSON.array(list.map(\.json)).serialized(), as: UTF8.self))
    }

    /// All saved connections with their tokens. `H_UI_AGENT_URL` and
    /// `H_UI_AGENT_TOKEN` in the environment replace the Keychain.
    static func load(environment: [String: String] = ProcessInfo.processInfo.environment) throws -> [BackendProfile] {
        if let raw = environment["H_UI_AGENT_URL"], !raw.isEmpty {
            let url = try ServerURL.parse(raw)
            return [BackendProfile(connection: Connection(id: "environment", name: url.host ?? "agent", server: url),
                                   token: try ServerURL.validateToken(environment["H_UI_AGENT_TOKEN"] ?? ""),
                                   fromEnvironment: true)]
        }
        migrateLegacy()
        return readIndex().compactMap { connection in
            guard let token = Keychain.read(connection.tokenAccount), (try? ServerURL.validateToken(token)) != nil else { return nil }
            return BackendProfile(connection: connection, token: token, fromEnvironment: false)
        }
    }

    /// The first release stored one address and one token under fixed names.
    private static func migrateLegacy() {
        guard readIndex().isEmpty, let raw = Keychain.read(legacyServer), let url = try? ServerURL.parse(raw),
              let token = Keychain.read(legacyToken) else { return }
        if save(Connection(id: primaryID, name: url.host ?? "agent", server: url), token: token) {
            Keychain.delete(legacyServer)
            Keychain.delete(legacyToken)
        }
    }

    /// Adds or updates a connection (by id).
    @discardableResult
    static func save(_ connection: Connection, token: String) -> Bool {
        var list = readIndex().filter { $0.id != connection.id }
        list.append(connection)
        return Keychain.write(connection.tokenAccount, token) && writeIndex(list)
    }

    /// Single-server convenience used by the current UI.
    @discardableResult
    static func save(server: URL, token: String) -> Bool {
        save(Connection(id: primaryID, name: server.host ?? "agent", server: server), token: token)
    }

    static func forget(_ id: String) {
        Keychain.delete("token.\(id)")
        _ = writeIndex(readIndex().filter { $0.id != id })
    }

    /// Private checkpoint folder: Application Support/H-UI/state.
    static func stateDirectory() throws -> URL {
        try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
            .appendingPathComponent("H-UI", isDirectory: true)
            .appendingPathComponent("state", isDirectory: true)
    }
}
