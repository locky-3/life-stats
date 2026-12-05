import Foundation

public enum Source: String, CaseIterable, Identifiable, Sendable {
    case github, spotify, appleHealth = "apple_health"

    public var id: String { rawValue }
    public var kinds: [String] {
        switch self {
        case .github: ["commit", "pull_request"]
        case .spotify: ["music_listen"]
        case .appleHealth: ["steps", "sleep", "workout"]
        }
    }
}

public struct Health: Decodable, Sendable {
    public let timezone: String
    public let demoMode: Bool
    public let lastRecomputeAt: Date?
}

public struct Connector: Decodable, Identifiable, Sendable {
    public let id: String
    public let enabled: Bool
    public let configured: Bool
    public let lastSyncAt: Date?
    public let lastStatus: String?
    public let lastError: String?
    public let eventsTotal: Int
}

public struct Event: Decodable, Identifiable, Sendable {
    public let source: String
    public let sourceEventId: String
    public let kind: String
    public let ts: Date
    public let endTs: Date?
    public let value: Double
    public let unit: String
    public let attributes: [String: Attribute]
    public var id: String { source + "/" + sourceEventId }

    public enum Attribute: Decodable, Sendable {
        case string(String), other

        public init(from decoder: any Decoder) throws {
            let value = try decoder.singleValueContainer()
            self = (try? value.decode(String.self)).map(Self.string) ?? .other
        }

        public var text: String? {
            guard case .string(let value) = self else { return nil }
            return value
        }
    }
}

public struct Metric: Decodable, Identifiable, Sendable {
    public let day: String
    public let kind: String
    public let unit: String
    public let sum: Double
    public let count: Int
    public var id: String { day + "/" + kind }
}

public struct Profile: Decodable, Sendable {
    public let login: String
    public let name: String?
    public let avatarId: Int?
    public let repositories: [Repository]
    public let totalContributions: Int?
    public let days: [Day]

    public struct Repository: Decodable, Identifiable, Sendable {
        public let name: String
        public let `private`: Bool
        public var id: String { name }
    }

    public struct Day: Decodable, Identifiable, Sendable {
        public let day: String
        public let count: Int
        public var id: String { day }
    }

    public static let demo = Profile(
        login: "statquest-demo",
        name: "Profil demonstracyjny",
        avatarId: nil,
        repositories: [.init(name: "demo/notes", private: false), .init(name: "demo/tools", private: false)],
        totalContributions: 182,
        days: (0..<364).compactMap { offset in
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = .gmt
            guard let date = calendar.date(byAdding: .day, value: offset - 363, to: .now) else { return nil }
            let day = date.formatted(.iso8601.year().month().day().dateSeparator(.dash))
            let count = offset % 7 < 5 ? (offset * 13 + offset / 7) % 4 : 0
            return Day(day: day, count: count)
        }
    )
}

public struct SourceData: Sendable {
    public let events: [Event]
    public let metrics: [Metric]
    public let isDemo: Bool
}

private struct EventsPage: Decodable { let items: [Event] }
private struct Accepted: Decodable { let runId: Int }
private struct Run: Decodable { let id: Int; let status: String; let error: String? }
private struct ServerMessage: Decodable { let detail: String }

public enum ClientError: LocalizedError {
    case http(Int, String?)
    case invalidResponse
    case syncFailed(String?)
    case syncPending

    public var errorDescription: String? {
        switch self {
        case .http(let code, let message): message ?? "Serwer zwrócił błąd HTTP \(code)."
        case .invalidResponse: "Nie można odczytać odpowiedzi serwera."
        case .syncFailed(let message): message ?? "Synchronizacja zakończyła się błędem."
        case .syncPending: "Synchronizacja jeszcze trwa. Sprawdź stan po odświeżeniu."
        }
    }
}

public struct Client: Sendable {
    private let session: URLSession

    public init(session: URLSession = .shared) { self.session = session }

    public func url(_ path: String, query: [String: String] = [:]) -> URL {
        var components = URLComponents()
        components.scheme = "http"
        components.host = "127.0.0.1"
        components.port = 8080
        components.path = "/api/v1/" + path
        if !query.isEmpty {
            components.queryItems = query.sorted(by: { $0.key < $1.key }).map(URLQueryItem.init)
        }
        // The scheme, host and port are fixed. URLComponents encodes the path and query items.
        return components.url!
    }

    public func health() async throws -> Health { try await request("health") }
    public func connectors() async throws -> [Connector] { try await request("connectors") }
    public func profile() async throws -> Profile { try await request("connectors/github/profile") }

    public func source(_ source: Source, demo: Bool) async throws -> SourceData {
        let id = demo ? "mock" : source.rawValue
        async let metrics: [Metric] = request(
            "metrics/daily", query: ["source": id, "kinds": source.kinds.joined(separator: ",")]
        )
        let pages = try await withThrowingTaskGroup(of: [Event].self) { group in
            for kind in source.kinds {
                group.addTask {
                    let page: EventsPage = try await request(
                        "events", query: ["source": id, "kind": kind, "limit": "10"]
                    )
                    return page.items
                }
            }
            return try await group.reduce(into: [Event]()) { $0.append(contentsOf: $1) }
        }
        return try await SourceData(
            events: pages.sorted { ($0.endTs ?? $0.ts) > ($1.endTs ?? $1.ts) },
            metrics: metrics, isDemo: demo
        )
    }

    public func sync(_ source: Source) async throws {
        let accepted: Accepted = try await request("connectors/\(source.rawValue)/sync", method: "POST")
        for _ in 0..<90 {
            let runs: [Run] = try await request(
                "connectors/\(source.rawValue)/runs", query: ["limit": "20"]
            )
            if let run = runs.first(where: { $0.id == accepted.runId }) {
                if run.status == "ok" { return }
                if run.status == "error" { throw ClientError.syncFailed(run.error) }
            }
            try await Task.sleep(for: .seconds(2))
        }
        throw ClientError.syncPending
    }

    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { input in
            let container = try input.singleValueContainer()
            let raw = try container.decode(String.self)
            if let date = (try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(raw))
                ?? (try? Date.ISO8601FormatStyle().parse(raw)) {
                return date
            }
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Invalid ISO 8601 timestamp")
        }
        return decoder
    }

    private func request<T: Decodable>(
        _ path: String, query: [String: String] = [:], method: String = "GET"
    ) async throws -> T {
        var request = URLRequest(url: url(path, query: query), timeoutInterval: 20)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw ClientError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            let message = try? Client.decoder().decode(ServerMessage.self, from: data)
            throw ClientError.http(http.statusCode, message?.detail)
        }
        return try Client.decoder().decode(T.self, from: data)
    }
}
