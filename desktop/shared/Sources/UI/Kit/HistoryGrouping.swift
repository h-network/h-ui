import Foundation

/// Groups saved exchanges (newest first) under TODAY / YESTERDAY / EARLIER and words their age compactly.
enum HistoryGrouping {
    enum Day: String, CaseIterable {
        case today = "TODAY", yesterday = "YESTERDAY", earlier = "EARLIER"
    }

    struct Section {
        let day: Day
        let items: [(offset: Int, exchange: Exchange)]
    }

    static func day(of date: Date, now: Date, calendar: Calendar = .current) -> Day {
        if calendar.isDate(date, inSameDayAs: now) { return .today }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) { return .yesterday }
        return .earlier
    }

    /// Sections in display order. Exchanges whose time cannot be read count as earlier.
    static func sections(_ exchanges: [Exchange], now: Date = Date(), calendar: Calendar = .current) -> [Section] {
        var buckets: [Day: [(offset: Int, exchange: Exchange)]] = [:]
        for (offset, exchange) in exchanges.enumerated() {
            let when = Dates.parse(exchange.completedAt)
            buckets[when.map { day(of: $0, now: now, calendar: calendar) } ?? .earlier, default: []].append((offset, exchange))
        }
        return Day.allCases.compactMap { day in buckets[day].map { Section(day: day, items: $0) } }
    }

    /// "now", "2m", "1h", then the weekday-free short date for anything older than a day.
    static func relative(_ stamp: String, now: Date = Date()) -> String {
        guard let date = Dates.parse(stamp) else { return stamp }
        let seconds = now.timeIntervalSince(date)
        if seconds < 60 { return "now" }
        if seconds < 3600 { return "\(Int(seconds / 60))m" }
        if seconds < 86400 { return "\(Int(seconds / 3600))h" }
        return date.formatted(.dateTime.day().month(.abbreviated).hour().minute())
    }
}
