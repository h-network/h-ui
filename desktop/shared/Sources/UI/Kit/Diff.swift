import Foundation

struct DiffLine: Equatable {
    enum Kind { case context, added, removed, hunk, note }
    let kind: Kind
    let old: Int?
    let new: Int?
    let text: String
}

struct DiffFile: Equatable {
    var name: String?
    var lines: [DiffLine] = []
    var added = 0
    var removed = 0
    /// The patch text for this file, for Copy Patch.
    var patch = ""

    var title: String { name ?? "Diff" }
    var language: String {
        let ext = name.flatMap { $0.split(separator: ".").dropFirst().last.map { String($0).lowercased() } } ?? ""
        switch ext {
        case "swift": return "swift"
        case "py": return "python"
        case "js", "jsx", "mjs": return "javascript"
        case "ts", "tsx": return "typescript"
        case "sh", "bash", "zsh": return "bash"
        case "rs": return "rust"
        case "go": return "go"
        case "c", "h", "cpp", "cc", "hpp": return "c"
        case "json": return "json"
        case "yml", "yaml": return "yaml"
        default: return ""
        }
    }
}

/// Parses unified diff text the model wrote into files, hunks and numbered lines. Everything stays
/// text: nothing here is ever rendered as markup. Tolerant of partial or hand-written diffs.
enum DiffParser {
    static let maxLines = 4000

    static func parse(_ source: String) -> [DiffFile] {
        let rows = source.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var files = [DiffFile]()
        var current: DiffFile?
        var patch = [String]()
        var old = 0, new = 0
        var inHunk = false
        var total = 0

        func finish() {
            if var file = current, !file.lines.isEmpty {
                file.patch = patch.joined(separator: "\n")
                files.append(file)
            }
            current = nil
            patch = []
            inHunk = false
        }

        func clean(_ path: Substring) -> String? {
            var text = String(path.split(separator: "\t").first ?? path).trimmingCharacters(in: .whitespaces)
            if text == "/dev/null" || text.isEmpty { return nil }
            if text.hasPrefix("a/") || text.hasPrefix("b/") { text = String(text.dropFirst(2)) }
            return text
        }

        var index = 0
        while index < rows.count, total < maxLines {
            let row = rows[index]
            if row.hasPrefix("diff --git ") {
                finish()
                let parts = row.split(separator: " ")
                current = DiffFile(name: parts.last.flatMap(clean))
                patch = [row]
            } else if row.hasPrefix("--- "), index + 1 < rows.count, rows[index + 1].hasPrefix("+++ ") {
                if inHunk || current?.lines.isEmpty == false { finish() }
                var file = current ?? DiffFile()
                let from = clean(row.dropFirst(4)), to = clean(rows[index + 1].dropFirst(4))
                file.name = to ?? from ?? file.name
                current = file
                patch += [row, rows[index + 1]]
                index += 1
            } else if row.hasPrefix("@@") {
                if current == nil { current = DiffFile() }
                // @@ -a,b +c,d @@ context
                let numbers = row.split(separator: " ")
                if numbers.count >= 3 {
                    old = Int(numbers[1].dropFirst().split(separator: ",").first ?? "") ?? 0
                    new = Int(numbers[2].dropFirst().split(separator: ",").first ?? "") ?? 0
                }
                inHunk = true
                current?.lines.append(DiffLine(kind: .hunk, old: nil, new: nil, text: row))
                patch.append(row)
                total += 1
            } else if inHunk || (current != nil && (row.hasPrefix("+") || row.hasPrefix("-"))) {
                if current == nil { current = DiffFile() }
                patch.append(row)
                total += 1
                if row.hasPrefix("+") {
                    current?.lines.append(DiffLine(kind: .added, old: nil, new: inHunk ? new : nil, text: String(row.dropFirst())))
                    current?.added += 1
                    new += 1
                } else if row.hasPrefix("-") {
                    current?.lines.append(DiffLine(kind: .removed, old: inHunk ? old : nil, new: nil, text: String(row.dropFirst())))
                    current?.removed += 1
                    old += 1
                } else if row.hasPrefix("\\") {
                    current?.lines.append(DiffLine(kind: .note, old: nil, new: nil, text: row))
                } else if !(row.isEmpty && index == rows.count - 1) {
                    let text = row.hasPrefix(" ") ? String(row.dropFirst()) : row
                    current?.lines.append(DiffLine(kind: .context, old: inHunk ? old : nil, new: inHunk ? new : nil, text: text))
                    old += 1
                    new += 1
                }
            } else if current == nil && (row.hasPrefix("+") || row.hasPrefix("-")) {
                current = DiffFile()
                continue
            }
            // Other lines (index, mode, similarity) before a hunk are header noise.
            index += 1
        }
        finish()
        return files
    }

    static func totals(_ files: [DiffFile]) -> (added: Int, removed: Int) {
        (files.reduce(0) { $0 + $1.added }, files.reduce(0) { $0 + $1.removed })
    }
}
