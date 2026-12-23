import Foundation

/// Non-secret preferences. Credentials never come here: they live in the Keychain.
enum Preferences {
    private static let notificationsKey = "notifications"

    static var notifications: Bool {
        get { UserDefaults.standard.object(forKey: notificationsKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: notificationsKey) }
    }

    static var notificationPreview: Bool {
        get { UserDefaults.standard.object(forKey: "notificationPreview") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "notificationPreview") }
    }

    /// The last address and certificate pin used, to pre-fill the Connect sheet. Neither is secret.
    static var lastServer: String {
        get { UserDefaults.standard.string(forKey: "lastServer") ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: "lastServer") }
    }

    static var lastPin: String {
        get { UserDefaults.standard.string(forKey: "lastPin") ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: "lastPin") }
    }

    /// The office colleague the window last had open. Not secret.
    static var lastColleague: String {
        get { UserDefaults.standard.string(forKey: "lastColleague") ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: "lastColleague") }
    }
}
