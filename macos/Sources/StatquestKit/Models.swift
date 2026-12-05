import Foundation

/// The three sources the desktop client presents. Raw values are Statquest connector ids.
public enum Source: String, CaseIterable, Identifiable, Sendable {
    case github, spotify, appleHealth = "apple_health"

    public var id: String { rawValue }

    /// Metric kinds the source contributes, in display order.
    public var kinds: [String] {
        switch self {
        case .github: ["commit", "pull_request"]
        case .spotify: ["music_listen"]
        case .appleHealth: ["steps", "sleep", "workout"]
        }
    }

    /// Sources the user can refresh by hand. Apple Health is push-only.
    public var isPullable: Bool { self != .appleHealth }

    /// Number of recent events fetched per kind.
    public var recentLimit: Int {
        switch self {
        case .spotify: 25
        case .github: 15
        case .appleHealth: 10
        }
    }
}

/// `GET /health`.
public struct Health: Decodable, Equatable, Sendable {
    public let version: String?
    public let timezone: String
    public let demoMode: Bool
    public let lastRecomputeAt: Date?

    public init(version: String? = nil, timezone: String, demoMode: Bool, lastRecomputeAt: Date? = nil) {
        self.version = version
        self.timezone = timezone
        self.demoMode = demoMode
        self.lastRecomputeAt = lastRecomputeAt
    }

    public var timeZone: TimeZone { TimeZone(identifier: timezone) ?? .gmt }
}

/// One row of `GET /connectors`. Secret values are never part of this payload.
public struct Connector: Decodable, Identifiable, Equatable, Sendable {
    public let id: String
    public let displayName: String?
    public let modes: [String]
    public let enabled: Bool
    public let configured: Bool
    public let intervalMinutes: Int?
    public let lastSyncAt: Date?
    public let lastStatus: String?
    public let lastError: String?
    public let eventsTotal: Int

    public init(
        id: String, displayName: String? = nil, modes: [String] = [], enabled: Bool, configured: Bool,
        intervalMinutes: Int? = nil, lastSyncAt: Date? = nil, lastStatus: String? = nil,
        lastError: String? = nil, eventsTotal: Int = 0
    ) {
        self.id = id
        self.displayName = displayName
        self.modes = modes
        self.enabled = enabled
        self.configured = configured
        self.intervalMinutes = intervalMinutes
        self.lastSyncAt = lastSyncAt
        self.lastStatus = lastStatus
        self.lastError = lastError
        self.eventsTotal = eventsTotal
    }
}

/// `EventOut` from `GET /events`.
public struct Event: Decodable, Identifiable, Equatable, Sendable {
    public let source: String
    public let sourceEventId: String
    public let kind: String
    public let ts: Date
    public let endTs: Date?
    public let value: Double
    public let unit: String
    public let attributes: [String: Attribute]
    public let ingestedAt: Date?

    public var id: String { source + "/" + sourceEventId }
    /// The moment a measurement is complete: the end of an interval, otherwise its start.
    /// A period total pushed before its window closes (e.g. "today so far") would end in the
    /// future, so the time the server received it caps the value.
    public var measuredAt: Date {
        let end = endTs ?? ts
        guard let ingestedAt else { return end }
        return min(end, max(ingestedAt, ts))
    }

    public init(
        source: String, sourceEventId: String, kind: String, ts: Date, endTs: Date? = nil,
        value: Double, unit: String, attributes: [String: Attribute] = [:], ingestedAt: Date? = nil
    ) {
        self.source = source
        self.sourceEventId = sourceEventId
        self.kind = kind
        self.ts = ts
        self.endTs = endTs
        self.value = value
        self.unit = unit
        self.attributes = attributes
        self.ingestedAt = ingestedAt
    }

    /// Attribute values are `str | int | float | bool | null`; the client only reads strings.
    public enum Attribute: Decodable, Equatable, Sendable {
        case string(String), number(Double), bool(Bool), null

        public init(from decoder: any Decoder) throws {
            let value = try decoder.singleValueContainer()
            if value.decodeNil() { self = .null }
            else if let bool = try? value.decode(Bool.self) { self = .bool(bool) }
            else if let number = try? value.decode(Double.self) { self = .number(number) }
            else { self = .string(try value.decode(String.self)) }
        }

        public var text: String? {
            guard case .string(let value) = self else { return nil }
            return value
        }
    }
}

public struct EventsPage: Decodable, Sendable {
    public let items: [Event]
    public let nextCursor: String?
}

/// `DailyMetric` from `GET /metrics/daily`. `day` stays an ISO date string (`yyyy-MM-dd`):
/// the server already applied its time zone and day-anchor rules.
public struct Metric: Decodable, Identifiable, Equatable, Sendable {
    public let day: String
    public let kind: String
    public let unit: String
    public let sum: Double
    public let count: Int

    public var id: String { day + "/" + kind }

    public init(day: String, kind: String, unit: String, sum: Double, count: Int = 1) {
        self.day = day
        self.kind = kind
        self.unit = unit
        self.sum = sum
        self.count = count
    }
}

/// `GET /connectors/github/profile`.
public struct Profile: Decodable, Equatable, Sendable {
    public let login: String
    public let name: String?
    public let avatarId: Int?
    public let repositories: [Repository]
    public let totalContributions: Int?
    public let days: [Day]
    /// GitHub reported GraphQL errors next to a usable profile (CONTRACTS.md §11, required).
    /// The other fields hold whatever GitHub did return.
    public let partial: Bool

    public struct Repository: Decodable, Identifiable, Equatable, Sendable {
        public let name: String
        public let `private`: Bool
        public var id: String { name }

        public init(name: String, private isPrivate: Bool) {
            self.name = name
            self.private = isPrivate
        }
    }

    public struct Day: Decodable, Identifiable, Equatable, Sendable {
        public let day: String
        public let count: Int
        public var id: String { day }

        public init(day: String, count: Int) {
            self.day = day
            self.count = count
        }
    }

    public init(
        login: String, name: String?, avatarId: Int?, repositories: [Repository],
        totalContributions: Int?, days: [Day], partial: Bool = false
    ) {
        self.login = login
        self.name = name
        self.avatarId = avatarId
        self.repositories = repositories
        self.totalContributions = totalContributions
        self.days = days
        self.partial = partial
    }

    /// Shown above the card when `partial` is set, while the available fields stay visible.
    public static let incompleteMessage =
        "GitHub returned incomplete data. The fields it did return are shown; missing ones may appear after the next reload."

    public var incompleteNotice: String? { partial ? Self.incompleteMessage : nil }

    /// Explains an empty contribution calendar.
    public var calendarNote: String? {
        guard days.isEmpty else { return nil }
        return partial
            ? "GitHub did not return the contribution calendar this time."
            : "The contribution calendar is not available for this account or token."
    }

    /// Sum of the calendar, saturating instead of overflowing on anomalous counts.
    public var calendarTotal: Int {
        days.reduce(0) { total, day in
            let (sum, overflow) = total.addingReportingOverflow(max(day.count, 0))
            return overflow ? Int.max : sum
        }
    }

    /// Shade 0...4 of a calendar cell relative to the busiest day, computed in floating point so
    /// huge counts never overflow.
    public static func level(count: Int, peak: Int) -> Int {
        guard count > 0 else { return 0 }
        let ratio = Double(count - 1) / Double(max(peak, 1))
        guard ratio.isFinite else { return 4 }
        return min(4, 1 + Int(min(ratio * 4, 4)))
    }

    /// Fixed demonstration profile shown only in demo mode when GitHub is not enabled.
    /// It is deterministic for a given reference date and never replaces a configured account.
    public static func demo(endingAt end: Date = .now) -> Profile {
        let calendar = Calendar.gmt
        let today = calendar.startOfDay(for: end)
        let days = (0..<364).compactMap { offset -> Day? in
            guard let date = calendar.date(byAdding: .day, value: offset - 363, to: today) else { return nil }
            let weekday = calendar.component(.weekday, from: date)
            let count = (weekday == 1 || weekday == 7) ? (offset % 5 == 0 ? 1 : 0) : (offset * 7 + 3) % 6
            return Day(day: ISODay.string(from: date, in: .gmt), count: count)
        }
        return Profile(
            login: "statquest-demo",
            name: "Demo profile",
            avatarId: nil,
            repositories: [
                .init(name: "statquest-demo/notes", private: false),
                .init(name: "statquest-demo/tools", private: false),
                .init(name: "statquest-demo/sandbox", private: true),
            ],
            totalContributions: days.reduce(0) { $0 + $1.count },
            days: days
        )
    }

    public var isDemo: Bool { login == "statquest-demo" && avatarId == nil }
}

/// `SyncRun` from `GET /connectors/{id}/runs`.
public struct SyncRun: Decodable, Identifiable, Equatable, Sendable {
    public let id: Int
    public let connectorId: String
    public let trigger: String
    public let startedAt: Date
    public let finishedAt: Date?
    public let status: String
    public let eventsIngested: Int
    public let error: String?

    public init(
        id: Int, connectorId: String, trigger: String = "manual", startedAt: Date, finishedAt: Date? = nil,
        status: String, eventsIngested: Int = 0, error: String? = nil
    ) {
        self.id = id
        self.connectorId = connectorId
        self.trigger = trigger
        self.startedAt = startedAt
        self.finishedAt = finishedAt
        self.status = status
        self.eventsIngested = eventsIngested
        self.error = error
    }
}

public struct SyncAccepted: Decodable, Sendable {
    public let runId: Int
}

struct ServerMessage: Decodable {
    let detail: String
}
