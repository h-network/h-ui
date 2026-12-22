import SwiftUI

/// Model output as native blocks: text, lists, code cards and table cards.
/// Neighbouring cards sit side by side when there is room.
struct RichTextView: View {
    let source: String

    private enum Item: Identifiable {
        case block(Int, MarkdownBlock)
        case cards(Int, [MarkdownBlock])

        var id: Int {
            switch self {
            case .block(let id, _), .cards(let id, _): return id
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(items(Markdown.parse(source))) { item in
                switch item {
                case .block(_, let block): BlockView(block: block)
                case .cards(_, let blocks): CardRow(blocks: blocks)
                }
            }
            if diffFiles.count > 1 { TurnDiffFooter(files: diffFiles) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
        .environment(\.openURL, linkPolicy)
    }

    /// Every file from every diff block in the reply, for the Turn Diff footer.
    private var diffFiles: [DiffFile] {
        Markdown.parse(source).flatMap { block -> [DiffFile] in
            if case .code(let language, let text) = block, ["diff", "patch"].contains(language.lowercased()) { return DiffParser.parse(text) }
            return []
        }
    }

    private func isCard(_ block: MarkdownBlock) -> Bool {
        switch block {
        case .code(let language, _): return !["mermaid", "diff", "patch"].contains(language.lowercased())
        case .table: return true
        default: return false
        }
    }

    /// Groups runs of two cards for a side-by-side row; everything else stands alone.
    private func items(_ blocks: [MarkdownBlock]) -> [Item] {
        var result = [Item]()
        var index = 0
        while index < blocks.count {
            if isCard(blocks[index]), index + 1 < blocks.count, isCard(blocks[index + 1]) {
                result.append(.cards(index, [blocks[index], blocks[index + 1]]))
                index += 2
            } else {
                result.append(.block(index, blocks[index]))
                index += 1
            }
        }
        return result
    }
}

private struct CardRow: View {
    let blocks: [MarkdownBlock]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 10) {
                ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                    BlockView(block: block).frame(minWidth: 330)
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in BlockView(block: block) }
            }
        }
    }
}

private struct BlockView: View {
    let block: MarkdownBlock

    var body: some View {
        switch block {
        case .heading(let level, let text):
            Text(Markdown.inline(text)).font(Self.font(level)).fontWeight(.semibold).padding(.top, level <= 2 ? 4 : 0)
        case .paragraph(let text):
            Text(Markdown.inline(text))
        case .bullets(let items):
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("•").foregroundStyle(.secondary)
                        Text(Markdown.inline(item))
                    }
                }
            }
        case .numbered(let start, let items):
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(items.enumerated()), id: \.offset) { offset, item in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("\(start + offset).").foregroundStyle(.secondary).monospacedDigit()
                        Text(Markdown.inline(item))
                    }
                }
            }
        case .quote(let text):
            HStack(spacing: 10) {
                RoundedRectangle(cornerRadius: 1.5).fill(.tertiary).frame(width: 3)
                Text(Markdown.inline(text)).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
        case .code(let language, let text):
            if language.lowercased() == "mermaid" {
                MermaidCard(source: text)
            } else if ["diff", "patch"].contains(language.lowercased()), case let files = DiffParser.parse(text), !files.isEmpty {
                VStack(spacing: 10) { ForEach(Array(files.enumerated()), id: \.offset) { _, file in DiffCard(file: file) } }
            } else {
                CodeCard(language: language, text: text)
            }
        case .table(let header, let rows):
            TableCard(header: header, rows: rows)
        case .rule:
            Divider()
        }
    }

    static func font(_ level: Int) -> Font {
        switch level {
        case 1: return .title2
        case 2: return .title3
        case 3: return .headline
        default: return .subheadline
        }
    }
}

/// Header strip shared by all cards: title, optional detail, trailing controls.
struct CardHeader<Trailing: View>: View {
    let title: String
    var detail: String?
    var monospacedTitle = false
    @ViewBuilder var trailing: Trailing

    private var heading: some View {
        HStack(spacing: 8) {
            Text(title)
                .font(monospacedTitle ? .system(.caption, design: .monospaced).weight(.semibold) : .caption.weight(.semibold))
                .lineLimit(1)
            if let detail { Text(detail).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
        }
    }

    var body: some View {
        // One row when it fits; on a narrow card the controls drop below the title.
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { heading; Spacer(minLength: 8); trailing.fixedSize() }
            VStack(alignment: .leading, spacing: 6) {
                heading
                HStack { Spacer(minLength: 0); trailing.fixedSize() }
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(.quaternary.opacity(0.7))
    }
}

struct CopyButton: View {
    let text: String
    var title = "Copy"
    @State private var copied = false

    var body: some View {
        Button {
            Clipboard.copy(text)
            copied = true
            Task { try? await Task.sleep(nanoseconds: 1_500_000_000); copied = false }
        } label: {
            Text(copied ? "Copied" : title).font(.caption)
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
        .help("Copy")
    }
}

extension View {
    /// Hairline rounded card, like a grouped inset surface.
    func cardSurface() -> some View {
        background(.quaternary.opacity(0.28))
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(.quaternary))
    }
}

struct CodeCard: View {
    let language: String
    let text: String

    var body: some View {
        VStack(spacing: 0) {
            CardHeader(title: language.isEmpty ? "code" : language, monospacedTitle: true) { CopyButton(text: text) }
            ScrollView(.horizontal) {
                Text(Syntax.highlight(text, language: language))
                    .font(.system(.callout, design: .monospaced))
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(.black.opacity(0.16))
        }
        .cardSurface()
    }
}

struct TableCard: View {
    let header: [String]
    let rows: [[String]]

    var body: some View {
        VStack(spacing: 0) {
            CardHeader(title: "Table", detail: "\(rows.count) row\(rows.count == 1 ? "" : "s")") {
                CopyButton(text: tsv)
            }
            ScrollView(.horizontal) {
                Grid(alignment: .leading, horizontalSpacing: 20, verticalSpacing: 0) {
                    GridRow {
                        ForEach(Array(header.enumerated()), id: \.offset) { _, cell in
                            Text(Markdown.inline(cell)).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 6)
                    Divider().gridCellUnsizedAxes(.horizontal)
                    ForEach(Array(rows.enumerated()), id: \.offset) { index, row in
                        GridRow {
                            ForEach(Array(row.enumerated()), id: \.offset) { _, cell in StatusCell(text: cell) }
                        }
                        .padding(.vertical, 5)
                        .background(index.isMultiple(of: 2) ? Color.clear : Color.primary.opacity(0.04))
                    }
                }
                .padding(.horizontal, 10)
                .padding(.bottom, 4)
            }
        }
        .cardSurface()
    }

    private var tsv: String {
        ([header] + rows).map { $0.joined(separator: "\t") }.joined(separator: "\n")
    }
}

/// A table cell; plain words that read as a status get a coloured dot.
private struct StatusCell: View {
    let text: String

    var body: some View {
        if let tone {
            HStack(spacing: 5) {
                Circle().fill(tone).frame(width: 6, height: 6)
                Text(Markdown.inline(text)).foregroundStyle(tone)
            }
        } else {
            Text(Markdown.inline(text)).monospacedDigit()
        }
    }

    private var tone: Color? {
        let word = text.lowercased().trimmingCharacters(in: .whitespaces)
        if ["ready", "ok", "pass", "passed", "available", "done", "healthy", "yes", "success"].contains(word) { return .green }
        if ["failed", "fail", "error", "missing", "no", "blocked"].contains(word) { return .red }
        if ["warning", "partial", "pending", "degraded", "not installed"].contains(word) { return .orange }
        return nil
    }
}

/// Mermaid source with a Preview | Code switch. The preview is drawn natively
/// by `MermaidView`; diagram types it cannot draw stay as code.
struct MermaidCard: View {
    let source: String
    @State private var mode = Mode.preview
    @State private var enlarged = false

    enum Mode: String, CaseIterable { case preview = "Preview", code = "Code" }

    private var diagram: FlowDiagram? { FlowDiagram.parse(source) }

    var body: some View {
        VStack(spacing: 0) {
            CardHeader(title: "Mermaid Diagram", detail: diagram == nil ? "preview not available" : nil) {
                HStack(spacing: 6) {
                    if diagram != nil {
                        Picker("View", selection: $mode) {
                            ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                        }
                        .pickerStyle(.segmented).labelsHidden().fixedSize().controlSize(.small)
                    }
                    CopyButton(text: source)
                    if diagram != nil {
                        Button("Quick Look") { enlarged = true }.buttonStyle(.bordered).controlSize(.small).lineLimit(1)
                    }
                }
            }
            if let diagram, mode == .preview {
                ScrollView(.horizontal) { MermaidView(diagram: diagram).padding(16).frame(maxWidth: .infinity) }
                    .background(.black.opacity(0.12))
            } else {
                ScrollView(.horizontal) {
                    Text(source).font(.system(.callout, design: .monospaced)).padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .background(.black.opacity(0.16))
            }
        }
        .cardSurface()
        .sheet(isPresented: $enlarged) {
            if let diagram {
                VStack(alignment: .trailing) {
                    Button("Done") { enlarged = false }.keyboardShortcut(.defaultAction)
                    ScrollView([.horizontal, .vertical]) { MermaidView(diagram: diagram).padding(24) }
                }
                .padding(16)
                .frame(minWidth: 600, minHeight: 360)
            }
        }
    }
}
