import SwiftUI

/// What the office has said, grouped by the two participants of each message. The server keeps no
/// thread list, so this is built here from the messages that were loaded and says so.
struct ConversationsView: View {
    @Bindable var feed: OfficeFeed
    @State private var filter = ""

    private var threads: [MeshThread] { MeshThreads.group(feed.messages, matching: filter) }

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 0) {
                list.frame(width: 320)
                Divider()
                detail
            }
            .frame(minWidth: 760)
            NavigationStack {
                list.navigationDestination(item: $feed.selectedThread) { id in
                    if let thread = threads.first(where: { $0.id == id }) { ThreadView(feed: feed, thread: thread) }
                }
                .navigationTitle("Conversations")
                #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
                #endif
            }
        }
    }

    private var list: some View {
        VStack(spacing: 0) {
            TextField("Search messages and agents", text: $filter)
                .textFieldStyle(.roundedBorder)
                .padding(10)
            List(selection: $feed.selectedThread) {
                ForEach(threads) { thread in
                    Row(thread: thread).tag(thread.id)
                }
            }
            .listStyle(.plain)
            .overlay {
                if threads.isEmpty {
                    Text(feed.messages.isEmpty ? "No messages yet" : "Nothing matches").font(.callout).foregroundStyle(.tertiary)
                }
            }
            Divider()
            HStack(spacing: 8) {
                Text("Loaded messages only (last \(feed.messages.count))").font(.caption2).foregroundStyle(.tertiary)
                if feed.hasOlder { Button("Load older") { feed.loadOlder() }.font(.caption2) }
            }
            .padding(6)
        }
    }

    @ViewBuilder
    private var detail: some View {
        if let id = feed.selectedThread, let thread = threads.first(where: { $0.id == id }) {
            ThreadView(feed: feed, thread: thread)
        } else {
            Text("Select a conversation").foregroundStyle(.tertiary).frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private struct Row: View {
        let thread: MeshThread

        var body: some View {
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(thread.title).font(.callout.weight(.semibold)).lineLimit(1)
                    Spacer()
                    if let ts = thread.last?.ts { Text(BoardView.ago(ts)).font(.caption2).foregroundStyle(.tertiary) }
                }
                Text(thread.last?.text.replacingOccurrences(of: "\n", with: " ") ?? "").font(.caption).foregroundStyle(.secondary).lineLimit(2)
            }
            .padding(.vertical, 3)
            .accessibilityElement(children: .combine)
        }
    }
}

private struct ThreadView: View {
    let feed: OfficeFeed
    let thread: MeshThread

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    ForEach(thread.messages) { message in
                        Bubble(message: message, state: feed.deliveries[message.streamID])
                            .id(message.id)
                            .task(id: feed.deliveries[message.streamID]) {
                                if message.source == "api" { await feed.delivery(of: message.streamID) }
                            }
                    }
                }
                .padding(14)
            }
            .defaultScrollAnchor(.bottom)
            .onChange(of: thread.messages.last?.id) { _, last in
                if let last { withAnimation { proxy.scrollTo(last, anchor: .bottom) } }
            }
        }
        .navigationTitle(thread.title)
    }

    private struct Bubble: View {
        let message: MeshMessage
        let state: String?

        var body: some View {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text("\(MeshThread.label(message.source)) → \(MeshThread.label(message.destination))")
                        .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    if let ts = message.ts { Text(ts, style: .time).font(.caption2).foregroundStyle(.tertiary) }
                    if let state { DeliveryChip(state: state) }
                }
                Text(message.text)
                    .font(.callout)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 10))
            }
            .accessibilityElement(children: .combine)
        }
    }
}

/// Custody as the office reports it: delivered means delivered, not read or answered.
struct DeliveryChip: View {
    let state: String

    var body: some View {
        Text(state)
            .font(.caption2.weight(.semibold))
            .foregroundStyle(color)
            .padding(.horizontal, 6).padding(.vertical, 1)
            .background(color.opacity(0.15), in: Capsule())
    }

    private var color: Color {
        switch state {
        case "delivered": return .green
        case "failed": return .red
        case "unresolved", "partial": return .orange
        default: return .secondary
        }
    }
}

/// Watchdog alerts, newest first. Read-only; opening the view marks what is listed as seen. blocked and
/// stalled alerts are never cleared by the office, so each shows its age and the agent's current state.
struct AlertsView: View {
    let feed: OfficeFeed

    var body: some View {
        List(feed.alerts) { alert in
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(alert.kind).font(.caption2.weight(.semibold)).foregroundStyle(color(alert))
                        .padding(.horizontal, 7).padding(.vertical, 2).background(color(alert).opacity(0.15), in: Capsule())
                    if let subject = alert.subject, !subject.isEmpty { Text(subject).font(.callout.weight(.semibold)) }
                    Spacer()
                    if let ts = alert.ts { Text(BoardView.ago(ts)).font(.caption2).foregroundStyle(.tertiary) }
                }
                Text(alert.sentence()).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                if let agent = alert.agent, let live = feed.roster.first(where: { $0.name == agent }), alert.kind != "credential" {
                    Text("\(agent) now: \(live.presenceWord)").font(.caption2).foregroundStyle(.tertiary)
                }
            }
            .padding(.vertical, 3)
            .accessibilityElement(children: .combine)
        }
        .listStyle(.plain)
        .overlay {
            if feed.alerts.isEmpty { Text("No alerts").font(.callout).foregroundStyle(.tertiary) }
        }
        .task(id: feed.alerts.count) { feed.markAlertsRead() }
    }

    private func color(_ alert: MeshAlert) -> Color {
        switch alert.kind {
        case "blocked": return .red
        case "stalled": return .orange
        case "credential": return ["expired", "absent"].contains(alert.status ?? "") ? .red : (alert.status == "present" ? .green : .orange)
        default: return .secondary
        }
    }
}
