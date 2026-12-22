import Foundation

/// Non-secret preferences. Credentials never come here: they live in the Keychain.
enum Preferences {
    private static let notificationsKey = "notifications"

    static var notifications: Bool {
        get { UserDefaults.standard.object(forKey: notificationsKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: notificationsKey) }
    }
}
