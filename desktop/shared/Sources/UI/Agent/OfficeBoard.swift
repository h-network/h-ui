import SwiftUI

enum OfficeSection: String, CaseIterable, Identifiable {
    case chat, conversations, alerts, board
    var id: String { rawValue }
    var title: String {
        switch self {
        case .chat: return "Chat"
        case .conversations: return "Conversations"
        case .alerts: return "Alerts"
        case .board: return "Ticket Board"
        }
    }
    var symbol: String {
        switch self {
        case .chat: return "bubble.left.and.bubble.right"
        case .conversations: return "text.bubble"
        case .alerts: return "bell.badge"
        case .board: return "rectangle.split.3x1"
        }
    }
}

/// The office's boards. The server has no board events, so the board is read on demand and every 20 s
/// while it is on screen, and says when it last looked.
@MainActor
@Observable
final class BoardModel {
    private(set) var tickets: [MeshTicket] = []
    private(set) var polledAt: Date?
    private(set) var failure: String?
    private(set) var loading = false
    var filter: String?
    @ObservationIgnored private let client: MeshClient

    init(client: MeshClient) { self.client = client }

    var agents: [String] { Array(Set(tickets.map(\.agent))).sorted() }

    /// Open (not done) tickets of one agent; nil until the board has been read.
    func openCount(for agent: String) -> Int? {
        polledAt == nil ? nil : tickets.filter { $0.agent == agent && $0.lane != .done }.count
    }

    func tickets(in lane: TicketLane) -> [MeshTicket] {
        tickets.filter { $0.lane == lane && (filter == nil || $0.agent == filter) }
            .sorted { ($0.laneDate ?? .distantPast) > ($1.laneDate ?? .distantPast) }
    }

    func refresh() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            tickets = MeshBoard.tickets(try await client.json("GET", "/board"))
            polledAt = Date()
            failure = nil
        } catch let error as ControllerError {
            failure = Problem.translate(error).message
        } catch {
            failure = "The board is unavailable."
        }
    }

    /// Runs while the view is on screen: read, wait 20 s, read again.
    func poll() async {
        while !Task.isCancelled {
            await refresh()
            try? await Task.sleep(nanoseconds: 20_000_000_000)
        }
    }
}

struct BoardView: View {
    @Bindable var board: BoardModel
    @State private var lane = TicketLane.doing
    @State private var open: MeshTicket?
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            ViewThatFits(in: .horizontal) {
                columns.frame(minWidth: 920)
                stacked
            }
        }
        // Polls only while the view is on screen and the app is in the foreground.
        .task(id: scenePhase == .active) { if scenePhase == .active { await board.poll() } }
        .sheet(item: $open) { TicketSheet(ticket: $0) }
    }

    private var header: some View {
        HStack(spacing: 10) {
            Picker("Agent", selection: $board.filter) {
                Text("All boards").tag(String?.none)
                ForEach(board.agents, id: \.self) { Text($0).tag(String?.some($0)) }
            }
            .labelsHidden()
            .fixedSize()
            Spacer()
            if let failure = board.failure {
                Label(failure, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.orange).lineLimit(1)
            }
            TimelineView(.periodic(from: .now, by: 5)) { _ in
                Text(board.polledAt.map { "Polled \(Self.ago($0))" } ?? "Not polled yet")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            Button { Task { await board.refresh() } } label: {
                if board.loading { ProgressView().controlSize(.small) } else { Image(systemName: "arrow.clockwise") }
            }
            .keyboardShortcut("r", modifiers: .command)
            .help("Refresh the board")
            .accessibilityLabel("Refresh board")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }

    private var columns: some View {
        HStack(alignment: .top, spacing: 12) {
            ForEach(TicketLane.allCases) { lane in
                VStack(alignment: .leading, spacing: 8) {
                    LaneHeader(lane: lane, count: board.tickets(in: lane).count)
                    ScrollView {
                        LazyVStack(spacing: 8) { cards(for: lane) }
                    }
                }
                .frame(maxWidth: .infinity)
            }
        }
        .padding(14)
    }

    private var stacked: some View {
        VStack(spacing: 10) {
            Picker("Lane", selection: $lane) {
                ForEach(TicketLane.allCases) { Text("\($0.title) \(board.tickets(in: $0).count)").tag($0) }
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, 14).padding(.top, 10)
            ScrollView {
                LazyVStack(spacing: 8) { cards(for: lane) }.padding(.horizontal, 14).padding(.bottom, 14)
            }
            .refreshable { await board.refresh() }
        }
    }

    @ViewBuilder
    private func cards(for lane: TicketLane) -> some View {
        let items = board.tickets(in: lane)
        if items.isEmpty {
            Text("No tickets").font(.callout).foregroundStyle(.tertiary).frame(maxWidth: .infinity).padding(.vertical, 24)
        }
        ForEach(items) { ticket in
            Button { open = ticket } label: { TicketCard(ticket: ticket, showOwner: board.filter == nil) }.buttonStyle(.plain)
        }
    }

    static func ago(_ date: Date) -> String {
        let seconds = Int(Date().timeIntervalSince(date))
        if seconds < 5 { return "just now" }
        if seconds < 60 { return "\(seconds)s ago" }
        if seconds < 3600 { return "\(seconds / 60)m ago" }
        return "\(seconds / 3600)h ago"
    }
}

private struct LaneHeader: View {
    let lane: TicketLane
    let count: Int

    var body: some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 7, height: 7)
            Text(lane.title).font(.subheadline.weight(.semibold))
            Text("\(count)").font(.caption).foregroundStyle(.secondary).monospacedDigit()
            Spacer()
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var color: Color {
        switch lane {
        case .doing: return .blue
        case .todo: return .secondary
        case .hold: return .orange
        case .done: return .green
        }
    }
}

struct PriorityChip: View {
    let priority: String

    var body: some View {
        Text(priority.lowercased())
            .font(.caption2.weight(.semibold))
            .foregroundStyle(color)
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(color.opacity(0.15), in: Capsule())
    }

    private var color: Color {
        switch priority.lowercased() {
        case "high", "urgent", "critical": return .red
        case "low": return .secondary
        default: return .blue
        }
    }
}

private struct TicketCard: View {
    let ticket: MeshTicket
    let showOwner: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(ticket.title).font(.callout.weight(.semibold)).lineLimit(2).multilineTextAlignment(.leading)
            if !ticket.description.isEmpty {
                Text(ticket.description).font(.caption).foregroundStyle(.secondary).lineLimit(2).multilineTextAlignment(.leading)
            }
            HStack(spacing: 6) {
                if let priority = ticket.priority { PriorityChip(priority: priority) }
                if showOwner {
                    HUIPill(material: .matte, cli: "claude", state: stateForLane, face: false).frame(width: 24)
                    Text(ticket.agent).font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 4)
                if let date = ticket.laneDate {
                    Text(BoardView.ago(date)).font(.caption2).foregroundStyle(.tertiary)
                }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Platform.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(.quaternary, lineWidth: 0.5))
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(ticket.title), \(ticket.lane.title), \(ticket.agent)\(ticket.priority.map { ", priority \($0)" } ?? "")")
    }

    private var stateForLane: PillState {
        switch ticket.lane {
        case .doing: return .working
        case .todo: return .unknown
        case .hold: return .stalled
        case .done: return .done
        }
    }
}

struct TicketSheet: View {
    let ticket: MeshTicket
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(ticket.title).font(.headline)
                    LabeledContent("Board", value: ticket.agent)
                    LabeledContent("Lane", value: ticket.lane.title)
                    if let priority = ticket.priority { LabeledContent("Priority") { PriorityChip(priority: priority) } }
                    if let outcome = ticket.outcome { LabeledContent("Outcome", value: outcome) }
                }
                if !ticket.description.isEmpty { Section("Description") { Text(ticket.description).textSelection(.enabled) } }
                if let reason = ticket.holdReason { Section("Hold reason") { Text(reason) } }
                Section("Times") {
                    stamp("Created", ticket.created)
                    stamp("Started", ticket.started)
                    stamp("Held", ticket.held)
                    stamp("Done", ticket.done)
                    if let by = ticket.createdBy { LabeledContent("Created by", value: by) }
                }
                if let authority = ticket.authority { Section("Authority") { Text(authority).textSelection(.enabled) } }
                if !ticket.related.isEmpty { Section("Related") { ForEach(ticket.related, id: \.self) { Text($0).font(.system(.caption, design: .monospaced)) } } }
                if !ticket.notes.isEmpty { Section("Notes") { ForEach(Array(ticket.notes.enumerated()), id: \.offset) { Text($1).textSelection(.enabled) } } }
                Section { Text("Read-only. Tickets are changed by the agents that own them.").font(.caption).foregroundStyle(.secondary) }
            }
            .formStyle(.grouped)
            .navigationTitle("Ticket")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        #if os(macOS)
        .frame(width: 460, height: 520)
        #endif
    }

    @ViewBuilder
    private func stamp(_ title: String, _ date: Date?) -> some View {
        if let date { LabeledContent(title, value: date.formatted(date: .abbreviated, time: .shortened)) }
    }
}
