import Foundation

/// Errors raised by `Client`.
public enum ClientError: Error, Equatable, Sendable {
    /// Non-2xx response with the server's `detail`, when it sent one.
    case http(Int, String?)
    case invalidResponse
    /// The URL was not on the configured loopback server; nothing was sent.
    case refusedURL
    case syncFailed(String?)
    case syncPending
}

/// What went wrong, in the terms the interface distinguishes.
public enum Failure: Equatable, Sendable {
    /// The local server could not be reached (Docker stopped, wrong port, timeout).
    case offline
    /// The connector is disabled or its settings are missing on the server (404/409).
    case unconfigured(String?)
    /// The server is up but an upstream service failed (502), e.g. the GitHub API.
    case upstream(String?)
    /// Anything else: unexpected status, undecodable body, failed sync.
    case failed(String)

    public var message: String {
        switch self {
        case .offline: "The local Statquest server is not reachable."
        case .unconfigured(let detail): detail ?? "The connector is not configured on the server."
        case .upstream(let detail): detail ?? "An upstream service is unavailable."
        case .failed(let detail): detail
        }
    }

    public init(_ error: any Error) {
        switch error {
        case let error as ClientError:
            switch error {
            case .http(404, let detail), .http(409, let detail): self = .unconfigured(detail)
            case .http(502, let detail), .http(503, let detail), .http(504, let detail): self = .upstream(detail)
            case .http(let code, let detail): self = .failed(detail ?? "The server returned HTTP \(code).")
            case .invalidResponse: self = .failed("The server response could not be read.")
            case .refusedURL: self = .failed("Only the local Statquest server can be contacted.")
            case .syncFailed(let detail): self = .failed(detail ?? "The sync finished with an error.")
            case .syncPending: self = .failed("The sync is still running. Check again in a moment.")
            }
        case let error as URLError:
            switch error.code {
            case .cannotConnectToHost, .cannotFindHost, .timedOut, .networkConnectionLost,
                 .notConnectedToInternet, .dnsLookupFailed, .resourceUnavailable, .secureConnectionFailed:
                self = .offline
            default:
                self = .failed(error.localizedDescription)
            }
        case is DecodingError:
            self = .failed("The server response did not match the expected format.")
        default:
            self = .failed(error.localizedDescription)
        }
    }
}

/// How the client reads a source, decided from `/health` and `/connectors`.
public enum SourceMode: Equatable, Sendable {
    /// Read events of this connector id.
    case live
    /// Demo mode with the connector not enabled: read the synthetic `mock` source.
    case demo
    /// Not enabled and no demo data to show.
    case unconfigured(configured: Bool)

    /// The `source` query value to read, or nil when there is nothing to read.
    public func sourceId(for source: Source) -> String? {
        switch self {
        case .live: source.rawValue
        case .demo: "mock"
        case .unconfigured: nil
        }
    }

    /// Demo data never replaces a configured account: an enabled connector always reads its own
    /// events. Apple Health is push-only and enabled by default, so in demo mode it
    /// counts as live only once it has received data.
    public static func resolve(_ source: Source, health: Health, connector: Connector?) -> SourceMode {
        let enabled = connector?.enabled == true
        let hasData = (connector?.eventsTotal ?? 0) > 0
        switch source {
        case .github, .spotify:
            if enabled { return .live }
        case .appleHealth:
            // The push connector is enabled even in demo mode; it is live once data arrived.
            if hasData || (enabled && !health.demoMode) { return .live }
        }
        if health.demoMode { return .demo }
        return .unconfigured(configured: connector?.configured ?? false)
    }
}

/// The state of one section of the interface.
public enum SectionState<Value: Sendable>: Sendable {
    case loading
    case offline
    case unconfigured(String?)
    /// Reachable and configured, but nothing has arrived yet.
    case empty
    case failed(String)
    case ready(Value, demo: Bool)

    public init(failure: Failure) {
        switch failure {
        case .offline: self = .offline
        case .unconfigured(let detail): self = .unconfigured(detail)
        case .upstream(let detail): self = .failed(detail ?? "An upstream service is unavailable.")
        case .failed(let detail): self = .failed(detail)
        }
    }

    public var value: Value? {
        if case .ready(let value, _) = self { return value }
        return nil
    }

    public var isDemo: Bool {
        if case .ready(_, let demo) = self { return demo }
        return false
    }

    /// Short stable name, used by checks and accessibility identifiers.
    public var name: String {
        switch self {
        case .loading: "loading"
        case .offline: "offline"
        case .unconfigured: "unconfigured"
        case .empty: "empty"
        case .failed: "failed"
        case .ready(_, let demo): demo ? "demo" : "ready"
        }
    }
}

/// Events and explicit-range daily metrics of one source.
public struct SourceData: Equatable, Sendable {
    public let range: DayRange
    public let events: [Event]
    public let metrics: [Metric]

    public init(range: DayRange, events: [Event], metrics: [Metric]) {
        self.range = range
        self.events = events
        self.metrics = metrics
    }

    public var isEmpty: Bool { events.isEmpty && metrics.isEmpty }

    public func events(_ kind: String) -> [Event] { events.filter { $0.kind == kind } }

    /// Latest measurement time per kind, so users can tell whether phone sync still works.
    public func latestMeasurement(_ kind: String? = nil) -> Date? {
        events.filter { kind == nil || $0.kind == kind }.map(\.measuredAt).max()
    }
}

extension SectionState where Value == SourceData {
    /// Maps a source read to its section state.
    public static func source(_ data: SourceData, mode: SourceMode) -> SectionState<SourceData> {
        switch mode {
        case .unconfigured: .unconfigured(nil)
        case .demo: data.isEmpty ? .empty : .ready(data, demo: true)
        case .live: data.isEmpty ? .empty : .ready(data, demo: false)
        }
    }
}
