import Foundation

/// One Server-Sent Events frame.
struct SSEFrame {
    let id: String?
    let event: String
    let data: JSON
}

enum SSE {
    /// Parses an event stream from a byte sequence. Comment lines (keepalives) are skipped; an
    /// unreadable `data:` payload ends the stream with an invalid-response error. Frames larger than
    /// `limit` bytes are refused.
    static func frames<Bytes: AsyncSequence>(_ bytes: Bytes, limit: Int = 5 * 1024 * 1024) -> AsyncThrowingStream<SSEFrame, Error>
    where Bytes.Element == UInt8 {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    var line = [UInt8]()
                    var id: String?
                    var event = "message"
                    var payload = [String]()
                    var size = 0
                    for try await byte in bytes {
                        size += 1
                        if size > limit { throw invalidResponse() }
                        if byte != 0x0a { line.append(byte); continue }
                        if line.last == 0x0d { line.removeLast() }
                        guard let text = String(bytes: line, encoding: .utf8) else { throw invalidResponse() }
                        line.removeAll(keepingCapacity: true)
                        if text.hasPrefix(":") { size = 0; continue }
                        if !text.isEmpty {
                            let parts = text.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
                            var value = parts.count > 1 ? String(parts[1]) : ""
                            if value.hasPrefix(" ") { value.removeFirst() }
                            switch String(parts[0]) {
                            case "data": payload.append(value)
                            case "id": id = value.trimmingCharacters(in: .whitespaces)
                            case "event": event = value
                            default: break
                            }
                            continue
                        }
                        if !payload.isEmpty {
                            guard let data = try? JSON.parse(Data(payload.joined(separator: "\n").utf8)) else { throw invalidResponse() }
                            continuation.yield(SSEFrame(id: id, event: event, data: data))
                        }
                        id = nil
                        event = "message"
                        payload = []
                        size = 0
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
