import SwiftUI

extension MeshAgent {
    /// What the right half of the pill says for this colleague.
    var pillState: PillState {
        if paused { return .stalled }
        switch presence {
        case "working": return .working
        case "idle": return .idle
        default: return .unknown
        }
    }

    var presenceWord: String {
        if paused { return "paused" }
        switch presence {
        case "working", "idle": return presence
        default: return "unknown"
        }
    }
}

/// Office views other than a chat: today the ticket board.
struct OfficeSections: View {
    let model: AppModel

    var body: some View {
        if model.office != nil {
            VStack(alignment: .leading, spacing: 6) {
                Text("OFFICE").font(.caption.weight(.semibold)).foregroundStyle(.tertiary).padding(.horizontal, 4)
                VStack(spacing: 0) {
                    ForEach(Array(OfficeSection.allCases.filter(model.offers).enumerated()), id: \.element) { index, section in
                        if index > 0 { Divider() }
                        Button { model.section = section } label: {
                            HStack(spacing: 8) {
                                Image(systemName: section.symbol).frame(width: 20)
                                Text(section == .chat ? "Chat with \(model.agentName)" : section.title)
                                Spacer()
                                if section == .alerts, let unread = model.officeFeed?.unreadAlerts, unread > 0 {
                                    Text("\(unread)").font(.caption2.weight(.bold)).foregroundStyle(.white)
                                        .padding(.horizontal, 6).padding(.vertical, 1).background(.red, in: Capsule())
                                        .accessibilityLabel("\(unread) new alerts")
                                }
                                if model.section == section { Circle().fill(Color.accentColor).frame(width: 6, height: 6) }
                            }
                            .font(.callout.weight(model.section == section ? .semibold : .regular))
                            .frame(minHeight: 40)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(model.section == section ? .isSelected : [])
                    }
                }
                .groupSurface()
            }
        }
    }
}

/// The colleagues of the office with live presence. Tapping one opens a direct chat with it in the
/// same conversation view.
struct OfficeRoster: View {
    let model: AppModel

    var body: some View {
        if let office = model.office, let feed = model.officeFeed {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("AGENTS").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
                    Spacer()
                    Text(office.name).font(.caption2).foregroundStyle(.tertiary).lineLimit(1)
                }
                .padding(.horizontal, 4)
                VStack(spacing: 0) {
                    ForEach(Array(feed.colleagues.enumerated()), id: \.element.name) { index, agent in
                        if index > 0 { Divider() }
                        Button { model.openChat(with: agent.name) } label: { Row(agent: agent, selected: agent.name == model.agentName) }
                            .buttonStyle(.plain)
                    }
                }
                .groupSurface()
            }
        }
    }

    private struct Row: View {
        let agent: MeshAgent
        let selected: Bool

        var body: some View {
            HStack(spacing: 10) {
                HUIPill(material: .matte, cli: agent.cli, state: agent.pillState, face: false).frame(width: 34)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text(agent.name).font(.callout.weight(selected ? .semibold : .regular))
                        if agent.isLead {
                            Text("LEAD").font(.caption2.weight(.bold)).foregroundStyle(Color.accentColor)
                                .padding(.horizontal, 5).padding(.vertical, 1)
                                .background(Color.accentColor.opacity(0.15), in: Capsule())
                        }
                    }
                    Text([agent.cli, agent.presenceWord].compactMap { $0 }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer(minLength: 4)
                if selected { Image(systemName: "bubble.left.fill").font(.caption).foregroundStyle(Color.accentColor) }
                else { Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary) }
            }
            .padding(.vertical, 6)
            .padding(.horizontal, 6)
            .frame(minHeight: 44)
            .background {
                if selected {
                    RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Tokens.accent.opacity(0.12))
                        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Tokens.accent.opacity(0.4), lineWidth: 0.8))
                }
            }
            .contentShape(Rectangle())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(agent.name)\(agent.isLead ? ", lead" : ""), \(agent.presenceWord)\(selected ? ", open" : "")")
            .accessibilityHint(selected ? "" : "Opens a direct chat")
        }
    }
}
