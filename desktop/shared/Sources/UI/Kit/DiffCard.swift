import SwiftUI

/// A unified diff as a card: file name, +N / -M badges, numbered green and red lines, Copy Patch.
struct DiffCard: View {
    let file: DiffFile
    @State private var expanded = false
    private static let preview = 18

    private var shown: [DiffLine] { expanded ? file.lines : Array(file.lines.prefix(Self.preview)) }
    private var hidden: Int { file.lines.count - shown.count }

    var body: some View {
        VStack(spacing: 0) {
            CardHeader(title: file.title, monospacedTitle: true) {
                HStack(spacing: 6) {
                    DiffBadge(count: file.added, added: true)
                    DiffBadge(count: file.removed, added: false)
                    CopyButton(text: file.patch, title: "Copy Patch")
                    if file.lines.count > Self.preview {
                        Button(expanded ? "Collapse" : "Expand") { expanded.toggle() }
                            .buttonStyle(.bordered).controlSize(.small)
                    }
                }
            }
            ScrollView(.horizontal) {
                // The spacer makes the rows at least as wide as the card, so the colour bands run edge to edge.
                ZStack(alignment: .topLeading) {
                    Color.clear.containerRelativeFrame(.horizontal).frame(height: 0)
                    VStack(spacing: 0) {
                        ForEach(Array(shown.enumerated()), id: \.offset) { _, line in
                            DiffRow(line: line, language: file.language)
                        }
                    }
                }
            }
            .background(.black.opacity(0.16))
            if hidden > 0 {
                Text("\(hidden) more line\(hidden == 1 ? "" : "s")").font(.caption).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity).padding(.vertical, 5).background(.quaternary.opacity(0.4))
            }
        }
        .cardSurface()
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Diff for \(file.title), \(file.added) added, \(file.removed) removed")
    }
}

struct DiffBadge: View {
    let count: Int
    let added: Bool

    var body: some View {
        Text((added ? "+" : "−") + "\(count)")
            .font(.caption.weight(.semibold)).monospacedDigit()
            .foregroundStyle(added ? Color.green : Color.red)
            .padding(.horizontal, 8).padding(.vertical, 2)
            .background((added ? Color.green : Color.red).opacity(0.15), in: Capsule())
            .accessibilityLabel("\(count) \(added ? "added" : "removed")")
    }
}

private struct DiffRow: View {
    let line: DiffLine
    let language: String

    private var tint: Color {
        switch line.kind {
        case .added: return .green
        case .removed: return .red
        case .hunk: return .blue
        default: return .clear
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            Text(line.old.map(String.init) ?? "").frame(width: 34, alignment: .trailing)
            Text(line.new.map(String.init) ?? "").frame(width: 34, alignment: .trailing)
            Text(marker).frame(width: 18)
            if line.kind == .hunk {
                Text(line.text).foregroundStyle(Color.blue)
            } else if line.kind == .note {
                Text(line.text).foregroundStyle(.secondary)
            } else {
                Text(language.isEmpty ? AttributedString(line.text) : Syntax.highlight(line.text, language: language))
            }
            Spacer(minLength: 8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .font(.system(.caption, design: .monospaced))
        .foregroundStyle(line.kind == .context ? .primary : .primary)
        .padding(.vertical, 2)
        .background(tint.opacity(line.kind == .hunk ? 0.12 : 0.18))
        .overlay(alignment: .leading) { Rectangle().fill(tint.opacity(line.kind == .context ? 0 : 0.9)).frame(width: 2) }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibility)
    }

    private var marker: String {
        switch line.kind {
        case .added: return "+"
        case .removed: return "−"
        default: return ""
        }
    }

    private var accessibility: String {
        switch line.kind {
        case .added: return "Added: \(line.text)"
        case .removed: return "Removed: \(line.text)"
        case .hunk: return "Hunk \(line.text)"
        default: return line.text
        }
    }
}

/// "Turn Diff · 2 files (+43 / −5)": appears under a reply that has several diffs, and lists them.
struct TurnDiffFooter: View {
    let files: [DiffFile]
    @State private var open = false

    var body: some View {
        let totals = DiffParser.totals(files)
        VStack(spacing: 0) {
            Button { open.toggle() } label: {
                HStack(spacing: 8) {
                    Text("Turn Diff").font(.subheadline.weight(.semibold))
                    Text("\(files.count) files changed in this reply").font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                    Spacer(minLength: 6)
                    DiffBadge(count: totals.added, added: true)
                    DiffBadge(count: totals.removed, added: false)
                    Image(systemName: "chevron.down").font(.caption2).rotationEffect(.degrees(open ? 180 : 0)).foregroundStyle(.secondary)
                }
                .padding(.horizontal, 12).frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Turn diff, \(files.count) files, \(totals.added) added, \(totals.removed) removed")
            .accessibilityHint(open ? "Collapses the file list" : "Shows the changed files")
            if open {
                ForEach(Array(files.enumerated()), id: \.offset) { _, file in
                    Divider()
                    HStack(spacing: 8) {
                        Text(file.title).font(.system(.caption, design: .monospaced)).lineLimit(1).truncationMode(.head)
                        Spacer(minLength: 6)
                        DiffBadge(count: file.added, added: true)
                        DiffBadge(count: file.removed, added: false)
                    }
                    .padding(.horizontal, 12).padding(.vertical, 7)
                }
            }
        }
        .cardSurface()
    }
}
