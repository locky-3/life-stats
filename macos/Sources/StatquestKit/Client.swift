import Foundation

/// Sends one HTTP request. `URLSession` is the production transport; checks inject fixtures.
///
/// Contract: `request.timeoutInterval` is a limit on the **total** elapsed time of the
/// request. A transport answers or throws (`URLError(.timedOut)`) within it, even when the
/// server keeps the response alive by sending data slowly.
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

/// Ephemeral session: no cookies, credentials or disk cache, and no redirects followed off-host.
public final class URLSessionTransport: NSObject, HTTPTransport, URLSessionTaskDelegate, @unchecked Sendable {
    private let session: URLSession

    public override init() {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 15
        configuration.waitsForConnectivity = false
        session = URLSession(configuration: configuration)
        super.init()
    }

    /// URLSession's own request timeout is an *idle* timeout: it restarts whenever data
    /// arrives, so a response trickling one byte at a time could run indefinitely. The
    /// request is therefore bounded by an absolute monotonic deadline of
    /// `request.timeoutInterval`, fixed when `send` starts (see `bounded`).
    public func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let clock = ContinuousClock()
        let deadline = clock.now.advanced(by: .seconds(request.timeoutInterval))
        return try await Self.bounded(until: deadline, clock: clock) {
            let (data, response) = try await self.session.data(for: request, delegate: self)
            guard let http = response as? HTTPURLResponse else { throw ClientError.invalidResponse }
            return (data, http)
        }
    }

    /// Runs `operation` against an absolute deadline on `clock`. If the timer wins, the
    /// operation is cancelled and the call throws `URLError(.timedOut)`. A result that
    /// completed at or after the deadline is discarded as well: the timer and the operation
    /// race, and a late result must never count as an answer within the limit.
    ///
    /// The default timer sleeps until the instant with zero tolerance. A default-tolerance
    /// sleep may fire late (macOS coalesces timers by about 10% of the interval), which let a
    /// response through after its total timeout. Checks inject a timer that never fires.
    public static func bounded<T: Sendable>(
        until deadline: ContinuousClock.Instant,
        clock: ContinuousClock = ContinuousClock(),
        timer: (@Sendable (ContinuousClock.Instant) async throws -> Void)? = nil,
        operation: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        try await withThrowingTaskGroup(of: T?.self) { group in
            group.addTask { try await operation() }
            group.addTask {
                if let timer {
                    try await timer(deadline)
                } else {
                    try await Task.sleep(until: deadline, tolerance: .zero, clock: clock)
                }
                return nil
            }
            // Whichever finishes first decides; the other one is cancelled (an unfinished
            // URLSession task is cancelled with it).
            defer { group.cancelAll() }
            guard let first = try await group.next(), let result = first else { throw URLError(.timedOut) }
            guard clock.now < deadline else { throw URLError(.timedOut) }
            return result
        }
    }

    public func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest
    ) async -> URLRequest? {
        nil
    }
}

private let uptimeOrigin = ContinuousClock.now

/// Monotonic time since an arbitrary origin; used for elapsed-time deadlines (never wall time,
/// so changing the system clock cannot stretch or cut a deadline). Checks inject a fake.
public typealias Uptime = @Sendable () -> Duration

public let systemUptime: Uptime = { ContinuousClock.now - uptimeOrigin }

/// Typed client for the Statquest API on a loopback server. It never sends credentials:
/// connector secrets stay in the server's `.env`.
public struct Client: Sendable {
    public let server: ServerAddress
    private let transport: any HTTPTransport
    private let sleep: @Sendable (Duration) async throws -> Void
    private let uptime: Uptime

    /// How long `waitForRun` polls by default, measured as elapsed time (history requests
    /// included), not as a number of polls.
    public static let syncDeadline: Duration = .seconds(180)

    /// Longest total time of one request (the transport enforces it; see `HTTPTransport`).
    public static let requestTimeout: Duration = .seconds(15)

    public init(
        server: ServerAddress = .standard,
        transport: any HTTPTransport = URLSessionTransport(),
        sleep: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        uptime: @escaping Uptime = systemUptime
    ) {
        self.server = server
        self.transport = transport
        self.sleep = sleep
        self.uptime = uptime
    }

    public func url(_ path: String, query: [String: String] = [:]) -> URL { server.url(path, query: query) }

    // MARK: Reads

    public func health() async throws -> Health { try await get("health") }
    public func connectors() async throws -> [Connector] { try await get("connectors") }
    public func profile() async throws -> Profile { try await get("connectors/github/profile") }

    public func events(source: String, kind: String, limit: Int) async throws -> [Event] {
        let page: EventsPage = try await get(
            "events", query: ["source": source, "kind": kind, "limit": String(min(max(limit, 1), 500))]
        )
        return page.items
    }

    public func dailyMetrics(source: String, kinds: [String], range: DayRange) async throws -> [Metric] {
        try await get(
            "metrics/daily",
            query: ["source": source, "kinds": kinds.joined(separator: ","), "start": range.start, "end": range.end]
        )
    }

    /// Recent events (per kind) and daily metrics of `source`, read from connector `sourceId`
    /// (the source itself, or `mock` in demo mode).
    public func sourceData(_ source: Source, sourceId: String, range: DayRange) async throws -> SourceData {
        async let metrics = dailyMetrics(source: sourceId, kinds: source.kinds, range: range)
        let events = try await withThrowingTaskGroup(of: [Event].self) { group in
            for kind in source.kinds {
                group.addTask { try await self.events(source: sourceId, kind: kind, limit: source.recentLimit) }
            }
            return try await group.reduce(into: [Event]()) { $0.append(contentsOf: $1) }
        }
        return SourceData(
            range: range,
            events: events.sorted { $0.measuredAt > $1.measuredAt },
            metrics: try await metrics
        )
    }

    /// Image bytes of the GitHub avatar, proxied by the server (the app never contacts GitHub).
    public func avatar(id: Int) async throws -> Data {
        try await send(url("connectors/github/avatar/\(id)"), method: "GET", accept: "image/*")
    }

    // MARK: Sync

    /// The sync history; `timeout` bounds the request's total duration.
    public func runs(_ connectorId: String, limit: Int = 20, timeout: Duration = requestTimeout) async throws
        -> [SyncRun]
    {
        try await get("connectors/\(connectorId)/runs", query: ["limit": String(limit)], timeout: timeout)
    }

    /// Starts a manual pull and returns only after the sync history reports the accepted run
    /// as finished. Throws `syncFailed` for an `error` run and `syncPending` when no terminal
    /// result was seen before `deadline` elapsed or within `attempts` polls.
    @discardableResult
    public func sync(
        _ source: Source, interval: Duration = .seconds(2), deadline: Duration = syncDeadline, attempts: Int = 90
    ) async throws -> SyncRun {
        let runId = try await startSync(source)
        return try await waitForRun(source, id: runId, interval: interval, deadline: deadline, attempts: attempts)
    }

    /// `POST /connectors/{id}/sync`; returns the accepted run id.
    public func startSync(_ source: Source) async throws -> Int {
        let data = try await send(url("connectors/\(source.rawValue)/sync"), method: "POST")
        return try Client.decoder().decode(SyncAccepted.self, from: data).runId
    }

    /// Polls the sync history until run `id` is terminal. A history read that fails after the
    /// run was accepted is retried like a running run: it says nothing about the run itself.
    ///
    /// Polling stops at whichever comes first: `deadline` of elapsed time since the call, or
    /// `attempts` history reads. History requests count against the deadline: no new read
    /// starts once it has passed, the last pause is shortened to end at it, and each read may
    /// take at most the time left before it (and never more than `requestTimeout`); a read
    /// still running then is cut off. The call therefore returns at `deadline` at the latest,
    /// even when the server trickles a response that never completes.
    ///
    /// Throws `syncFailed` for an `error` run, `syncPending` when no terminal status was seen,
    /// and `CancellationError` when the calling task is cancelled.
    public func waitForRun(
        _ source: Source, id: Int, interval: Duration = .seconds(2), deadline: Duration = syncDeadline,
        attempts: Int = 90
    ) async throws -> SyncRun {
        let started = uptime()
        for attempt in 0..<max(attempts, 1) {
            if attempt > 0 {
                let remaining = deadline - (uptime() - started)
                guard remaining > .zero else { break }
                try await sleep(min(interval, remaining))
            }
            let remaining = deadline - (uptime() - started)
            guard remaining > .zero else { break }
            try Task.checkCancellation()
            let history: [SyncRun]
            do {
                history = try await runs(source.rawValue, timeout: min(Client.requestTimeout, remaining))
            } catch {
                try Task.checkCancellation()
                continue
            }
            // A read that completed after the deadline is not an answer within the budget,
            // even when it shows a terminal run: report it as unconfirmed.
            guard uptime() - started <= deadline else { break }
            guard let run = history.first(where: { $0.id == id }) else { continue }
            switch run.status {
            case "ok": return run
            case "error": throw ClientError.syncFailed(run.error)
            default: continue
            }
        }
        throw ClientError.syncPending
    }

    // MARK: Plumbing

    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { input in
            let container = try input.singleValueContainer()
            let raw = try container.decode(String.self)
            if let date = parseTimestamp(raw) { return date }
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Invalid ISO 8601 timestamp")
        }
        return decoder
    }

    /// Pydantic emits `2026-12-05T13:42:12.123456Z` or `...+01:00`; fractions are optional.
    static func parseTimestamp(_ raw: String) -> Date? {
        if let date = try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(raw) { return date }
        if let date = try? Date.ISO8601FormatStyle().parse(raw) { return date }
        // Microsecond precision is not always accepted; trim the fraction to milliseconds.
        guard let dot = raw.firstIndex(of: ".") else { return nil }
        let digits = raw[raw.index(after: dot)...].prefix { $0.isNumber }
        guard digits.count > 3 else { return nil }
        let trimmed = raw[..<dot] + "." + digits.prefix(3) + raw[digits.endIndex...]
        return try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(String(trimmed))
    }

    private func get<T: Decodable>(
        _ path: String, query: [String: String] = [:], timeout: Duration = requestTimeout
    ) async throws -> T {
        let data = try await send(url(path, query: query), method: "GET", timeout: timeout)
        return try Client.decoder().decode(T.self, from: data)
    }

    private func send(
        _ url: URL, method: String, accept: String = "application/json", timeout: Duration = requestTimeout
    ) async throws -> Data {
        guard server.owns(url) else { throw ClientError.refusedURL }
        var request = URLRequest(
            url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout.timeInterval
        )
        request.httpMethod = method
        request.setValue(accept, forHTTPHeaderField: "Accept")
        request.httpShouldHandleCookies = false
        let (data, response) = try await transport.send(request)
        guard (200..<300).contains(response.statusCode) else {
            let message = try? Client.decoder().decode(ServerMessage.self, from: data)
            throw ClientError.http(response.statusCode, message?.detail)
        }
        return data
    }
}

extension Duration {
    /// Seconds as `TimeInterval` (what `URLRequest.timeoutInterval` takes).
    var timeInterval: TimeInterval {
        let parts = components
        return TimeInterval(parts.seconds) + TimeInterval(parts.attoseconds) / 1e18
    }
}
