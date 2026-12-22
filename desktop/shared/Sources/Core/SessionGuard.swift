import Foundation

/// Refuses redirects so the bearer can never follow one to another host, and
/// enforces the certificate pin when there is one.
final class SessionGuard: NSObject, URLSessionTaskDelegate {
    let pin: String?
    private let lock = NSLock()
    private var refused = false

    init(pin: String?) { self.pin = pin }

    var pinMismatch: Bool {
        lock.lock()
        defer { lock.unlock() }
        return refused
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust, let pin else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first
        guard let leaf, CertificatePin.matches(der: SecCertificateCopyData(leaf) as Data, pin: pin) else {
            lock.lock(); refused = true; lock.unlock()
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        // The pinned leaf is the trust decision; the system's chain and host checks do not apply to it.
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}
