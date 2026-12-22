import Foundation
import SwiftUI

enum MarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case bullets([String])
    case numbered(start: Int, items: [String])
    case code(language: String, text: String)
    case quote(String)
    case table(header: [String], rows: [[String]])
    case rule
}

/// A small block parser for model output: headings, paragraphs, lists, fenced
/// code, quotes, rules and pipe tables. Inline styling is left to
/// `AttributedString(markdown:)`. It never fails: anything unrecognised is a
/// paragraph, and an unterminated fence is shown as code, so it is safe on a
/// half-streamed reply.
enum Markdown {
    static func parse(_ source: String) -> [MarkdownBlock] {
        let lines = source.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var blocks = [MarkdownBlock]()
        var paragraph = [String]()
        var index = 0

        func flush() {
            if !paragraph.isEmpty { blocks.append(.paragraph(paragraph.joined(separator: "\n"))); paragraph = [] }
        }

        while index < lines.count {
            let line = lines[index]
            let trimmed = line.trimmingCharacters(in: .whitespaces)

            if let fence = fenceOpening(trimmed) {
                flush()
                var body = [String]()
                index += 1
                while index < lines.count, !lines[index].trimmingCharacters(in: .whitespaces).hasPrefix(fence.marker) {
                    body.append(lines[index])
                    index += 1
                }
                index += 1
                blocks.append(.code(language: fence.language, text: body.joined(separator: "\n")))
                continue
            }
            if trimmed.isEmpty { flush(); index += 1; continue }
            if let heading = heading(trimmed) { flush(); blocks.append(heading); index += 1; continue }
            if isRule(trimmed) { flush(); blocks.append(.rule); index += 1; continue }

            if trimmed.hasPrefix(">") {
                flush()
                var quoted = [String]()
                while index < lines.count, lines[index].trimmingCharacters(in: .whitespaces).hasPrefix(">") {
                    var content = lines[index].trimmingCharacters(in: .whitespaces).dropFirst()
                    if content.hasPrefix(" ") { content = content.dropFirst() }
                    quoted.append(String(content))
                    index += 1
                }
                blocks.append(.quote(quoted.joined(separator: "\n")))
                continue
            }

            if bulletText(trimmed) != nil {
                flush()
                var items = [String]()
                while index < lines.count {
                    let current = lines[index].trimmingCharacters(in: .whitespaces)
                    if let text = bulletText(current) { items.append(text) }
                    else if !current.isEmpty, lines[index].hasPrefix(" "), !items.isEmpty { items[items.count - 1] += " " + current }
                    else { break }
                    index += 1
                }
                blocks.append(.bullets(items))
                continue
            }

            if let first = numberedText(trimmed) {
                flush()
                var items = [String]()
                while index < lines.count {
                    let current = lines[index].trimmingCharacters(in: .whitespaces)
                    if let item = numberedText(current) { items.append(item.text) }
                    else if !current.isEmpty, lines[index].hasPrefix(" "), !items.isEmpty { items[items.count - 1] += " " + current }
                    else { break }
                    index += 1
                }
                blocks.append(.numbered(start: first.number, items: items))
                continue
            }

            if trimmed.contains("|"), index + 1 < lines.count, isDivider(lines[index + 1]) {
                flush()
                let header = cells(trimmed)
                index += 2
                var rows = [[String]]()
                while index < lines.count, lines[index].contains("|"), !lines[index].trimmingCharacters(in: .whitespaces).isEmpty {
                    var row = cells(lines[index])
                    while row.count < header.count { row.append("") }
                    rows.append(Array(row.prefix(header.count)))
                    index += 1
                }
                blocks.append(.table(header: header, rows: rows))
                continue
            }

            paragraph.append(trimmed)
            index += 1
        }
        flush()
        return blocks
    }

    private static func fenceOpening(_ line: String) -> (marker: String, language: String)? {
        for marker in ["```", "~~~"] where line.hasPrefix(marker) {
            let language = line.drop(while: { $0 == marker.first }).trimmingCharacters(in: .whitespaces)
            return (marker, String(language.split(separator: " ").first ?? ""))
        }
        return nil
    }

    private static func heading(_ line: String) -> MarkdownBlock? {
        let hashes = line.prefix(while: { $0 == "#" }).count
        guard (1...6).contains(hashes), line.dropFirst(hashes).hasPrefix(" ") else { return nil }
        return .heading(level: hashes, text: line.dropFirst(hashes).trimmingCharacters(in: .whitespaces))
    }

    private static func isRule(_ line: String) -> Bool {
        let compact = line.replacingOccurrences(of: " ", with: "")
        guard compact.count >= 3, let first = compact.first, "-*_".contains(first) else { return false }
        return compact.allSatisfy { $0 == first }
    }

    private static func bulletText(_ line: String) -> String? {
        for marker in ["- ", "* ", "+ "] where line.hasPrefix(marker) { return String(line.dropFirst(2)) }
        return nil
    }

    private static func numberedText(_ line: String) -> (number: Int, text: String)? {
        let digits = line.prefix(while: \.isNumber)
        guard !digits.isEmpty, digits.count <= 9, let number = Int(digits) else { return nil }
        let rest = line.dropFirst(digits.count)
        guard rest.hasPrefix(". ") || rest.hasPrefix(") ") else { return nil }
        return (number, String(rest.dropFirst(2)))
    }

    private static func cells(_ line: String) -> [String] {
        var text = line.trimmingCharacters(in: .whitespaces)
        if text.hasPrefix("|") { text.removeFirst() }
        if text.hasSuffix("|") { text.removeLast() }
        return text.components(separatedBy: "|").map { $0.trimmingCharacters(in: .whitespaces) }
    }

    private static func isDivider(_ line: String) -> Bool {
        let parts = cells(line)
        return !parts.isEmpty && parts.allSatisfy { cell in
            !cell.isEmpty && cell.contains("-") && cell.allSatisfy { "-: ".contains($0) }
        }
    }

    /// One-line plain text for previews: markup marks removed, blocks joined.
    static func plain(_ source: String) -> String {
        let marks = CharacterSet(charactersIn: "#>|")
        let flat = source.components(separatedBy: "\n").map { line -> String in
            var text = line.trimmingCharacters(in: .whitespaces).trimmingCharacters(in: marks).trimmingCharacters(in: .whitespaces)
            if text.hasPrefix("- ") || text.hasPrefix("* ") { text = String(text.dropFirst(2)) }
            return text
        }.filter { !$0.isEmpty && !$0.hasPrefix("```") && !$0.allSatisfy { "-: ".contains($0) } }.joined(separator: " ")
        return String(inline(flat).characters)
    }

    /// Inline markdown to attributed text; falls back to plain text. Inline
    /// code gets a subtle chip background.
    static func inline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        var result = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        for run in result.runs where run.inlinePresentationIntent?.contains(.code) == true {
            result[run.range].backgroundColor = Color.primary.opacity(0.12)
        }
        return result
    }
}
