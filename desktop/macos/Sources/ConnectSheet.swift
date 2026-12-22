import AppKit

/// First-run and edit sheet: h-agent address plus access token.
final class ConnectSheet: NSObject {
    /// Returns an error to show and keep the sheet open, or nil to close it.
    typealias Submit = (_ server: String, _ token: String) -> String?

    private let panel: NSPanel
    private let server = NSTextField()
    private let token = NSSecureTextField()
    private let error = NSTextField(wrappingLabelWithString: "")
    private let submit: Submit
    private weak var parent: NSWindow?
    private var retained: ConnectSheet?

    init(prefillServer: String, message: String?, submit: @escaping Submit) {
        self.submit = submit
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 440, height: 250),
                        styleMask: [.titled], backing: .buffered, defer: false)
        super.init()
        server.stringValue = prefillServer
        server.placeholderString = "https://agent.example.org"
        token.placeholderString = "Access token"
        error.textColor = .systemRed
        error.stringValue = message ?? ""
        error.isHidden = (message ?? "").isEmpty

        let heading = NSTextField(labelWithString: "Connect to an h-agent")
        heading.font = .systemFont(ofSize: 15, weight: .semibold)
        let note = NSTextField(wrappingLabelWithString:
            "The address and token are stored in the macOS Keychain. The token is used only by the app, never by the web page.")
        note.textColor = .secondaryLabelColor
        note.font = .systemFont(ofSize: 11)
        note.preferredMaxLayoutWidth = 400

        let connect = ClosureButton(title: "Connect") { [weak self] in self?.accept() }
        connect.keyEquivalent = "\r"
        let cancel = ClosureButton(title: "Cancel") { [weak self] in self?.close() }
        cancel.keyEquivalent = "\u{1b}"
        let row = NSStackView(views: [cancel, connect])
        row.spacing = 10

        let stack = NSStackView(views: [heading, label("Server address"), server,
                                        label("Access token"), token, note, error, row])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.setCustomSpacing(12, after: heading)
        stack.setCustomSpacing(14, after: note)
        stack.translatesAutoresizingMaskIntoConstraints = false
        panel.contentView?.addSubview(stack)
        let content = panel.contentView!
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
            server.widthAnchor.constraint(equalTo: stack.widthAnchor),
            token.widthAnchor.constraint(equalTo: stack.widthAnchor),
            error.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
        row.translatesAutoresizingMaskIntoConstraints = false
        row.trailingAnchor.constraint(equalTo: stack.trailingAnchor).isActive = true
    }

    private func label(_ text: String) -> NSTextField {
        let field = NSTextField(labelWithString: text)
        field.font = .systemFont(ofSize: 11)
        field.textColor = .secondaryLabelColor
        return field
    }

    func present(on window: NSWindow) {
        parent = window
        retained = self
        window.beginSheet(panel, completionHandler: nil)
        panel.makeFirstResponder(server.stringValue.isEmpty ? server : token)
    }

    private func accept() {
        if let problem = submit(server.stringValue, token.stringValue) {
            error.stringValue = problem
            error.isHidden = false
        } else {
            close()
        }
    }

    private func close() {
        token.stringValue = ""
        parent?.endSheet(panel)
        panel.orderOut(nil)
        retained = nil
    }
}
