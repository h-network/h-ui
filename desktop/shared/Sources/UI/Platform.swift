import Foundation
import SwiftUI
import UserNotifications
#if canImport(AppKit)
import AppKit
#elseif canImport(UIKit)
import UIKit
#endif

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

/// Run-finished notifications. They say that a run ended, never what it said:
/// reply text does not belong on a lock screen or in Notification Centre.
@MainActor
enum Notifier {
    static var isAppActive: Bool {
        #if canImport(AppKit)
        return NSApplication.shared.isActive
        #else
        return UIApplication.shared.applicationState == .active
        #endif
    }

    static func requestAuthorization() {
        guard Bundle.main.bundleIdentifier != nil else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    static func finished(provider: String?, outcome: String) {
        guard !isAppActive, Bundle.main.bundleIdentifier != nil else { return }
        let content = UNMutableNotificationContent()
        let name = provider ?? "The agent"
        switch outcome {
        case "completed":
            content.title = "\(name) finished"
            content.body = "The answer is ready in H-UI."
        case "cancelled":
            return
        case "uncertain":
            content.title = "\(name): outcome unknown"
            content.body = "Check history or the workspace before repeating the request."
        default:
            content.title = "\(name) could not finish"
            content.body = "Open H-UI for details."
        }
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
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
