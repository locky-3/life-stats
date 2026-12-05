import Foundation

extension Calendar {
    /// Gregorian calendar fixed to UTC, used for server-provided `yyyy-MM-dd` days.
    public static var gmt: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        calendar.firstWeekday = 2
        return calendar
    }
}

/// Helpers for the server's ISO calendar days (`yyyy-MM-dd`).
public enum ISODay {
    public static func string(from date: Date, in zone: TimeZone) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }

    /// Midnight UTC of the given day, convenient as a chart x-value rendered in GMT.
    public static func date(_ day: String) -> Date? {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return Calendar.gmt.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    public static func adding(_ days: Int, to day: String) -> String? {
        guard let date = date(day), let next = Calendar.gmt.date(byAdding: .day, value: days, to: date) else {
            return nil
        }
        return string(from: next, in: .gmt)
    }
}

/// An explicit, inclusive range of server days. Charts always request one so the server never
/// falls back to an implicit default window.
public struct DayRange: Equatable, Sendable {
    public let start: String
    public let end: String

    public init(start: String, end: String) {
        self.start = start
        self.end = end
    }

    /// The `count` days ending with "today" in the server's time zone.
    public static func last(_ count: Int, endingAt now: Date, in zone: TimeZone) -> DayRange {
        let end = ISODay.string(from: now, in: zone)
        return DayRange(start: ISODay.adding(-(max(count, 1) - 1), to: end) ?? end, end: end)
    }

    public var days: [String] {
        var result: [String] = []
        var day = start
        while day <= end, result.count < 1_000 {
            result.append(day)
            guard let next = ISODay.adding(1, to: day) else { break }
            day = next
        }
        return result
    }
}

public struct SeriesPoint: Identifiable, Equatable, Sendable {
    public let day: String
    public let value: Double

    public init(day: String, value: Double) {
        self.day = day
        self.value = value
    }
    public var id: String { day }
    public var date: Date { ISODay.date(day) ?? .distantPast }
}

/// Week-over-week comparison for overview tiles.
public struct Trend: Equatable, Sendable {
    public let recent: Double
    public let previous: Double

    public init(recent: Double, previous: Double) {
        self.recent = recent
        self.previous = previous
    }

    /// Relative change, or nil when there is nothing to compare with.
    public var change: Double? {
        guard previous > 0, previous.isFinite, recent.isFinite else { return nil }
        let change = (recent - previous) / previous
        return change.isFinite ? change : nil
    }
}

extension Array where Element == Metric {
    /// Daily sums for `kind` over every day of `range`, with missing days as zero.
    public func series(_ kind: String, over range: DayRange) -> [SeriesPoint] {
        var sums: [String: Double] = [:]
        for metric in self where metric.kind == kind { sums[metric.day, default: 0] += metric.sum }
        // Adding two huge sums can overflow to infinity; keep every point finite.
        return range.days.map { day in
            let value = sums[day] ?? 0
            return SeriesPoint(day: day, value: value.isFinite ? value : (value > 0 ? .greatestFiniteMagnitude : 0))
        }
    }

    /// Mean daily value of the last `window` days vs. the `window` days before, using only
    /// days present in `range`. Days without data count as zero.
    public func trend(_ kind: String, over range: DayRange, window: Int = 7) -> Trend {
        let points = series(kind, over: range)
        let recent = points.suffix(window)
        let previous = points.dropLast(window).suffix(window)
        func mean(_ slice: ArraySlice<SeriesPoint>) -> Double {
            // Divide first so that a week of huge values cannot overflow the sum.
            slice.isEmpty ? 0 : slice.reduce(0) { $0 + $1.value / Double(slice.count) }
        }
        return Trend(recent: mean(recent), previous: mean(previous))
    }

    /// Number of events of `kind` on `days`, saturating instead of overflowing.
    public func count(_ kind: String, days: Set<String>) -> Int {
        reduce(0) { total, metric in
            guard metric.kind == kind, days.contains(metric.day) else { return total }
            let (sum, overflow) = total.addingReportingOverflow(Swift.max(metric.count, 0))
            return overflow ? Int.max : sum
        }
    }

    /// Most recent day that has data for `kind`.
    public func latest(_ kind: String) -> Metric? {
        filter { $0.kind == kind && $0.count > 0 }.max { $0.day < $1.day }
    }
}

/// Reference model of the sleep recipe in `docs/macos/apple-health-shortcuts.md`. The app does
/// not send sleep itself; checks use this to prove the documented window construction.
///
/// The window for wake-up day *D* runs from local 12:00 on *D − 1* to local 12:00 on *D*. Both
/// ends are built from calendar date components (year, month, day, hour 12), **not** as
/// midnight ± 12 hours: on a daylight-saving day midnight + 12 h is 11:00 or 13:00, which makes
/// neighbouring windows overlap or leave a gap. Built from components, window *D*'s end and
/// window *D + 1*'s start are the same instant (23 h long on spring-forward days, 25 h on
/// fall-back days), so windows neither overlap nor leave a gap.
///
/// The recipe selects samples with two **strict** filters (*End Date is after* `Window start`
/// and *is before* `Window end`; see `counts(sampleEnd:in:)`). A sample end strictly between
/// two boundaries therefore falls in exactly one window, while one ending exactly on a
/// boundary (local 12:00:00) falls in none: it is skipped, never counted twice.
public enum SleepWindow {
    /// Local 12:00 on calendar day `day` (`year`, `month`, `day` components) in `zone`.
    public static func noon(_ day: DateComponents, in zone: TimeZone) -> Date? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        var parts = DateComponents(year: day.year, month: day.month, day: day.day)
        parts.hour = 12
        return calendar.date(from: parts)
    }

    /// The guide's sample filter: *End Date* **is after** the window start **and is before**
    /// its end, both strict (an open interval, unlike `DateInterval.contains`).
    public static func counts(sampleEnd end: Date, in window: DateInterval) -> Bool {
        window.start < end && end < window.end
    }

    /// The window whose wake-up day is the local calendar day containing `date`.
    public static func window(endingOnDayOf date: Date, in zone: TimeZone) -> DateInterval? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let today = calendar.dateComponents([.year, .month, .day], from: date)
        // Noon exists on every day (transitions happen at night), so stepping back one calendar
        // day from noon lands on the previous date.
        guard let end = noon(today, in: zone),
              let previous = calendar.date(byAdding: .day, value: -1, to: end),
              let start = noon(calendar.dateComponents([.year, .month, .day], from: previous), in: zone),
              start < end
        else { return nil }
        return DateInterval(start: start, end: end)
    }
}
