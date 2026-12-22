import SwiftUI

/// The flowchart subset of Mermaid (`graph` / `flowchart`, nodes with labels,
/// arrows with optional labels), drawn natively. Everything else is not
/// previewed: nothing here runs script or loads anything.
struct FlowDiagram {
    struct Node: Identifiable {
        let id: String
        var label: String
    }

    struct Edge {
        let from: String
        let to: String
        var label: String?
    }

    var nodes: [Node] = []
    var edges: [Edge] = []
    var horizontal = false
    var reversed = false

    static func parse(_ source: String) -> FlowDiagram? {
        var statements = [String]()
        for rawLine in source.replacingOccurrences(of: "\r", with: "").components(separatedBy: "\n") {
            let line = rawLine.components(separatedBy: "%%")[0].trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            statements += line.components(separatedBy: ";").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        }
        guard let header = statements.first else { return nil }
        let words = header.split(separator: " ").map(String.init)
        guard let kind = words.first?.lowercased(), kind == "graph" || kind == "flowchart" else { return nil }
        var diagram = FlowDiagram()
        let direction = (words.count > 1 ? words[1] : "TD").uppercased()
        diagram.horizontal = direction == "LR" || direction == "RL"
        diagram.reversed = direction == "RL" || direction == "BT"

        let ignored = ["subgraph", "end", "style", "classdef", "class", "linkstyle", "click", "direction"]
        for statement in statements.dropFirst() {
            if ignored.contains(where: { statement.lowercased().hasPrefix($0) }) { continue }
            diagram.read(statement)
        }
        return diagram.nodes.count >= 2 && diagram.nodes.count <= 40 && !diagram.edges.isEmpty ? diagram : nil
    }

    private mutating func node(_ id: String, _ label: String?) {
        if let index = nodes.firstIndex(where: { $0.id == id }) {
            if let label, !label.isEmpty { nodes[index].label = label }
        } else {
            nodes.append(Node(id: id, label: label?.isEmpty == false ? label! : id))
        }
    }

    /// One statement: `A[Text] -->|label| B --> C`.
    private mutating func read(_ statement: String) {
        let characters = Array(statement)
        var index = 0
        var previous: String?
        var pendingLabel: String?

        func skipSpaces() { while index < characters.count, characters[index] == " " { index += 1 } }

        while index < characters.count {
            skipSpaces()
            guard index < characters.count else { break }
            // A node: id plus optional bracketed label.
            let start = index
            while index < characters.count, characters[index].isLetter || characters[index].isNumber || characters[index] == "_" { index += 1 }
            guard index > start else { return }
            let id = String(characters[start..<index])
            var label: String?
            if index < characters.count, "[({".contains(characters[index]) {
                var depth = 0
                var end = index
                while end < characters.count {
                    if "[({".contains(characters[end]) { depth += 1 }
                    if ")]}".contains(characters[end]) { depth -= 1; if depth == 0 { break } }
                    end += 1
                }
                let inner = String(characters[(index + 1)..<min(end, characters.count)])
                    .trimmingCharacters(in: CharacterSet(charactersIn: "[](){}/\\ \""))
                label = inner.replacingOccurrences(of: "<br/>", with: " ").replacingOccurrences(of: "<br>", with: " ")
                index = min(end + 1, characters.count)
            }
            node(id, label)
            if let previous { edges.append(Edge(from: previous, to: id, label: pendingLabel)) }
            previous = id
            pendingLabel = nil

            skipSpaces()
            guard index < characters.count else { break }
            // An arrow: dashes/equals/dots, optional |label| or text between, optional head.
            let arrowStart = index
            while index < characters.count, "-=.>xo<".contains(characters[index]) { index += 1 }
            guard index > arrowStart else { return }
            skipSpaces()
            if index < characters.count, characters[index] == "|" {
                var end = index + 1
                while end < characters.count, characters[end] != "|" { end += 1 }
                pendingLabel = String(characters[(index + 1)..<min(end, characters.count)]).trimmingCharacters(in: CharacterSet(charactersIn: "\" "))
                index = min(end + 1, characters.count)
            } else if characters[arrowStart..<index].filter({ $0 == "-" || $0 == "=" }).count == 2,
                      !characters[arrowStart..<index].contains(">"), index < characters.count {
                // `-- text -->`
                var end = index
                while end < characters.count, !"-=".contains(characters[end]) { end += 1 }
                pendingLabel = String(characters[index..<end]).trimmingCharacters(in: .whitespaces)
                index = end
                while index < characters.count, "-=.>".contains(characters[index]) { index += 1 }
            }
        }
    }
}

/// Layered layout: a node sits one layer after its latest predecessor.
struct FlowLayout {
    struct Placed { let node: FlowDiagram.Node; let rect: CGRect; let layer: Int }

    let placed: [Placed]
    let size: CGSize
    let layers: Int

    init(_ diagram: FlowDiagram) {
        // Back edges (loops such as "No" returning to an earlier step) are drawn but do not push nodes
        // to later layers: find them with a depth-first walk in reading order.
        var forward = [FlowDiagram.Edge]()
        var state = [String: Int]()   // 1 on the stack, 2 done
        func walk(_ id: String) {
            state[id] = 1
            for edge in diagram.edges where edge.from == id && edge.from != edge.to {
                if state[edge.to] == 1 { continue }
                forward.append(edge)
                if state[edge.to] == nil { walk(edge.to) }
            }
            state[id] = 2
        }
        for node in diagram.nodes where state[node.id] == nil { walk(node.id) }

        var layer = [String: Int]()
        for node in diagram.nodes { layer[node.id] = 0 }
        for _ in 0..<diagram.nodes.count {
            var changed = false
            for edge in forward {
                let next = (layer[edge.from] ?? 0) + 1
                if next > (layer[edge.to] ?? 0) { layer[edge.to] = next; changed = true }
            }
            if !changed { break }
        }
        let count = (layer.values.max() ?? 0) + 1
        var columns = [[FlowDiagram.Node]](repeating: [], count: count)
        for node in diagram.nodes { columns[layer[node.id] ?? 0].append(node) }

        let gapMain: CGFloat = 70
        let gapCross: CGFloat = 18
        let height: CGFloat = 46
        func width(_ node: FlowDiagram.Node) -> CGFloat { min(240, max(110, CGFloat(node.label.count) * 7 + 28)) }

        var result = [Placed]()
        var total = CGSize.zero
        if diagram.horizontal {
            let columnWidth = columns.map { $0.map(width).max() ?? 0 }
            let tallest = columns.map { CGFloat($0.count) * height + CGFloat(max($0.count - 1, 0)) * gapCross }.max() ?? height
            var x: CGFloat = 0
            for (index, column) in columns.enumerated() {
                let total = CGFloat(column.count) * height + CGFloat(max(column.count - 1, 0)) * gapCross
                var y = (tallest - total) / 2
                for node in column {
                    result.append(Placed(node: node, rect: CGRect(x: x + (columnWidth[index] - width(node)) / 2, y: y, width: width(node), height: height), layer: index))
                    y += height + gapCross
                }
                x += columnWidth[index] + gapMain
            }
            total = CGSize(width: max(x - gapMain, 1), height: tallest)
        } else {
            let rowWidth = columns.map { column in column.map(width).reduce(0, +) + CGFloat(max(column.count - 1, 0)) * gapCross }
            let widest = rowWidth.max() ?? 1
            var y: CGFloat = 0
            for (index, column) in columns.enumerated() {
                var x = (widest - rowWidth[index]) / 2
                for node in column {
                    result.append(Placed(node: node, rect: CGRect(x: x, y: y, width: width(node), height: height), layer: index))
                    x += width(node) + gapCross
                }
                y += height + gapMain / 1.6
            }
            total = CGSize(width: widest, height: max(y - gapMain / 1.6, 1))
        }
        if diagram.reversed {
            result = result.map { item in
                var rect = item.rect
                if diagram.horizontal { rect.origin.x = total.width - rect.maxX } else { rect.origin.y = total.height - rect.maxY }
                return Placed(node: item.node, rect: rect, layer: item.layer)
            }
        }
        placed = result
        size = total
        layers = count
    }
}

struct MermaidView: View {
    let diagram: FlowDiagram

    var body: some View {
        let layout = FlowLayout(diagram)
        let layers = Dictionary(uniqueKeysWithValues: layout.placed.map { ($0.node.id, $0.layer) })
        let isBack: (FlowDiagram.Edge) -> Bool = { (layers[$0.to] ?? 0) < (layers[$0.from] ?? 0) }
        let loops = diagram.edges.contains(where: isBack)
        let extra: CGFloat = loops ? 44 : 0
        Canvas { context, _ in
            let rects = Dictionary(uniqueKeysWithValues: layout.placed.map { ($0.node.id, $0.rect) })
            for edge in diagram.edges {
                guard let from = rects[edge.from], let to = rects[edge.to], edge.from != edge.to else { continue }
                var line = Path()
                var start: CGPoint
                var end: CGPoint
                var label: CGPoint
                var angle: CGFloat
                if isBack(edge) {
                    // A step that returns to an earlier one runs around the nodes, so it never overlaps the forward arrows.
                    if diagram.horizontal {
                        start = CGPoint(x: from.midX, y: from.maxY)
                        end = CGPoint(x: to.midX, y: to.maxY)
                        let control = CGPoint(x: (start.x + end.x) / 2, y: max(from.maxY, to.maxY) + 44)
                        line.move(to: start)
                        line.addQuadCurve(to: end, control: control)
                        label = CGPoint(x: control.x, y: max(from.maxY, to.maxY) + 26)
                        angle = atan2(end.y - control.y, end.x - control.x)
                    } else {
                        start = CGPoint(x: from.maxX, y: from.midY)
                        end = CGPoint(x: to.maxX, y: to.midY)
                        let control = CGPoint(x: max(from.maxX, to.maxX) + 44, y: (start.y + end.y) / 2)
                        line.move(to: start)
                        line.addQuadCurve(to: end, control: control)
                        label = CGPoint(x: max(from.maxX, to.maxX) + 24, y: control.y)
                        angle = atan2(end.y - control.y, end.x - control.x)
                    }
                } else {
                    let points = Self.anchors(from, to, horizontal: diagram.horizontal)
                    start = points.0
                    end = points.1
                    line.move(to: start)
                    line.addLine(to: end)
                    label = CGPoint(x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 - 9)
                    angle = atan2(end.y - start.y, end.x - start.x)
                }
                context.stroke(line, with: .color(.accentColor.opacity(0.8)), lineWidth: 1.4)
                var head = Path()
                head.move(to: end)
                head.addLine(to: CGPoint(x: end.x - 8 * cos(angle - .pi / 7), y: end.y - 8 * sin(angle - .pi / 7)))
                head.addLine(to: CGPoint(x: end.x - 8 * cos(angle + .pi / 7), y: end.y - 8 * sin(angle + .pi / 7)))
                head.closeSubpath()
                context.fill(head, with: .color(.accentColor.opacity(0.9)))
                if let text = edge.label, !text.isEmpty {
                    context.draw(Text(text).font(.system(size: 9, design: .monospaced)).foregroundStyle(.secondary), at: label)
                }
            }
            for item in layout.placed {
                let tint: Color = item.layer == 0 ? .accentColor : (item.layer == layout.layers - 1 ? .green : .secondary)
                let shape = Path(roundedRect: item.rect, cornerRadius: 10)
                context.fill(shape, with: .color(tint.opacity(0.14)))
                context.stroke(shape, with: .color(tint.opacity(0.7)), lineWidth: 1)
                context.draw(Text(item.node.label).font(.system(size: 12, weight: .semibold)), at: CGPoint(x: item.rect.midX, y: item.rect.midY))
            }
        }
        .frame(width: layout.size.width + (diagram.horizontal ? 0 : extra), height: layout.size.height + (diagram.horizontal ? extra : 0))
        .accessibilityLabel("Diagram with \(diagram.nodes.count) nodes")
    }

    private static func anchors(_ from: CGRect, _ to: CGRect, horizontal: Bool) -> (CGPoint, CGPoint) {
        if horizontal {
            return from.midX <= to.midX
                ? (CGPoint(x: from.maxX, y: from.midY), CGPoint(x: to.minX, y: to.midY))
                : (CGPoint(x: from.minX, y: from.midY), CGPoint(x: to.maxX, y: to.midY))
        }
        return from.midY <= to.midY
            ? (CGPoint(x: from.midX, y: from.maxY), CGPoint(x: to.midX, y: to.minY))
            : (CGPoint(x: from.midX, y: from.minY), CGPoint(x: to.midX, y: to.maxY))
    }
}
