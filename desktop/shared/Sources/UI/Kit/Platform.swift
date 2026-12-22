import Foundation
import SwiftUI
import UserNotifications
#if canImport(AppKit)
import AppKit
#elseif canImport(UIKit)
import UIKit
#endif

/// Surfaces that differ between the Mac sidebar and iOS grouped lists.
enum Platform {
    static var surface: AnyShapeStyle {
        #if canImport(AppKit)
        AnyShapeStyle(.quaternary.opacity(0.55))
        #else
        AnyShapeStyle(Color(uiColor: .secondarySystemGroupedBackground))
        #endif
    }

    /// Flat fill for floating capsules (no blur, so keyboard and scroll animations stay light).
    static var chipSurface: AnyShapeStyle {
        #if canImport(AppKit)
        AnyShapeStyle(Color(nsColor: .controlBackgroundColor))
        #else
        AnyShapeStyle(Color(uiColor: .secondarySystemBackground))
        #endif
    }

    static var groupedBackground: Color {
        #if canImport(AppKit)
        Color.clear
        #else
        Color(uiColor: .systemGroupedBackground)
        #endif
    }
}

enum Keyboard {
    /// Ends text entry in whatever field has focus (a no-op on the Mac).
    @MainActor
    static func dismiss() {
        #if canImport(UIKit)
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        #endif
    }

    /// Posted when the on-screen keyboard is about to appear (never on the Mac).
    static let willShow = NotificationCenter.default.publisher(for: Notification.Name("UIKeyboardWillShowNotification"))
}

enum Clipboard {
    static func copy(_ text: String) {
        #if canImport(AppKit)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        #elseif canImport(UIKit)
        UIPasteboard.general.string = text
        #endif
    }
}

/// Run-finished notifications. They say that a run ended and quote the
/// operator's own prompt, never the reply: reply text does not belong on a lock
/// screen or in Notification Centre.
@MainActor
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let shared = Notifier()
    static let category = "turn"
    var onReply: ((String) -> Void)?
    var onOpen: (() -> Void)?

    static var isAppActive: Bool {
        #if canImport(AppKit)
        return NSApplication.shared.isActive
        #else
        return UIApplication.shared.applicationState == .active
        #endif
    }

    private var available: Bool { Bundle.main.bundleIdentifier != nil }

    func install() {
        guard available else { return }
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let reply = UNTextInputNotificationAction(identifier: "reply", title: "Reply", options: [],
                                                  textInputButtonTitle: "Send", textInputPlaceholder: "Reply to the agent")
        let open = UNNotificationAction(identifier: "open", title: "Open", options: [.foreground])
        center.setNotificationCategories([UNNotificationCategory(identifier: Self.category, actions: [reply, open],
                                                                  intentIdentifiers: [], options: [])])
    }

    func requestAuthorization() {
        #if !SNAPSHOTS
        guard available else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
        #endif
    }

    /// A run ended while the app was in the background.
    func finished(agent: String, session: String, prompt: String?, outcome: String) {
        guard Preferences.notifications, !Self.isAppActive, available else { return }
        let content = UNMutableNotificationContent()
        let quoted = prompt.map { "“" + String($0.prefix(60)).replacingOccurrences(of: "\n", with: " ") + ($0.count > 60 ? "…" : "") + "”" }
        switch outcome {
        case "completed":
            content.title = "\(agent) finished"
            content.body = quoted.map { "\($0) completed in \(session)." } ?? "A run completed in \(session)."
        case "cancelled":
            return
        case "uncertain":
            content.title = "\(agent) needs you"
            content.body = "Run outcome uncertain — check status."
        default:
            content.title = "\(agent) could not finish"
            content.body = quoted.map { "\($0) failed in \(session)." } ?? "A run failed in \(session)."
        }
        content.sound = .default
        content.categoryIdentifier = Self.category
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    /// Dock tile / app icon badge: running or needs-attention count.
    func badge(_ count: Int, attention: Bool) {
        #if canImport(AppKit)
        NSApp.dockTile.badgeLabel = attention ? "!" : (count > 0 ? String(count) : nil)
        #else
        UNUserNotificationCenter.current().setBadgeCount(attention ? 1 : count)
        #endif
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        let reply = (response as? UNTextInputNotificationResponse)?.userText
        let action = response.actionIdentifier
        Task { @MainActor in
            if action == "reply", let reply, !reply.isEmpty { self.onReply?(reply) }
            if action == "open" || action == UNNotificationDefaultActionIdentifier || action == "reply" { self.onOpen?() }
        }
        completionHandler()
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }
}

extension View {
    /// Navigation subtitle where the platform has one.
    @ViewBuilder
    func subtitle(_ text: String) -> some View {
        #if os(macOS)
        navigationSubtitle(text)
        #else
        self
        #endif
    }
}

/// Only web, mailto and web-style links leave the app, to the default handler.
let linkPolicy = OpenURLAction { url in
    ["http", "https", "mailto"].contains(url.scheme?.lowercased() ?? "") ? .systemAction : .discarded
}

enum Dictation {
    static var available: Bool {
        #if os(macOS)
        return true
        #else
        return false
        #endif
    }

    /// System dictation into the focused field. No speech-recognition entitlement is needed.
    @MainActor
    static func start() {
        #if canImport(AppKit)
        NSApp.sendAction(Selector(("startDictation:")), to: nil, from: nil)
        #endif
    }
}
