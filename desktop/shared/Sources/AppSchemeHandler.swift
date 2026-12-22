import Foundation
import WebKit

/// Serves `hui://app/` from the native gateway. Nothing here touches the
/// network; the gateway does, with credentials the page never sees.
final class AppSchemeHandler: NSObject, WKURLSchemeHandler {
    private let gateway: AppGateway
    /// Main thread only.
    private var running: [ObjectIdentifier: Task<Void, Never>] = [:]

    init(gateway: AppGateway) {
        self.gateway = gateway
    }

    func webView(_ webView: WKWebView, start urlSchemeTask: WKURLSchemeTask) {
        let key = ObjectIdentifier(urlSchemeTask)
        let request = urlSchemeTask.request
        running[key] = Task { @MainActor in
            await self.serve(urlSchemeTask, request: request, key: key)
        }
    }

    func webView(_ webView: WKWebView, stop urlSchemeTask: WKURLSchemeTask) {
        let key = ObjectIdentifier(urlSchemeTask)
        running[key]?.cancel()
        running[key] = nil
    }

    private static func body(of request: URLRequest) -> Data {
        if let body = request.httpBody { return body }
        guard let input = request.httpBodyStream else { return Data() }
        input.open()
        defer { input.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 16 * 1024)
        while data.count <= 256 * 1024 {
            let count = input.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }

    @MainActor
    private func serve(_ task: WKURLSchemeTask, request: URLRequest, key: ObjectIdentifier) async {
        defer { running[key] = nil }
        guard let url = request.url, url.scheme == AppOrigin.scheme, url.host == AppOrigin.host else {
            task.didFailWithError(URLError(.badURL))
            return
        }
        var headers = [String: String]()
        for (name, value) in request.allHTTPHeaderFields ?? [:] { headers[name.lowercased()] = value }
        let response = await gateway.handle(GatewayRequest(
            method: (request.httpMethod ?? "GET").uppercased(), path: url.path.isEmpty ? "/" : url.path,
            query: url.query, headers: headers, body: Self.body(of: request)))
        guard running[key] != nil else { return }

        var fields = AppGateway.security
        if let type = response.contentType { fields["Content-Type"] = type }
        if response.stream == nil && response.status != 204 { fields["Content-Length"] = String(response.body.count) }
        guard let head = HTTPURLResponse(url: url, statusCode: response.status, httpVersion: "HTTP/1.1", headerFields: fields) else {
            task.didFailWithError(URLError(.cannotParseResponse))
            return
        }
        task.didReceive(head)
        if !response.body.isEmpty { task.didReceive(response.body) }
        if let stream = response.stream {
            for await chunk in stream {
                guard running[key] != nil else { return }
                task.didReceive(chunk)
            }
        }
        guard running[key] != nil else { return }
        task.didFinish()
    }
}
