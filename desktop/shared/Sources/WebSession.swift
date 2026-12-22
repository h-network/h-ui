import Foundation
import WebKit

/// One webview that can load only the app scheme. No script bridge, no
/// remote content, no persistent website data.
final class WebSession: NSObject, WKNavigationDelegate, WKUIDelegate {
    private(set) var webView: WKWebView?
    private let handler: AppSchemeHandler

    /// Called on the main thread.
    var onState: ((ConnectionState) -> Void)?
    var openExternal: (URL) -> Void

    init(gateway: AppGateway, openExternal: @escaping (URL) -> Void) {
        handler = AppSchemeHandler(gateway: gateway)
        self.openExternal = openExternal
    }

    /// Compiles the content rules, then builds the webview. Fails closed: if
    /// the rules cannot be compiled nothing is loaded.
    func prepare(completion: @escaping (Bool) -> Void) {
        WKContentRuleListStore.default().compileContentRuleList(
            forIdentifier: "h-ui-origin", encodedContentRuleList: AppOrigin.contentRules) { list, _ in
            DispatchQueue.main.async {
                guard let list else { completion(false); return }
                let configuration = WKWebViewConfiguration()
                configuration.websiteDataStore = .nonPersistent()
                configuration.setURLSchemeHandler(self.handler, forURLScheme: AppOrigin.scheme)
                configuration.userContentController.add(list)
                configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
                let view = WKWebView(frame: .zero, configuration: configuration)
                view.navigationDelegate = self
                view.uiDelegate = self
                self.webView = view
                completion(true)
            }
        }
    }

    func load(_ url: URL) {
        webView?.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20))
    }

    // MARK: Navigation policy

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if AppOrigin.allows(url) { decisionHandler(.allow); return }
        let userInitiated = navigationAction.navigationType == .linkActivated || navigationAction.targetFrame == nil
        if userInitiated && ExternalLink.opensExternally(url) { openExternal(url) }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        onState?(.connected)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        onState?(.failed)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        onState?(.failed)
    }

    // MARK: UI delegate

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, !AppOrigin.allows(url), ExternalLink.opensExternally(url) {
            openExternal(url)
        }
        return nil
    }

    @available(macOS 12.0, iOS 15.0, *)
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }
}
