import Foundation

/// Everything one refresh produced. Each section carries its own state, so one failing
/// read (e.g. the GitHub profile) never hides the others.
public struct Snapshot: Sendable {
    public enum Connection: Equatable, Sendable {
        case connecting
        case online(Health)
        case offline
        case failed(String)
    }

    public var connection: Connection
    public var connectors: [String: Connector]
    public var modes: [Source: SourceMode]
    public var profileMode: ProfileMode?
    public var sources: [Source: SectionState<SourceData>]
    public var profile: SectionState<Profile>
    public var loadedAt: Date?

    public init(
        connection: Connection = .connecting, connectors: [String: Connector] = [:],
        modes: [Source: SourceMode] = [:], profileMode: ProfileMode? = nil,
        sources: [Source: SectionState<SourceData>] = [:],
        profile: SectionState<Profile> = .loading, loadedAt: Date? = nil
    ) {
        self.connection = connection
        self.connectors = connectors
        self.modes = modes
        self.profileMode = profileMode
        self.sources = sources
        self.profile = profile
        self.loadedAt = loadedAt
    }

    public var health: Health? {
        if case .online(let health) = connection { return health }
        return nil
    }

    public var timeZone: TimeZone { health?.timeZone ?? .current }

    public func state(_ source: Source) -> SectionState<SourceData> { sources[source] ?? .loading }

    /// The source shows events the server still stores, but its connector is not enabled, so
    /// nothing new arrives (for example a connector left out of `STATQUEST_CONNECTORS`).
    public func isStoredHistoryOnly(_ source: Source) -> Bool {
        guard modes[source] == .live, source.isPullable else { return false }
        return connectors[source.rawValue]?.enabled != true
    }

    /// Whether the server accepts a manual sync of `source` right now.
    public func canSync(_ source: Source) -> Bool {
        health != nil && SourceMode.canSync(source, connector: connectors[source.rawValue])
    }
}

/// Reads health, connectors, every source and the GitHub profile in parallel.
public struct Loader: Sendable {
    public let client: Client
    public let days: Int

    public init(client: Client, days: Int = 30) {
        self.client = client
        self.days = days
    }

    public func load(now: Date = .now) async -> Snapshot {
        let health: Health
        let connectors: [Connector]
        do {
            async let nextHealth = client.health()
            async let nextConnectors = client.connectors()
            (health, connectors) = try await (nextHealth, nextConnectors)
        } catch {
            let failure = Failure(error)
            let connection: Snapshot.Connection = failure == .offline ? .offline : .failed(failure.message)
            let state = SectionState<SourceData>(failure: failure)
            return Snapshot(
                connection: connection,
                sources: Dictionary(uniqueKeysWithValues: Source.allCases.map { ($0, state) }),
                profile: SectionState(failure: failure)
            )
        }

        let byId = Dictionary(connectors.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let modes = Dictionary(uniqueKeysWithValues: Source.allCases.map {
            ($0, SourceMode.resolve($0, health: health, connector: byId[$0.rawValue]))
        })
        let profileMode = ProfileMode.resolve(health: health, connector: byId[Source.github.rawValue])
        let range = DayRange.last(days, endingAt: now, in: health.timeZone)

        async let profile = loadProfile(mode: profileMode, now: now)
        let sources = await withTaskGroup(of: (Source, SectionState<SourceData>).self) { group in
            for source in Source.allCases {
                let mode = modes[source] ?? .demo
                group.addTask { (source, await loadSource(source, mode: mode, range: range)) }
            }
            return await group.reduce(into: [Source: SectionState<SourceData>]()) { $0[$1.0] = $1.1 }
        }
        return Snapshot(
            connection: .online(health), connectors: byId, modes: modes, profileMode: profileMode, sources: sources,
            profile: await profile, loadedAt: now
        )
    }

    public func loadSource(_ source: Source, mode: SourceMode, range: DayRange) async -> SectionState<SourceData> {
        guard let sourceId = mode.sourceId(for: source) else { return .unconfigured(nil) }
        do {
            let data = try await client.sourceData(source, sourceId: sourceId, range: range)
            return .source(data, mode: mode)
        } catch {
            return SectionState(failure: Failure(error))
        }
    }

    /// The profile comes from the GitHub API through the server. Demo mode shows a fixed demo
    /// profile only when there is neither a GitHub account nor stored GitHub activity.
    public func loadProfile(mode: ProfileMode, now: Date) async -> SectionState<Profile> {
        switch mode {
        case .unavailable(let detail): return .unconfigured(detail)
        case .demo: return .ready(.demo(endingAt: now), demo: true)
        case .live:
            do {
                return .ready(try await client.profile(), demo: false)
            } catch {
                return SectionState(failure: Failure(error))
            }
        }
    }
}

extension SectionState {
    public var failureText: String? {
        switch self {
        case .failed(let text): text
        case .unconfigured(let text): text
        case .offline: "The local Statquest server is not reachable."
        default: nil
        }
    }
}
