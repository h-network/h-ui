import CryptoKit
import Foundation

/// SHA-256 of a server's leaf certificate, for agents that use a self-signed
/// certificate. A pinned connection accepts exactly that certificate and
/// nothing else; a mismatch is a hard failure, never a prompt.
enum CertificatePin {
    /// 64 lower-case hex characters, from input with optional colons or spaces.
    static func normalize(_ text: String) -> String? {
        let cleaned = text.lowercased().filter { $0 != ":" && !$0.isWhitespace }
        guard cleaned.count == 64, cleaned.allSatisfy({ $0.isHexDigit }) else { return nil }
        return cleaned
    }

    static func fingerprint(_ der: Data) -> String {
        SHA256.hash(data: der).map { String(format: "%02x", $0) }.joined()
    }

    static func matches(der: Data, pin: String) -> Bool {
        guard let expected = normalize(pin) else { return false }
        return fingerprint(der) == expected
    }

    /// "cb5a5b1a…42a0": enough to compare by eye with the host's display.
    static func short(_ pin: String) -> String {
        guard let full = normalize(pin) else { return pin }
        return full.prefix(8) + "…" + full.suffix(4)
    }
}
