import SwiftUI

/// A small keyword highlighter for code cards. It does not parse: it colours
/// comments, strings, numbers and a per-language keyword list, which is enough
/// to read a reply. Unknown languages stay plain.
enum Syntax {
    static let keyword = Color(red: 0.99, green: 0.37, blue: 0.64)
    static let function = Color(red: 0.40, green: 0.72, blue: 0.64)
    static let string = Color(red: 0.99, green: 0.42, blue: 0.36)
    static let type = Color(red: 0.82, green: 0.66, blue: 1.0)
    static let number = Color(red: 0.82, green: 0.75, blue: 0.41)
    static let comment = Color(red: 0.50, green: 0.55, blue: 0.60)

    private static let keywords: [String: Set<String>] = {
        let c: Set<String> = ["if", "else", "for", "while", "return", "break", "continue", "switch", "case", "default", "struct", "enum",
                              "class", "typedef", "static", "const", "void", "int", "char", "long", "unsigned", "sizeof", "include", "define"]
        let swift: Set<String> = ["func", "let", "var", "if", "else", "for", "while", "return", "switch", "case", "default", "struct", "enum",
                                  "class", "protocol", "extension", "import", "guard", "try", "await", "async", "throws", "throw", "catch", "do",
                                  "in", "init", "self", "private", "public", "static", "final", "nil", "true", "false", "where", "some", "any"]
        let python: Set<String> = ["def", "class", "if", "elif", "else", "for", "while", "return", "import", "from", "as", "with", "try",
                                   "except", "finally", "raise", "lambda", "yield", "pass", "break", "continue", "in", "not", "and", "or",
                                   "is", "None", "True", "False", "async", "await", "global", "del"]
        let js: Set<String> = ["function", "const", "let", "var", "if", "else", "for", "while", "return", "import", "export", "from", "class",
                               "extends", "new", "try", "catch", "finally", "throw", "async", "await", "switch", "case", "default", "break",
                               "continue", "null", "undefined", "true", "false", "this", "typeof", "interface", "type", "of", "in"]
        let shell: Set<String> = ["if", "then", "else", "elif", "fi", "for", "do", "done", "while", "case", "esac", "function", "in", "export",
                                  "local", "return", "set", "unset", "echo", "cd", "exit"]
        let rust: Set<String> = ["fn", "let", "mut", "if", "else", "for", "while", "loop", "return", "match", "struct", "enum", "impl", "trait",
                                 "use", "mod", "pub", "const", "static", "async", "await", "move", "ref", "self", "Self", "true", "false", "where"]
        let go: Set<String> = ["func", "var", "const", "if", "else", "for", "range", "return", "switch", "case", "default", "struct", "interface",
                               "type", "package", "import", "go", "defer", "chan", "select", "map", "nil", "true", "false"]
        return ["swift": swift, "python": python, "py": python, "javascript": js, "js": js, "typescript": js, "ts": js, "tsx": js, "jsx": js,
                "bash": shell, "sh": shell, "zsh": shell, "shell": shell, "rust": rust, "rs": rust, "go": go, "c": c, "cpp": c, "java": js,
                "json": ["true", "false", "null"], "yaml": ["true", "false", "null"]]
    }()

    private static let commentMarkers: [String: String] = ["python": "#", "py": "#", "bash": "#", "sh": "#", "zsh": "#", "shell": "#", "yaml": "#"]

    static func highlight(_ code: String, language: String) -> AttributedString {
        let language = language.lowercased()
        var output = AttributedString()
        guard let words = keywords[language] else { return AttributedString(code) }
        let marker = commentMarkers[language] ?? "//"
        let lines = code.components(separatedBy: "\n")
        for (lineIndex, line) in lines.enumerated() {
            var rest = Substring(line)
            var trailing = Substring("")
            if let range = rest.range(of: marker), !insideString(rest, upTo: range.lowerBound) {
                trailing = rest[range.lowerBound...]
                rest = rest[..<range.lowerBound]
            }
            output += tokens(rest, words: words)
            if !trailing.isEmpty { output += colored(String(trailing), Syntax.comment) }
            if lineIndex < lines.count - 1 { output += AttributedString("\n") }
        }
        return output
    }

    private static func insideString(_ text: Substring, upTo end: Substring.Index) -> Bool {
        var quotes = 0
        for character in text[..<end] where character == "\"" || character == "'" { quotes += 1 }
        return quotes % 2 == 1
    }

    private static func colored(_ text: String, _ color: Color) -> AttributedString {
        var piece = AttributedString(text)
        piece.foregroundColor = color
        return piece
    }

    private static func tokens(_ line: Substring, words: Set<String>) -> AttributedString {
        var output = AttributedString()
        var index = line.startIndex
        while index < line.endIndex {
            let character = line[index]
            if character == "\"" || character == "'" || character == "`" {
                var end = line.index(after: index)
                while end < line.endIndex, line[end] != character {
                    if line[end] == "\\", line.index(after: end) < line.endIndex { end = line.index(after: end) }
                    end = line.index(after: end)
                }
                if end < line.endIndex { end = line.index(after: end) }
                output += colored(String(line[index..<end]), string)
                index = end
            } else if character.isNumber {
                var end = index
                while end < line.endIndex, line[end].isNumber || line[end] == "." || line[end] == "x" { end = line.index(after: end) }
                output += colored(String(line[index..<end]), number)
                index = end
            } else if character.isLetter || character == "_" {
                var end = index
                while end < line.endIndex, line[end].isLetter || line[end].isNumber || line[end] == "_" { end = line.index(after: end) }
                let word = String(line[index..<end])
                if words.contains(word) {
                    output += colored(word, keyword)
                } else if end < line.endIndex, line[end] == "(" {
                    output += colored(word, function)
                } else if word.first?.isUppercase == true {
                    output += colored(word, type)
                } else {
                    output += AttributedString(word)
                }
                index = end
            } else {
                output += AttributedString(String(character))
                index = line.index(after: index)
            }
        }
        return output
    }
}
