import AppKit
import WebKit

final class ClosureButton: NSButton {
    var handler: (() -> Void)?

    convenience init(title: String, handler: @escaping () -> Void) {
        self.init(title: title, target: nil, action: nil)
        self.handler = handler
        target = self
        action = #selector(fire)
        bezelStyle = .rounded
    }

    @objc private func fire() { handler?() }
}

/// Native status page shown instead of the webview while connecting or after
/// a failure. Fixed text only.
final class StatusView: NSView {
    private let spinner = NSProgressIndicator()
    private let title = NSTextField(labelWithString: "")
    private let detail = NSTextField(wrappingLabelWithString: "")
    private let buttons = NSStackView()

    override init(frame: NSRect) {
        super.init(frame: frame)
        spinner.style = .spinning
        spinner.isIndeterminate = true
        spinner.controlSize = .regular
        title.font = .systemFont(ofSize: 20, weight: .semibold)
        title.alignment = .center
        detail.alignment = .center
        detail.textColor = .secondaryLabelColor
        detail.preferredMaxLayoutWidth = 380
        buttons.orientation = .horizontal
        buttons.spacing = 10

        let stack = NSStackView(views: [spinner, title, detail, buttons])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualToConstant: 400),
        ])
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    func show(_ state: ConnectionState, actions: [(String, () -> Void)]) {
        if case .connecting = state { spinner.startAnimation(nil) } else { spinner.stopAnimation(nil) }
        if case .connecting = state { spinner.isHidden = false } else { spinner.isHidden = true }
        title.stringValue = state.title
        detail.stringValue = state.detail
        detail.isHidden = state.detail.isEmpty
        buttons.arrangedSubviews.forEach { buttons.removeArrangedSubview($0); $0.removeFromSuperview() }
        for (index, action) in actions.enumerated() {
            let button = ClosureButton(title: action.0, handler: action.1)
            if index == 0 { button.keyEquivalent = "\r" }
            buttons.addArrangedSubview(button)
        }
    }
}

/// Holds either the webview or the status page.
final class ContentView: NSView {
    let status = StatusView()
    private var web: WKWebView?
    var webView: WKWebView? { web }

    override init(frame: NSRect) {
        super.init(frame: frame)
        status.frame = bounds
        status.autoresizingMask = [.width, .height]
        addSubview(status)
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    func attach(_ webView: WKWebView) {
        web?.removeFromSuperview()
        webView.frame = bounds
        webView.autoresizingMask = [.width, .height]
        webView.isHidden = true
        addSubview(webView, positioned: .below, relativeTo: status)
        web = webView
    }

    func detachWeb() {
        web?.removeFromSuperview()
        web = nil
    }

    func showWeb() {
        web?.isHidden = false
        status.isHidden = true
        window?.makeFirstResponder(web)
    }

    func showStatus(_ state: ConnectionState, actions: [(String, () -> Void)]) {
        web?.isHidden = true
        status.isHidden = false
        status.show(state, actions: actions)
    }
}
