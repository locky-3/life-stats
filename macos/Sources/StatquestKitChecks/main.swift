import Foundation
import StatquestKit

// Fixtures `health`, `connectors`, `events-*`, `metrics-health` and `runs` were captured from a
// demo-mode Statquest server (Europe/Warsaw); `profile*` follow `GitHubProfile` in the backend.

let harness = Harness()
let decoder = Client.decoder()
let now = try! Date.ISO8601FormatStyle().parse("2026-12-05T22:30:00Z") // 23:30 in Warsaw

func demoServer(_ stub: StubTransport) throws {
    stub.on("GET /api/v1/health", body: try fixture("health"))
    stub.on("GET /api/v1/connectors", body: try fixture("connectors"))
    stub.on("GET /api/v1/events", body: try fixture("events-sleep"))
    stub.on("GET /api/v1/metrics/daily", body: try fixture("metrics-health"))
}

func client(_ stub: StubTransport, server: ServerAddress = .standard) -> Client {
    Client(server: server, transport: stub, sleep: { _ in })
}

print("JSON decoding")

await harness.run("health decodes microsecond UTC timestamps") {
    let health = try decoder.decode(Health.self, from: try fixture("health"))
    try expectEqual(health.timezone, "Europe/Warsaw")
    try expect(health.demoMode)
    try expect(health.lastRecomputeAt != nil)
    try expectEqual(health.timeZone.identifier, "Europe/Warsaw")
}

await harness.run("connectors decode with null sync fields") {
    let connectors = try decoder.decode([Connector].self, from: try fixture("connectors"))
    let byId = Dictionary(uniqueKeysWithValues: connectors.map { ($0.id, $0) })
    try expectEqual(byId["github"]?.enabled, false)
    try expectEqual(byId["apple_health"]?.enabled, true)
    try expect(byId["mock"]?.lastSyncAt != nil)
    try expectEqual(byId["mock"]?.lastStatus, "ok")
    try expect((byId["mock"]?.eventsTotal ?? 0) > 0)
}

await harness.run("events decode offsets, intervals and attributes") {
    let spotify = try decoder.decode(EventsPage.self, from: try fixture("events-spotify")).items
    try expect(!spotify.isEmpty)
    try expect(spotify[0].attributes["track"]?.text != nil)
    try expect(spotify[0].attributes["artist"]?.text != nil)
    let sleep = try decoder.decode(EventsPage.self, from: try fixture("events-sleep"))
    let night = try unwrap(sleep.items.first)
    try expectEqual(night.kind, "sleep")
    try expect(night.endTs != nil && night.measuredAt == night.endTs)
    try expect(sleep.nextCursor != nil)
    let prs = try decoder.decode(EventsPage.self, from: try fixture("events-pr")).items
    try expect(prs.allSatisfy { $0.attributes["repo"]?.text != nil && $0.attributes["action"]?.text != nil })
}

await harness.run("non-string attributes decode without loss") {
    let event = try decoder.decode(Event.self, from: Data("""
    {"source":"mock","source_event_id":"w","kind":"workout","ts":"2026-12-05T13:42:12Z","end_ts":null,
     "value":30,"unit":"minutes","attributes":{"sport":"run","distance_m":4350,"indoor":false,"note":null}}
    """.utf8))
    try expectEqual(event.attributes["sport"], .string("run"))
    try expectEqual(event.attributes["distance_m"], .number(4350))
    try expectEqual(event.attributes["indoor"], .bool(false))
    try expectEqual(event.attributes["note"], .null)
}

await harness.run("daily metrics keep ISO days") {
    let metrics = try decoder.decode([Metric].self, from: try fixture("metrics-health"))
    try expect(metrics.contains { $0.kind == "sleep" && $0.day == "2026-11-29" })
    try expect(metrics.allSatisfy { $0.day.count == 10 })
}

await harness.run("sync runs decode") {
    let runs = try decoder.decode([SyncRun].self, from: try fixture("runs"))
    let run = try unwrap(runs.first)
    try expectEqual(run.status, "ok")
    try expect(run.finishedAt != nil && run.finishedAt! > run.startedAt)
}

await harness.run("GitHub profile decodes full and minimal shapes") {
    let profile = try decoder.decode(Profile.self, from: try fixture("profile"))
    try expectEqual(profile.login, "tester")
    try expectEqual(profile.avatarId, 42)
    try expectEqual(profile.repositories.map(\.private), [false, true])
    try expectEqual(profile.days.map(\.count), [0, 2, 3])
    let minimal = try decoder.decode(Profile.self, from: try fixture("profile-minimal"))
    try expect(minimal.name == nil && minimal.totalContributions == nil && minimal.days.isEmpty)
    try expect(!minimal.isDemo)
}

await harness.run("invalid timestamps are rejected") {
    _ = try await expectThrows {
        try decoder.decode(Health.self, from: Data(#"{"timezone":"UTC","demo_mode":false,"last_recompute_at":"yesterday"}"#.utf8))
    }
}

print("Loopback routing")

await harness.run("default server is 127.0.0.1:8080") {
    try expectEqual(ServerAddress.standard.description, "http://127.0.0.1:8080")
    let url = ServerAddress.standard.url("metrics/daily", query: ["source": "apple_health", "kinds": "steps,sleep"])
    try expectEqual(url.absoluteString, "http://127.0.0.1:8080/api/v1/metrics/daily?kinds=steps,sleep&source=apple_health")
}

await harness.run("loopback addresses are accepted") {
    try expectEqual(ServerAddress("http://localhost:8000")?.description, "http://localhost:8000")
    try expectEqual(ServerAddress("127.0.0.1:9000")?.port, 9000)
    try expectEqual(ServerAddress(" http://127.0.0.1:8080/ ")?.port, 8080)
    let v6 = try unwrap(ServerAddress("http://[::1]:8080"))
    try expectEqual(v6.url("health").absoluteString, "http://[::1]:8080/api/v1/health")
}

await harness.run("non-loopback or unusual addresses are refused") {
    for text in [
        "http://192.168.1.10:8080", "https://127.0.0.1:8080", "http://example.com", "http://127.0.0.1.nip.io",
        "http://user:pw@127.0.0.1:8080", "http://127.0.0.1:8080/api", "http://127.0.0.1:8080?x=1",
        "http://0.0.0.0:8080", "http://127.0.0.1:0", "file:///etc/passwd", "",
    ] {
        try expect(ServerAddress(text) == nil, "accepted \(text)")
    }
}

await harness.run("path segments and query values are escaped") {
    let url = ServerAddress.standard.url("connectors/../x", query: ["before": "2026-12-05T10:00:00+01:00", "a&b": "c=d"])
    try expect(url.absoluteString.contains("before=2026-12-05T10:00:00%2B01:00"), url.absoluteString)
    try expect(url.absoluteString.contains("a%26b=c%3Dd"), url.absoluteString)
    try expect(ServerAddress.standard.owns(url))
    try expect(!ServerAddress.standard.owns(URL(string: "http://127.0.0.1:8081/api/v1/health")!))
    try expect(!ServerAddress.standard.owns(URL(string: "https://avatars.githubusercontent.com/u/1")!))
}

await harness.run("source reads send explicit range, source and kinds") {
    let stub = StubTransport()
    try demoServer(stub)
    let range = DayRange.last(30, endingAt: now, in: TimeZone(identifier: "Europe/Warsaw")!)
    _ = try await client(stub).sourceData(.appleHealth, sourceId: "apple_health", range: range)
    let metrics = try unwrap(stub.requests.first { $0.url?.path == "/api/v1/metrics/daily" }?.url)
    let items = URLComponents(url: metrics, resolvingAgainstBaseURL: false)?.queryItems ?? []
    try expectEqual(Set(items.map { "\($0.name)=\($0.value ?? "")" }), [
        "source=apple_health", "kinds=steps,sleep,workout", "start=2026-11-06", "end=2026-12-05",
    ])
    let kinds = stub.requests.filter { $0.url?.path == "/api/v1/events" }
        .compactMap { URLComponents(url: $0.url!, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "kind" }?.value }
    try expectEqual(Set(kinds), ["steps", "sleep", "workout"])
    try expect(stub.requests.allSatisfy { $0.url?.host == "127.0.0.1" && $0.url?.port == 8080 })
    try expect(stub.requests.allSatisfy { $0.value(forHTTPHeaderField: "Authorization") == nil })
}

await harness.run("avatar is fetched through the server proxy") {
    let stub = StubTransport()
    stub.on("GET /api/v1/connectors/github/avatar/42", body: Data([0x89, 0x50, 0x4E, 0x47]))
    let bytes = try await client(stub).avatar(id: 42)
    try expectEqual(bytes.count, 4)
    try expectEqual(stub.paths, ["/api/v1/connectors/github/avatar/42"])
}

await harness.run("open period totals are dated by when they arrived") {
    let day = try decoder.decode(Event.self, from: Data("""
    {"source":"apple_health","source_event_id":"t","kind":"steps","ts":"2026-12-05T00:00:00+01:00",
     "end_ts":"2026-12-06T00:00:00+01:00","value":5120,"unit":"count","attributes":{},
     "ingested_at":"2026-12-05T22:47:50.123456Z"}
    """.utf8))
    let received = try Date.ISO8601FormatStyle().parse("2026-12-05T22:47:50Z")
    try expect(abs(day.measuredAt.timeIntervalSince(received) - 0.123) < 0.001, "\(day.measuredAt)")
    let night = try unwrap(decoder.decode(EventsPage.self, from: try fixture("events-sleep")).items.first)
    try expectEqual(night.measuredAt, night.endTs)
    let data = SourceData(range: DayRange(start: "2026-12-05", end: "2026-12-05"), events: [day, night], metrics: [])
    try expectEqual(data.latestMeasurement("steps"), day.measuredAt)
    try expectEqual(data.latestMeasurement("sleep"), night.endTs)
}

print("Days and trends")

await harness.run("day range uses the server time zone") {
    let warsaw = DayRange.last(7, endingAt: try Date.ISO8601FormatStyle().parse("2026-12-05T23:30:00Z"),
                               in: TimeZone(identifier: "Europe/Warsaw")!)
    try expectEqual(warsaw, DayRange(start: "2026-11-30", end: "2026-12-06"))
    let utc = DayRange.last(7, endingAt: try Date.ISO8601FormatStyle().parse("2026-12-05T23:30:00Z"), in: .gmt)
    try expectEqual(utc.end, "2026-12-05")
    try expectEqual(DayRange(start: "2026-02-27", end: "2026-03-02").days,
                    ["2026-02-27", "2026-02-28", "2026-03-01", "2026-03-02"])
}

await harness.run("series fill gaps and trends compare weeks") {
    let range = DayRange(start: "2026-11-22", end: "2026-12-05")
    let metrics = [
        Metric(day: "2026-11-23", kind: "steps", unit: "count", sum: 7000),
        Metric(day: "2026-12-01", kind: "steps", unit: "count", sum: 14000),
        Metric(day: "2026-12-05", kind: "steps", unit: "count", sum: 7000),
        Metric(day: "2026-12-05", kind: "sleep", unit: "minutes", sum: 480),
    ]
    let series = metrics.series("steps", over: range)
    try expectEqual(series.count, 14)
    try expectEqual(series.filter { $0.value > 0 }.count, 3)
    let trend = metrics.trend("steps", over: range)
    try expectEqual(trend.recent, 3000)
    try expectEqual(trend.previous, 1000)
    try expectEqual(trend.change, 2)
    try expectEqual(metrics.latest("steps")?.day, "2026-12-05")
    try expectEqual(Trend(recent: 5, previous: 0).change, nil)
}

print("State mapping")

await harness.run("errors map to offline / unconfigured / upstream / failed") {
    try expectEqual(Failure(URLError(.cannotConnectToHost)), .offline)
    try expectEqual(Failure(URLError(.timedOut)), .offline)
    try expectEqual(Failure(ClientError.http(409, "GitHub is not configured")), .unconfigured("GitHub is not configured"))
    try expectEqual(Failure(ClientError.http(404, "Unknown connector")), .unconfigured("Unknown connector"))
    try expectEqual(Failure(ClientError.http(502, "GitHub profile is unavailable")), .upstream("GitHub profile is unavailable"))
    try expectEqual(Failure(ClientError.http(500, nil)), .failed("The server returned HTTP 500."))
    try expectEqual(SectionState<Profile>(failure: .upstream("x")).name, "failed")
    try expectEqual(SectionState<Profile>(failure: .unconfigured(nil)).name, "unconfigured")
    try expectEqual(SectionState<Profile>(failure: .offline).name, "offline")
}

await harness.run("source modes: enabled is live, demo fills gaps, Apple Health waits for data") {
    let demo = Health(timezone: "UTC", demoMode: true)
    let real = Health(timezone: "UTC", demoMode: false)
    let off = Connector(id: "github", enabled: false, configured: false)
    let on = Connector(id: "github", enabled: true, configured: true)
    try expectEqual(SourceMode.resolve(.github, health: demo, connector: off), .demo)
    try expectEqual(SourceMode.resolve(.github, health: demo, connector: on), .live)
    try expectEqual(SourceMode.resolve(.github, health: real, connector: off), .unconfigured(configured: false))
    try expectEqual(SourceMode.resolve(.spotify, health: real, connector: nil), .unconfigured(configured: false))
    let health = Connector(id: "apple_health", enabled: true, configured: true)
    let withData = Connector(id: "apple_health", enabled: true, configured: true, eventsTotal: 3)
    try expectEqual(SourceMode.resolve(.appleHealth, health: demo, connector: health), .demo)
    try expectEqual(SourceMode.resolve(.appleHealth, health: demo, connector: withData), .live)
    try expectEqual(SourceMode.resolve(.appleHealth, health: real, connector: health), .live)
    try expectEqual(SourceMode.demo.sourceId(for: .spotify), "mock")
    try expectEqual(SourceMode.live.sourceId(for: .appleHealth), "apple_health")
}

await harness.run("offline server marks every section offline") {
    let stub = StubTransport()
    stub.fail("GET /api/v1/health", .cannotConnectToHost)
    stub.fail("GET /api/v1/connectors", .cannotConnectToHost)
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.connection, .offline)
    try expect(Source.allCases.allSatisfy { snapshot.state($0).name == "offline" })
    try expectEqual(snapshot.profile.name, "offline")
}

await harness.run("demo server shows demo data and the fixed demo profile") {
    let stub = StubTransport()
    try demoServer(stub)
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.health?.demoMode, true)
    try expect(Source.allCases.allSatisfy { snapshot.state($0).name == "demo" })
    try expect(snapshot.profile.isDemo && snapshot.profile.value?.isDemo == true)
    try expect(!stub.paths.contains("/api/v1/connectors/github/profile"), "demo must not call the profile API")
    let sources = stub.requests.compactMap { URLComponents(url: $0.url!, resolvingAgainstBaseURL: false)?
        .queryItems?.first { $0.name == "source" }?.value }
    try expectEqual(Set(sources), ["mock"])
}

func liveServer(github: Bool = true, spotify: Bool = true, healthEvents: Int = 0) -> StubTransport {
    let stub = StubTransport()
    stub.on("GET /api/v1/health", json: #"{"status":"ok","version":"0.1.0","demo_mode":false,"timezone":"UTC","last_recompute_at":null}"#)
    stub.on("GET /api/v1/connectors", json: """
    [{"id":"github","enabled":\(github),"configured":\(github),"modes":["pull"],"last_sync_at":null,"last_status":null,"last_error":null,"events_total":0},
     {"id":"spotify","enabled":\(spotify),"configured":\(spotify),"modes":["pull"],"last_sync_at":null,"last_status":null,"last_error":null,"events_total":0},
     {"id":"apple_health","enabled":true,"configured":true,"modes":["push"],"last_sync_at":null,"last_status":null,"last_error":null,"events_total":\(healthEvents)}]
    """)
    stub.on("GET /api/v1/events", json: #"{"items":[],"next_before":null,"next_cursor":null}"#)
    stub.on("GET /api/v1/metrics/daily", json: "[]")
    return stub
}

await harness.run("configured sources without data are empty, missing ones unconfigured") {
    let stub = liveServer(github: true, spotify: false)
    stub.on("GET /api/v1/connectors/github/profile", body: try fixture("profile"))
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.state(.github).name, "empty")
    try expectEqual(snapshot.state(.spotify).name, "unconfigured")
    try expectEqual(snapshot.state(.appleHealth).name, "empty")
    try expectEqual(snapshot.profile.value?.login, "tester")
    try expect(!snapshot.profile.isDemo)
}

await harness.run("profile 409 is unconfigured and 502 failed, other sections unaffected") {
    let unconfigured = liveServer()
    unconfigured.on("GET /api/v1/connectors/github/profile", status: 409, json: #"{"detail":"GitHub is not configured","errors":[]}"#)
    let first = await Loader(client: client(unconfigured)).load(now: now)
    try expectEqual(first.profile.name, "unconfigured")
    try expectEqual(first.state(.github).name, "empty")

    let upstream = liveServer()
    upstream.on("GET /api/v1/connectors/github/profile", status: 502, json: #"{"detail":"GitHub profile is unavailable","errors":[]}"#)
    let second = await Loader(client: client(upstream)).load(now: now)
    try expectEqual(second.profile.name, "failed")
    try expectEqual(second.profile.failureText, "GitHub profile is unavailable")
    try expectEqual(second.state(.spotify).name, "empty")
}

await harness.run("a failing source read is failed, not empty") {
    let broken = StubTransport()
    broken.on("GET /api/v1/health", json: #"{"timezone":"UTC","demo_mode":false}"#)
    broken.on("GET /api/v1/connectors", json: "[]")
    broken.on("GET /api/v1/events", status: 500, json: #"{"detail":"boom","errors":[]}"#)
    broken.on("GET /api/v1/metrics/daily", json: "[]")
    let range = DayRange(start: "2026-12-01", end: "2026-12-05")
    let state = await Loader(client: client(broken)).loadSource(.spotify, mode: .live, range: range)
    try expectEqual(state.name, "failed")
    try expectEqual(state.failureText, "boom")
}

await harness.run("server errors other than offline mark the connection failed") {
    let stub = StubTransport()
    stub.on("GET /api/v1/health", status: 500, json: #"{"detail":"database locked","errors":[]}"#)
    stub.on("GET /api/v1/connectors", json: "[]")
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.connection, .failed("database locked"))
    try expectEqual(snapshot.state(.github).name, "failed")
}

print("Manual sync")

await harness.run("sync returns only after the accepted run finishes") {
    let stub = StubTransport()
    stub.on("POST /api/v1/connectors/spotify/sync", status: 202, json: #"{"run_id":7}"#)
    stub.on("GET /api/v1/connectors/spotify/runs", json: "[]")
    stub.on("GET /api/v1/connectors/spotify/runs", json: """
    [{"id":7,"connector_id":"spotify","trigger":"manual","started_at":"2026-12-05T10:00:00Z","finished_at":null,"status":"running","events_ingested":0,"error":null},
     {"id":6,"connector_id":"spotify","trigger":"schedule","started_at":"2026-12-05T09:00:00Z","finished_at":"2026-12-05T09:00:02Z","status":"ok","events_ingested":3,"error":null}]
    """)
    stub.on("GET /api/v1/connectors/spotify/runs", json: """
    [{"id":7,"connector_id":"spotify","trigger":"manual","started_at":"2026-12-05T10:00:00Z","finished_at":"2026-12-05T10:00:03Z","status":"ok","events_ingested":12,"error":null}]
    """)
    let run = try await client(stub).sync(.spotify)
    try expectEqual(run.id, 7)
    try expectEqual(run.eventsIngested, 12)
    try expectEqual(stub.paths.filter { $0.hasSuffix("/runs") }.count, 3)
}

await harness.run("sync surfaces a failed run and 409 for disabled connectors") {
    let failing = StubTransport()
    failing.on("POST /api/v1/connectors/github/sync", status: 202, json: #"{"run_id":3}"#)
    failing.on("GET /api/v1/connectors/github/runs", json: """
    [{"id":3,"connector_id":"github","trigger":"manual","started_at":"2026-12-05T10:00:00Z","finished_at":"2026-12-05T10:00:01Z","status":"error","events_ingested":0,"error":"GitHub rate limit"}]
    """)
    let error = try await expectThrows { try await client(failing).sync(.github) }
    try expectEqual(error as? ClientError, .syncFailed("GitHub rate limit"))

    let disabled = StubTransport()
    disabled.on("POST /api/v1/connectors/github/sync", status: 409, json: #"{"detail":"Connector must be enabled and support pull","errors":[]}"#)
    let refused = try await expectThrows { try await client(disabled).sync(.github) }
    try expectEqual(Failure(refused), .unconfigured("Connector must be enabled and support pull"))
}

await harness.run("sync gives up as pending when the run never finishes") {
    let stub = StubTransport()
    stub.on("POST /api/v1/connectors/spotify/sync", status: 202, json: #"{"run_id":9}"#)
    stub.on("GET /api/v1/connectors/spotify/runs", json: """
    [{"id":9,"connector_id":"spotify","trigger":"manual","started_at":"2026-12-05T10:00:00Z","finished_at":null,"status":"running","events_ingested":0,"error":null}]
    """)
    let error = try await expectThrows { try await client(stub).sync(.spotify, attempts: 4) }
    try expectEqual(error as? ClientError, .syncPending)
    try expectEqual(stub.paths.filter { $0.hasSuffix("/runs") }.count, 4)
}

print("Demo profile")

await harness.run("demo profile is deterministic and a year long") {
    let first = Profile.demo(endingAt: now)
    try expectEqual(first, Profile.demo(endingAt: now))
    try expectEqual(first.days.count, 364)
    try expectEqual(first.days.last?.day, "2026-12-05")
    try expectEqual(first.totalContributions, first.days.reduce(0) { $0 + $1.count })
    try expect(first.isDemo)
}

print("Review round 1: stored history in demo mode (finding 1)")

await harness.run("stored GitHub/Spotify events are read as themselves in demo mode") {
    let demo = Health(timezone: "UTC", demoMode: true)
    let real = Health(timezone: "UTC", demoMode: false)
    // Real GitHub history, then restarted with STATQUEST_DEMO=true and an allowlist without github.
    let excluded = Connector(id: "github", modes: ["pull"], enabled: false, configured: true, eventsTotal: 120)
    try expectEqual(SourceMode.resolve(.github, health: demo, connector: excluded), .live)
    try expectEqual(SourceMode.resolve(.github, health: real, connector: excluded), .live)
    let removed = Connector(id: "spotify", modes: ["pull"], enabled: false, configured: false, eventsTotal: 40)
    try expectEqual(SourceMode.resolve(.spotify, health: demo, connector: removed), .live)
    try expect(!SourceMode.canSync(.github, connector: excluded), "stored history alone must not enable sync")
    try expect(SourceMode.canSync(.github, connector: Connector(id: "github", modes: ["pull"], enabled: true, configured: true)))
    try expect(!SourceMode.canSync(.appleHealth, connector: Connector(id: "apple_health", modes: ["push"], enabled: true, configured: true)))
}

await harness.run("profile availability is resolved apart from activity") {
    let demo = Health(timezone: "UTC", demoMode: true)
    let real = Health(timezone: "UTC", demoMode: false)
    let on = Connector(id: "github", enabled: true, configured: true)
    let excluded = Connector(id: "github", enabled: false, configured: true, eventsTotal: 120)
    let leftover = Connector(id: "github", enabled: false, configured: false, eventsTotal: 5)
    let nothing = Connector(id: "github", enabled: false, configured: false)
    try expectEqual(ProfileMode.resolve(health: demo, connector: on), .live)
    try expectEqual(ProfileMode.resolve(health: demo, connector: excluded), .unavailable(ProfileMode.disabledMessage))
    try expectEqual(ProfileMode.resolve(health: real, connector: excluded), .unavailable(ProfileMode.disabledMessage))
    try expectEqual(ProfileMode.resolve(health: demo, connector: leftover), .unavailable(nil))
    try expectEqual(ProfileMode.resolve(health: demo, connector: nothing), .demo)
    try expectEqual(ProfileMode.resolve(health: demo, connector: nil), .demo)
    try expectEqual(ProfileMode.resolve(health: real, connector: nothing), .unavailable(nil))
}

await harness.run("demo server with excluded GitHub shows its stored history, no synthetic profile") {
    let stub = StubTransport()
    stub.on("GET /api/v1/health", body: try fixture("health"))
    stub.on("GET /api/v1/connectors", json: """
    [{"id":"github","enabled":false,"configured":true,"modes":["pull"],"events_total":120},
     {"id":"spotify","enabled":false,"configured":false,"modes":["pull"],"events_total":40},
     {"id":"apple_health","enabled":true,"configured":true,"modes":["push"],"events_total":0},
     {"id":"mock","enabled":true,"configured":true,"modes":["pull"],"events_total":16567}]
    """)
    stub.on("GET /api/v1/events", body: try fixture("events-commit"))
    stub.on("GET /api/v1/metrics/daily", json: #"[{"day":"2026-12-05","kind":"commit","unit":"count","sum":3,"count":3}]"#)
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.modes[.github], .live)
    try expectEqual(snapshot.state(.github).name, "ready")
    try expectEqual(snapshot.state(.spotify).name, "ready")
    try expectEqual(snapshot.state(.appleHealth).name, "demo")
    try expectEqual(snapshot.profile.name, "unconfigured")
    try expectEqual(snapshot.profile.failureText, ProfileMode.disabledMessage)
    try expect(!snapshot.profile.isDemo)
    try expect(!stub.paths.contains("/api/v1/connectors/github/profile"))
    try expect(snapshot.isStoredHistoryOnly(.github) && snapshot.isStoredHistoryOnly(.spotify))
    try expect(!snapshot.canSync(.github))
    func sources(_ kind: String) -> Set<String> {
        Set(stub.requests.compactMap { request -> String? in
            let items = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
            guard items.contains(where: { ($0.name == "kind" || $0.name == "kinds") && ($0.value ?? "").contains(kind) })
            else { return nil }
            return items.first { $0.name == "source" }?.value
        })
    }
    try expectEqual(sources("commit"), ["github"])
    try expectEqual(sources("music_listen"), ["spotify"])
    try expectEqual(sources("steps"), ["mock"])
}

print("Review round 1: partial GitHub profile (finding 3)")

await harness.run("partial flag decodes and is explained while fields stay available") {
    let full = try decoder.decode(Profile.self, from: try fixture("profile"))
    try expect(!full.partial)
    try expectEqual(full.incompleteNotice, nil)
    try expectEqual(full.calendarNote, nil)
    let partial = try decoder.decode(Profile.self, from: try fixture("profile-partial"))
    try expect(partial.partial)
    try expectEqual(partial.incompleteNotice, Profile.incompleteMessage)
    try expectEqual(partial.repositories.map(\.name), ["tester/project"])
    try expectEqual(partial.avatarId, 42)
    try expectEqual(partial.calendarNote, "GitHub did not return the contribution calendar this time.")
    let minimal = try decoder.decode(Profile.self, from: try fixture("profile-minimal"))
    try expectEqual(minimal.calendarNote, "The contribution calendar is not available for this account or token.")
    // `partial` is required by CONTRACTS.md §11; a body without it does not match the contract.
    _ = try await expectThrows {
        try decoder.decode(Profile.self, from: Data(#"{"login":"x","repositories":[],"days":[]}"#.utf8))
    }
}

await harness.run("a partial profile with a calendar is ready, not failed") {
    let stub = liveServer()
    stub.on("GET /api/v1/connectors/github/profile", json: #"{"login":"tester","name":null,"avatar_id":null,"repositories":[],"total_contributions":4,"days":[{"day":"2026-12-01","count":4}],"partial":true}"#)
    let snapshot = await Loader(client: client(stub)).load(now: now)
    try expectEqual(snapshot.profile.name, "ready")
    try expect(snapshot.profile.value?.partial == true)
    try expect(snapshot.profile.value?.incompleteNotice != nil && snapshot.profile.value?.calendarNote == nil)
}

print("Review round 1: server generations (finding 4)")

await harness.run("a sync polling server A neither blocks nor writes into server B") {
    let gate = Gate()
    let transport = HandlerTransport(honorsCancellation: false) { request in
        if request.url?.port == 8080, request.url?.path == "/api/v1/connectors/github/runs" {
            await gate.wait()
            return (200, runJSON(5, "github", status: "ok", events: 99))
        }
        if request.httpMethod == "POST" { return (202, #"{"run_id":5}"#) }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { _ in await Task.yield() })
    store.sync(.github)
    try expect(store.syncing.contains(.github))
    try await eventually("A's poll never started") { await gate.arrivals > 0 }
    try expect(store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000"))))
    try expect(store.syncing.isEmpty, "B must not inherit A's sync")
    await gate.release()
    await quiesce()
    try expectEqual(store.syncNotes[.github], nil)
    try expectEqual(transport.count("GET :9000/api/v1/health"), 0) // A's sync did not reload B
    store.sync(.github)
    try expect(store.syncing.contains(.github), "B can sync while A's old poll unwinds")
    await store.settle()
    try expectEqual(transport.count("POST :9000/api/v1/connectors/github/sync"), 1)
}

await harness.run("a finished note and a pending load of server A are dropped on switch") {
    let gate = Gate()
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":1}"#) }
        if request.url?.path.hasSuffix("/runs") == true { return (200, runJSON(1, "spotify", status: "ok", events: 3)) }
        if request.url?.path == "/api/v1/health" {
            if request.url?.port == 8080 { await gate.wait() }
            return liveAnswer(request, zone: request.url?.port == 9000 ? "Asia/Tokyo" : "Europe/Warsaw")
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { _ in })
    store.sync(.spotify)
    // The first reload after the sync waits at A's /health gate.
    try await eventually("A's reload never started") { await gate.arrivals > 0 }
    try expect(store.syncNotes[.spotify] != nil, "the finished note is recorded before reloading")
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000")))
    try expect(store.syncNotes.isEmpty, "notes belong to the old server")
    let reload = Task { await store.refresh() }
    await gate.release()
    await reload.value
    await store.settle()
    try expectEqual(store.snapshot.health?.timezone, "Asia/Tokyo")
    try expectEqual(store.publishedLoads, 1)
    try expect(store.syncNotes.isEmpty)
}

await harness.run("an avatar fetched from server A does not refill B's cache") {
    let gate = Gate()
    // The old response arrives despite the cancel, so the generation check must drop it.
    let transport = HandlerTransport(honorsCancellation: false) { request in
        if request.url?.path.contains("/avatar/") == true {
            if request.url?.port == 8080 { await gate.wait() }
            return (200, "PNG")
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport)
    let old = Task { await store.avatar(42) }
    try await eventually("avatar request never started") { await gate.arrivals > 0 }
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000")))
    await gate.release()
    let stale = await old.value
    try expectEqual(stale, nil)
    try expectEqual(store.cachedAvatarCount, 0)
    let fresh = await store.avatar(42)
    try expectEqual(fresh, Data("PNG".utf8))
    try expectEqual(transport.count("GET :9000/api/v1/connectors/github/avatar/42"), 1)
    try expectEqual(store.cachedAvatarCount, 1)
}

print("Review round 1: cancelled reloads (finding 5)")

await harness.run("a cancelled caller neither publishes an error nor strands a queued reload") {
    let gate = Gate()
    let transport = HandlerTransport { request in
        if request.url?.path == "/api/v1/health" { await gate.wait() }
        return liveAnswer(request)
    }
    let store = Store(transport: transport)
    let closing = Task { await store.refresh() } // the window being closed
    try await eventually("first reload never started") { await gate.arrivals > 0 }
    let reopened = Task { await store.refresh() } // the reopened window, queued behind it
    await Task.yield()
    closing.cancel()
    await gate.release()
    await reopened.value
    await closing.value
    try expectEqual(store.snapshot.connection, .online(Health(version: nil, timezone: "UTC", demoMode: false)))
    try expectEqual(store.publishedLoads, 2)
    try expectEqual(transport.count("GET :8080/api/v1/health"), 2)
    try expect(!store.refreshing)
}

print("Review round 1: sync results (finding 6)")

@MainActor
func syncStore(_ runs: [(Int, String)], post: (Int, String) = (202, #"{"run_id":7}"#), attempts: Int = 3)
    -> (Store, HandlerTransport)
{
    let queue = NSLock()
    nonisolated(unsafe) var replies = runs
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return post }
        if request.url?.path.hasSuffix("/runs") == true {
            return queue.withLock { replies.count > 1 ? replies.removeFirst() : replies[0] }
        }
        return liveAnswer(request)
    }
    return (Store(transport: transport, sleep: { _ in }, pollAttempts: attempts), transport)
}

await harness.run("a run still running at the polling limit is unconfirmed and not reloaded") {
    let (store, transport) = syncStore([(200, runJSON(7, "spotify", status: "running"))])
    store.sync(.spotify)
    await store.settle()
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
    try expectEqual(transport.count("GET :8080/api/v1/connectors/spotify/runs"), 3)
}

await harness.run("a transient history failure after 202 keeps polling until the run is terminal") {
    let (store, transport) = syncStore([
        (500, #"{"detail":"database locked","errors":[]}"#),
        (200, runJSON(7, "spotify", status: "ok", events: 4)),
    ])
    store.sync(.spotify)
    await store.settle()
    guard case .finished(_, let events) = store.syncNotes[.spotify] else {
        throw CheckFailure(description: "expected finished, got \(String(describing: store.syncNotes[.spotify]))")
    }
    try expectEqual(events, 4)
    try expectEqual(transport.count("GET :8080/api/v1/health"), 1) // reloaded after the confirmed run
}

await harness.run("an error run is terminal and reloads; a refused POST does not") {
    let (failed, failedTransport) = syncStore([(200, runJSON(7, "spotify", status: "error", error: "rate limit"))])
    failed.sync(.spotify)
    await failed.settle()
    try expectEqual(failed.syncNotes[.spotify], .failed("rate limit"))
    try expectEqual(failedTransport.count("GET :8080/api/v1/health"), 1)

    let (refused, refusedTransport) = syncStore([], post: (409, #"{"detail":"Connector must be enabled and support pull","errors":[]}"#))
    refused.sync(.spotify)
    await refused.settle()
    try expectEqual(refused.syncNotes[.spotify], .failed("Connector must be enabled and support pull"))
    try expectEqual(refusedTransport.count("GET :8080/api/v1/health"), 0)
    try expectEqual(refusedTransport.count("GET :8080/api/v1/connectors/spotify/runs"), 0)
}

await harness.run("client waitForRun retries failed history reads and ignores other runs") {
    let stub = StubTransport()
    stub.on("GET /api/v1/connectors/github/runs", status: 503, json: #"{"detail":"busy","errors":[]}"#)
    stub.on("GET /api/v1/connectors/github/runs", json: runJSON(8, "github", status: "ok", events: 1))
    stub.on("GET /api/v1/connectors/github/runs", json: runJSON(9, "github", status: "ok", events: 2))
    let run = try await client(stub).waitForRun(.github, id: 9, attempts: 5)
    try expectEqual(run.eventsIngested, 2)
    try expectEqual(stub.paths.count, 3)
}

print("Review round 1: anomalous values (finding 7)")

await harness.run("huge and non-finite durations format without trapping") {
    try expectEqual(Quantity.minutes(431), "7 h 11 min")
    try expectEqual(Quantity.minutes(45), "45 min")
    try expectEqual(Quantity.minutes(120), "2 h")
    try expect(Quantity.minutes(1e20).hasSuffix(" h"))
    try expect(Quantity.minutes(-1e20).hasPrefix("−"))
    try expectEqual(Quantity.minutes(.infinity), "–")
    try expectEqual(Quantity.minutes(.nan), "–")
    try expect(Quantity.minutes(Double(Int.max)).hasSuffix(" h")) // Int(Double(Int.max)) would trap
    try expectEqual(Quantity.minutes(999_999_999_999), "16666666666 h 39 min")
    try expect(!Quantity.count(1e20).isEmpty)
    try expectEqual(Quantity.count(.infinity), "–")
    try expect(Quantity.durationAxis(1e20).hasSuffix(" h"))
    try expectEqual(Quantity.durationAxis(45), "45 min")
    try expectEqual(Quantity.durationAxis(.nan), "")
}

await harness.run("chart bounds and ticks stay finite for anomalous sums") {
    try expectEqual(Quantity.durationTickStep(peak: 431), 120)
    try expectEqual(Quantity.durationTickStep(peak: 0), 15)
    try expectEqual(Quantity.durationTickStep(peak: 1e20), nil)
    try expectEqual(Quantity.durationTickStep(peak: .infinity), nil)
    try expectEqual(Quantity.upperBound([1e20, 3]), Quantity.plotLimit)
    try expectEqual(Quantity.upperBound([]), 1)
    try expectEqual(Quantity.lowerBound([5, -1e20]), -Quantity.plotLimit)
    try expectEqual(Quantity.plottable(.nan), 0)
    let range = DayRange(start: "2026-11-22", end: "2026-12-05")
    let metrics = [
        Metric(day: "2026-12-05", kind: "sleep", unit: "minutes", sum: 1.5e308),
        Metric(day: "2026-12-05", kind: "sleep", unit: "minutes", sum: 1.5e308),
        Metric(day: "2026-12-04", kind: "sleep", unit: "minutes", sum: 1e308),
    ]
    let series = metrics.series("sleep", over: range)
    try expect(series.allSatisfy { $0.value.isFinite })
    let trend = metrics.trend("sleep", over: range)
    try expect(trend.recent.isFinite && trend.previous.isFinite)
    try expectEqual(Trend(recent: .greatestFiniteMagnitude, previous: 1e-300).change, nil)
}

await harness.run("a 1e20-minute sleep day loads and formats") {
    let stub = liveServer()
    stub.on("GET /api/v1/connectors/github/profile", body: try fixture("profile"))
    stub.on("GET /api/v1/metrics/daily", json: #"[{"day":"2026-12-05","kind":"sleep","unit":"minutes","sum":1e20,"avg":1e20,"min":1e20,"max":1e20,"count":1}]"#)
    let snapshot = await Loader(client: client(stub)).load(now: now)
    let data = try unwrap(snapshot.state(.appleHealth).value)
    let latest = try unwrap(data.metrics.latest("sleep"))
    try expect(Quantity.minutes(latest.sum).hasSuffix(" h"))
    try expectEqual(Quantity.upperBound(data.metrics.series("sleep", over: data.range).map(\.value)), Quantity.plotLimit)
}

await harness.run("event counts saturate instead of overflowing") {
    let metrics = [
        Metric(day: "2026-12-04", kind: "music_listen", unit: "minutes", sum: 3, count: Int.max),
        Metric(day: "2026-12-05", kind: "music_listen", unit: "minutes", sum: 3, count: Int.max),
        Metric(day: "2026-12-05", kind: "steps", unit: "count", sum: 3, count: 2),
        Metric(day: "2026-11-01", kind: "music_listen", unit: "minutes", sum: 3, count: 7),
    ]
    try expectEqual(metrics.count("music_listen", days: ["2026-12-04", "2026-12-05"]), Int.max)
    try expectEqual(metrics.count("music_listen", days: ["2026-11-01"]), 7)
    try expectEqual(metrics.count("steps", days: ["2026-12-05"]), 2)
}

await harness.run("contribution levels and totals never overflow") {
    try expectEqual(Profile.level(count: 0, peak: 10), 0)
    try expectEqual(Profile.level(count: 1, peak: 10), 1)
    try expectEqual(Profile.level(count: 10, peak: 10), 4)
    try expectEqual(Profile.level(count: 3, peak: 10), 1 + (3 - 1) * 4 / 10)
    try expectEqual(Profile.level(count: Int.max, peak: Int.max), 4)
    try expectEqual(Profile.level(count: Int.max, peak: 1), 4)
    let huge = Profile(login: "x", name: nil, avatarId: nil, repositories: [], totalContributions: nil,
                       days: [.init(day: "2026-12-01", count: Int.max), .init(day: "2026-12-02", count: Int.max)])
    try expectEqual(huge.calendarTotal, Int.max)
    try expectEqual(Profile.demo(endingAt: now).calendarTotal, Profile.demo(endingAt: now).totalContributions)
}

print("Review round 2: sleep windows across daylight saving (finding 1)")

let warsaw = TimeZone(identifier: "Europe/Warsaw")!

func instant(_ iso: String) throws -> Date { try Date.ISO8601FormatStyle().parse(iso) }

/// RFC 3339 with the zone's offset at that instant, as the recipe sends `start` / `end`.
func iso(_ date: Date, _ zone: TimeZone) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.timeZone = zone
    formatter.formatOptions = [.withInternetDateTime]
    return formatter.string(from: date)
}

await harness.run("sleep windows on 29 March 2026 meet at local noon (23-hour window)") {
    let day = try unwrap(SleepWindow.window(endingOnDayOf: try instant("2026-03-29T10:30:00Z"), in: warsaw))
    let next = try unwrap(SleepWindow.window(endingOnDayOf: try instant("2026-03-30T10:30:00Z"), in: warsaw))
    try expectEqual(iso(day.start, warsaw), "2026-03-28T12:00:00+01:00")
    try expectEqual(iso(day.end, warsaw), "2026-03-29T12:00:00+02:00")
    try expectEqual(day.duration, 23 * 3600)
    try expectEqual(next.start, day.end) // the same boundary instant, no overlap
    // The reviewer's nap ending 12:30 on 29 March: exactly one window under the guide's
    // strict filters (End Date is after start and is before end).
    let nap = try instant("2026-03-29T10:30:00Z")
    let windows = [day, next].filter { SleepWindow.counts(sampleEnd: nap, in: $0) }
    try expectEqual(windows, [next])
    // midnight + 12 h, the old recipe, lands at 13:00 on this day; the model must not.
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = warsaw
    let midnightPlus12 = calendar.startOfDay(for: nap).addingTimeInterval(12 * 3600)
    try expectEqual(iso(midnightPlus12, warsaw), "2026-03-29T13:00:00+02:00")
    try expect(day.end != midnightPlus12)
}

await harness.run("sleep windows on 25 October 2026 meet at local noon (25-hour window)") {
    let day = try unwrap(SleepWindow.window(endingOnDayOf: try instant("2026-10-25T09:00:00Z"), in: warsaw))
    let next = try unwrap(SleepWindow.window(endingOnDayOf: try instant("2026-10-26T11:00:00Z"), in: warsaw))
    try expectEqual(iso(day.start, warsaw), "2026-10-24T12:00:00+02:00")
    try expectEqual(iso(day.end, warsaw), "2026-10-25T12:00:00+01:00")
    try expectEqual(day.duration, 25 * 3600)
    try expectEqual(next.start, day.end)
    // The reviewer's nap ending 11:30 on 25 October is in that day's window, not dropped.
    let nap = try instant("2026-10-25T10:30:00Z")
    try expectEqual([day, next].filter { SleepWindow.counts(sampleEnd: nap, in: $0) }, [day])
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = warsaw
    let midnightPlus12 = calendar.startOfDay(for: nap).addingTimeInterval(12 * 3600)
    try expectEqual(iso(midnightPlus12, warsaw), "2026-10-25T11:00:00+01:00")
}

await harness.run("consecutive sleep windows tile every day of 2026 in several zones") {
    let zones = ["Europe/Warsaw", "America/New_York", "Australia/Lord_Howe", "America/Santiago", "UTC"]
    for identifier in zones {
        let zone = try unwrap(TimeZone(identifier: identifier))
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        var day = try unwrap(SleepWindow.noon(DateComponents(year: 2026, month: 1, day: 1), in: zone))
        var previous: DateInterval?
        for _ in 0..<366 {
            let window = try unwrap(SleepWindow.window(endingOnDayOf: day, in: zone))
            let end = calendar.dateComponents([.hour, .minute, .second], from: window.end)
            try expect(end.hour == 12 && end.minute == 0 && end.second == 0, "\(identifier) \(window.end)")
            try expect(window.duration >= 22 * 3600 && window.duration <= 26 * 3600, "\(identifier) \(window)")
            if let previous { try expect(previous.end == window.start, "\(identifier) gap/overlap at \(window.start)") }
            previous = window
            day = try unwrap(calendar.date(byAdding: .day, value: 1, to: day))
        }
    }
}

await harness.run("a sleep sample ending exactly at 12:00:00 is skipped by both strict filters") {
    // The guide: a sample that ends exactly on a window boundary, to the second, matches
    // neither *is after* nor *is before*; one second either side lands in exactly one window.
    let cases: [(String, String)] = [
        ("2026-03-29T10:00:00Z", "2026-03-29T12:00:00+02:00"), // spring forward, 23 h window ends
        ("2026-10-25T11:00:00Z", "2026-10-25T12:00:00+01:00"), // fall back, 25 h window ends
        ("2026-12-05T11:00:00Z", "2026-12-05T12:00:00+01:00"), // an ordinary day
    ]
    for (boundaryUTC, local) in cases {
        let boundary = try instant(boundaryUTC)
        let before = try unwrap(SleepWindow.window(endingOnDayOf: boundary.addingTimeInterval(-3600), in: warsaw))
        let after = try unwrap(SleepWindow.window(endingOnDayOf: boundary.addingTimeInterval(86_400), in: warsaw))
        try expectEqual(iso(before.end, warsaw), local)
        try expectEqual(after.start, before.end)
        let windows = [before, after]
        try expectEqual(windows.filter { SleepWindow.counts(sampleEnd: boundary, in: $0) }, [])
        try expectEqual(windows.filter { SleepWindow.counts(sampleEnd: boundary.addingTimeInterval(-1), in: $0) },
                        [before])
        try expectEqual(windows.filter { SleepWindow.counts(sampleEnd: boundary.addingTimeInterval(1), in: $0) },
                        [after])
        // The window start is excluded too (the same instant, seen from the later window).
        try expect(!SleepWindow.counts(sampleEnd: after.start, in: after))
    }
}

print("Review round 2: queued sync after a server switch (finding 2)")

await harness.run("a sync queued in the same turn as a server switch sends no POST to A or B") {
    // Ignores cancellation, like a response racing the cancel: only the store's own guards
    // can keep the POST from being sent.
    let transport = HandlerTransport(honorsCancellation: false) { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":5}"#) }
        if request.url?.path == "/api/v1/connectors/github/runs" { return (200, runJSON(5, "github", status: "ok")) }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { _ in })
    let serverB = try unwrap(ServerAddress("http://127.0.0.1:9000"))
    // Same main-actor turn: the sync task cannot start before the switch.
    store.sync(.github)
    store.setServer(serverB)
    await quiesce()
    try expectEqual(transport.count("POST :9000/api/v1/connectors/github/sync"), 0)
    try expectEqual(transport.count("POST :8080/api/v1/connectors/github/sync"), 0)
    try expectEqual(transport.requests.count, 0)
    try expect(store.syncing.isEmpty)
    try expectEqual(store.syncNotes[.github], nil)
    // Positive control: a sync the user starts on B does reach B, once.
    store.sync(.github)
    await store.settle()
    try expectEqual(transport.count("POST :9000/api/v1/connectors/github/sync"), 1)
    try expectEqual(transport.count("POST :8080/api/v1/connectors/github/sync"), 0)
}

await harness.run("an old sync released while B's sync runs neither ends nor overwrites B's sync") {
    let gateA = Gate()
    let gateB = Gate()
    let transport = HandlerTransport(honorsCancellation: false) { request in
        let port = request.url?.port
        if request.httpMethod == "POST" { return (202, port == 9000 ? #"{"run_id":6}"# : #"{"run_id":5}"#) }
        if request.url?.path == "/api/v1/connectors/github/runs" {
            if port == 8080 {
                await gateA.wait()
                return (200, runJSON(5, "github", status: "ok", events: 99))
            }
            await gateB.wait()
            return (200, runJSON(6, "github", status: "ok", events: 7))
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { _ in await Task.yield() })
    store.sync(.github)
    try await eventually("A's poll never started") { await gateA.arrivals > 0 }
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000")))
    store.sync(.github)
    try await eventually("B's poll never started") { await gateB.arrivals > 0 }
    // A unwinds while B's sync is in flight. Only the generation comparison tells A's task
    // that the `syncTasks` slot now belongs to B.
    await gateA.release()
    await quiesce()
    try expect(store.syncing.contains(.github), "A's late unwind must not end B's running sync")
    try expectEqual(store.syncNotes[.github], nil)
    store.sync(.github) // a second press while B runs is ignored, not a duplicate POST
    await gateB.release()
    await store.settle()
    guard case .finished(_, let events) = store.syncNotes[.github] else {
        throw CheckFailure(description: "expected B's finished note, got \(String(describing: store.syncNotes[.github]))")
    }
    try expectEqual(events, 7)
    try expectEqual(transport.count("POST :9000/api/v1/connectors/github/sync"), 1)
    try expectEqual(transport.count("GET :9000/api/v1/health"), 1)
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
    try expectEqual(store.publishedLoads, 1)
}

await harness.run("an old sync released after B's sync finished leaves B's result alone") {
    let gateA = Gate()
    let transport = HandlerTransport(honorsCancellation: false) { request in
        let port = request.url?.port
        if request.httpMethod == "POST" { return (202, port == 9000 ? #"{"run_id":6}"# : #"{"run_id":5}"#) }
        if request.url?.path == "/api/v1/connectors/github/runs" {
            if port == 8080 {
                await gateA.wait()
                return (200, runJSON(5, "github", status: "error", error: "from A"))
            }
            return (200, runJSON(6, "github", status: "ok", events: 7))
        }
        return liveAnswer(request, zone: port == 9000 ? "Asia/Tokyo" : "UTC")
    }
    let store = Store(transport: transport, sleep: { _ in await Task.yield() })
    store.sync(.github)
    try await eventually("A's poll never started") { await gateA.arrivals > 0 }
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000")))
    store.sync(.github)
    await store.settle()
    let finished = store.syncNotes[.github]
    try expectEqual(store.publishedLoads, 1)
    await gateA.release()
    await quiesce()
    try expectEqual(store.syncNotes[.github], finished)
    try expectEqual(store.publishedLoads, 1)
    try expectEqual(store.snapshot.health?.timezone, "Asia/Tokyo")
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
    try expect(store.syncing.isEmpty)
}

print("Review round 2: sync poll deadline (finding 3)")

/// Monotonic fake time: sleeping and slow requests advance it explicitly.
final class FakeUptime: @unchecked Sendable {
    private let lock = NSLock()
    private var current: Duration = .seconds(1_000)
    private var pauses: [Duration] = []
    var now: Duration { lock.withLock { current } }
    var slept: [Duration] { lock.withLock { pauses } }
    func advance(_ by: Duration) { lock.withLock { current += by } }
    func sleep(_ by: Duration) { lock.withLock { pauses.append(by); current += by } }
    var uptime: Uptime { { self.now } }
}

await harness.run("slow history reads stop polling at the elapsed deadline, not the attempt count") {
    let clock = FakeUptime()
    // Every history read takes 100 s (fake time), like a server answering at the timeout.
    let slow = HandlerTransport { request in
        clock.advance(.seconds(100))
        return (200, runJSON(9, "spotify", status: "running"))
    }
    let client = Client(transport: slow, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    let start = clock.now
    let error = try await expectThrows {
        try await client.waitForRun(.spotify, id: 9, interval: .seconds(2), deadline: .seconds(180), attempts: 90)
    }
    try expectEqual(error as? ClientError, .syncPending)
    // Reads at 0 s and 102 s; at 202 s the deadline has passed, so no third read.
    try expectEqual(slow.requests.count, 2)
    try expectEqual(clock.now - start, .seconds(202))
    try expectEqual(clock.slept, [.seconds(2)])
}

await harness.run("the last pause is shortened to end at the deadline") {
    let clock = FakeUptime()
    let transport = HandlerTransport { _ in (200, runJSON(9, "spotify", status: "running")) }
    let client = Client(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    _ = try await expectThrows {
        try await client.waitForRun(.spotify, id: 9, interval: .seconds(50), deadline: .seconds(180), attempts: 90)
    }
    try expectEqual(clock.slept, [.seconds(50), .seconds(50), .seconds(50), .seconds(30)])
    try expectEqual(transport.requests.count, 4) // at 0, 50, 100, 150 s
    let finishing = HandlerTransport { _ in
        clock.now >= .seconds(1_000 + 180 + 170)
            ? (200, runJSON(9, "spotify", status: "ok", events: 2))
            : (200, runJSON(9, "spotify", status: "running"))
    }
    let client2 = Client(transport: finishing, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    let run = try await client2.waitForRun(.spotify, id: 9, interval: .seconds(10), deadline: .seconds(180))
    try expectEqual(run.eventsIngested, 2) // a run finishing just before the deadline is seen
}

await harness.run("a store sync against a slow history releases Sync now at the deadline") {
    let clock = FakeUptime()
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true {
            clock.advance(.seconds(15)) // the request timeout, every time
            return (503, #"{"detail":"busy","errors":[]}"#)
        }
        return liveAnswer(request)
    }
    // Production defaults: 2 s interval, 90 attempts, 180 s deadline.
    let store = Store(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    let start = clock.now
    store.sync(.spotify)
    try expect(store.syncing.contains(.spotify))
    await store.settle()
    try expect(store.syncing.isEmpty)
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    let reads = transport.count("GET :8080/api/v1/connectors/spotify/runs")
    // 15 s reads + 2 s pauses: 11 reads reach 185 s; the attempt count alone would allow 90.
    try expectEqual(reads, 11)
    try expect(clock.now - start <= .seconds(180 + 15), "released \(clock.now - start) after the POST")
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
}

await harness.run("a real-time slow history is released near the deadline") {
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true {
            try await Task.sleep(for: .milliseconds(100))
            return (503, #"{"detail":"busy","errors":[]}"#)
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, pollInterval: .milliseconds(10), pollAttempts: 1_000,
                      pollDeadline: .milliseconds(250))
    let started = ContinuousClock.now
    store.sync(.spotify)
    await store.settle()
    let elapsed = ContinuousClock.now - started
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    let reads = transport.count("GET :8080/api/v1/connectors/spotify/runs")
    try expect(reads >= 2 && reads <= 3, "\(reads) reads")
    try expect(elapsed < .seconds(2), "took \(elapsed)")
}

print("Follow-up: in-flight history reads are bounded by the sync deadline (round 3)")

/// Runs `body` and reports whether it finished within `limit` of real time; a regression that
/// never releases then fails the check instead of hanging the run.
@MainActor
func finishes(within limit: Duration, _ body: @escaping @MainActor () async -> Void) async throws -> Bool {
    let done = Box(false)
    let task = Task { @MainActor in
        await body()
        done.update { $0 = true }
    }
    let started = ContinuousClock.now
    while !done.value, ContinuousClock.now - started < limit {
        try await Task.sleep(for: .milliseconds(10))
    }
    if !done.value { task.cancel() }
    return done.value
}

await harness.run("control: URLSession's own timeout does not stop a trickling response") {
    // Shows why the transport needs its own bound: the idle timeout restarts with every byte.
    let server = try TrickleServer(trickle: .milliseconds(150))
    defer { server.stop() }
    let configuration = URLSessionConfiguration.ephemeral
    configuration.timeoutIntervalForRequest = 0.6
    let session = URLSession(configuration: configuration)
    defer { session.invalidateAndCancel() }
    let url = try unwrap(URL(string: "http://127.0.0.1:\(server.port)/api/v1/connectors/spotify/runs"))
    var request = URLRequest(url: url)
    request.timeoutInterval = 0.6
    let done = Box(false)
    let task = Task {
        _ = try? await session.data(for: request)
        done.update { $0 = true }
    }
    try await Task.sleep(for: .milliseconds(1_500))
    try expect(!done.value, "URLSession ended a trickling response on its own")
    try expect(server.trickled >= 5, "only \(server.trickled) bytes trickled")
    task.cancel()
    _ = await task.value
}

await harness.run("the URLSession transport cuts a trickling response off at its total timeout") {
    let server = try TrickleServer(trickle: .milliseconds(150))
    defer { server.stop() }
    let url = try unwrap(URL(string: "http://127.0.0.1:\(server.port)/api/v1/connectors/spotify/runs"))
    var request = URLRequest(url: url)
    request.timeoutInterval = 0.6
    let transport = URLSessionTransport()
    let started = ContinuousClock.now
    let outcome = Box<(any Error)?>(nil)
    // Guarded by real time, so a transport without its own bound fails here instead of hanging.
    let ended = try await finishes(within: .seconds(3)) {
        do { _ = try await transport.send(request) } catch { outcome.update { $0 = error } }
    }
    let elapsed = ContinuousClock.now - started
    try expect(ended, "the trickling request was still running after 3 s")
    let error = try unwrap(outcome.value)
    try expectEqual((error as? URLError)?.code, .timedOut)
    try expect(elapsed >= .milliseconds(550) && elapsed < .milliseconds(1_200), "took \(elapsed)")
    // Bytes kept arriving well within the idle timeout, so only the total bound ended it.
    try expect(server.trickled >= 2, "only \(server.trickled) bytes trickled")
    // A normal answer through the same transport still works.
    let fast = try unwrap(URL(string: "http://127.0.0.1:\(server.port)/api/v1/connectors/spotify/sync"))
    var post = URLRequest(url: fast)
    post.httpMethod = "POST"
    post.timeoutInterval = 0.6
    let (data, response) = try await transport.send(post)
    try expectEqual(response.statusCode, 202)
    try expectEqual(String(decoding: data, as: UTF8.self), #"{"run_id":7}"#)
}

await harness.run("real transport: Sync now against a trickling history is released at the deadline") {
    // First history read answers "running" at once; the second trickles forever and must be
    // cut off when the elapsed budget runs out, not 15 s (or never) later.
    let server = try TrickleServer(trickle: .milliseconds(150), fastRuns: 1)
    defer { server.stop() }
    let address = try unwrap(ServerAddress("http://127.0.0.1:\(server.port)"))
    let store = Store(server: address, pollInterval: .milliseconds(300), pollAttempts: 1_000,
                      pollDeadline: .milliseconds(900))
    let started = ContinuousClock.now
    store.sync(.spotify)
    try expect(store.syncing.contains(.spotify))
    let released = try await finishes(within: .seconds(5)) { await store.settle() }
    let elapsed = ContinuousClock.now - started
    try expect(released, "Sync now still busy after 5 s")
    try expect(store.syncing.isEmpty)
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    try expectEqual(server.count("POST /api/v1/connectors/spotify/sync"), 1)
    try expectEqual(server.count("GET /api/v1/connectors/spotify/runs"), 2)
    try expect(server.trickled >= 2, "only \(server.trickled) bytes trickled")
    // Deadline 0.9 s after acceptance; allow the POST and scheduling slack, far below 15 s.
    try expect(elapsed >= .milliseconds(880) && elapsed < .milliseconds(1_600), "released after \(elapsed)")
    try expectEqual(server.count("GET /api/v1/health"), 0) // unconfirmed: no reload
}

/// Fake-time transport that honours the `HTTPTransport` contract: a history read needing
/// `takes` ends after `min(takes, request.timeoutInterval)` with `URLError(.timedOut)` when
/// the limit is shorter. Records each history read's timeout.
func boundedHistory(_ clock: FakeUptime, timeouts: Box<[TimeInterval]>, takes: @escaping @Sendable (Int) -> Duration,
                    status: Int = 200) -> HandlerTransport
{
    HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true {
            let read = timeouts.update { $0.append(request.timeoutInterval); return $0.count }
            let limit = Duration.seconds(request.timeoutInterval)
            let needed = takes(read)
            if needed > limit {
                clock.advance(limit)
                throw URLError(.timedOut)
            }
            clock.advance(needed)
            return (status, status == 200 ? runJSON(7, "spotify", status: "running") : #"{"detail":"busy"}"#)
        }
        return liveAnswer(request)
    }
}

await harness.run("injected clock: a final read after 178 s gets 2 s and Sync now is released at 180 s") {
    // The reviewer's scenario: 178 s pass between the first and second read; the second read
    // trickles for 21 s. It may only take the 2 s left, so the release is at 180 s, not 199 s.
    let clock = FakeUptime()
    let timeouts = Box<[TimeInterval]>([])
    let transport = boundedHistory(clock, timeouts: timeouts, takes: { $0 == 1 ? .zero : .seconds(21) })
    let pauses = Box(0)
    let store = Store(transport: transport, sleep: { pause in
        clock.sleep(pause)
        if pauses.update({ $0 += 1; return $0 }) == 1 { clock.advance(.seconds(176)) } // 2 s + 176 s
    }, uptime: clock.uptime)
    let start = clock.now
    store.sync(.spotify)
    await store.settle()
    try expect(store.syncing.isEmpty)
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    try expectEqual(timeouts.value, [15, 2])
    try expectEqual(clock.now - start, .seconds(180))
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
}

await harness.run("injected clock: every history read gets min(15 s, time left), release exactly at 180 s") {
    // Each read hangs until its timeout (production defaults: 2 s pauses, 180 s deadline).
    let clock = FakeUptime()
    let timeouts = Box<[TimeInterval]>([])
    let transport = boundedHistory(clock, timeouts: timeouts, takes: { _ in .seconds(60) })
    let store = Store(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    let start = clock.now
    store.sync(.spotify)
    await store.settle()
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    // Reads start at 0, 17, …, 170 s; the eleventh has only 10 s left.
    try expectEqual(timeouts.value, Array(repeating: 15, count: 10) + [10])
    try expectEqual(clock.now - start, .seconds(180))
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
}

await harness.run("injected clock: a fast run finishing within the budget is still confirmed") {
    let clock = FakeUptime()
    let timeouts = Box<[TimeInterval]>([])
    let reads = Box(0)
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true {
            timeouts.update { $0.append(request.timeoutInterval) }
            clock.advance(.seconds(1))
            let read = reads.update { $0 += 1; return $0 }
            return (200, runJSON(7, "spotify", status: read < 3 ? "running" : "ok", events: 4))
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    store.sync(.spotify)
    await store.settle()
    guard case .finished(_, let events) = store.syncNotes[.spotify] else {
        throw CheckFailure(description: "expected finished, got \(String(describing: store.syncNotes[.spotify]))")
    }
    try expectEqual(events, 4)
    try expectEqual(timeouts.value, [15, 15, 15])
}

print("Follow-up: button release and absolute deadlines (fix round 1)")

await harness.run("terminal ok at the end of the budget releases Sync now while a slow reload continues") {
    let clock = FakeUptime()
    let reload = Gate()
    let secondRuns = Gate()
    let posts = Box(0)
    let transport = HandlerTransport(honorsCancellation: false) { request in
        if request.httpMethod == "POST" {
            return (202, posts.update { $0 += 1; return $0 } == 1 ? #"{"run_id":7}"# : #"{"run_id":8}"#)
        }
        if request.url?.path.hasSuffix("/runs") == true {
            if posts.value >= 2 {
                await secondRuns.wait()
                return (200, runJSON(8, "spotify", status: "running"))
            }
            clock.advance(.seconds(179)) // the terminal result arrives 1 s before the deadline
            return (200, runJSON(7, "spotify", status: "ok", events: 3))
        }
        if request.url?.path == "/api/v1/health" { await reload.wait() } // the reload trickles
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    store.sync(.spotify)
    try expect(store.syncing.contains(.spotify))
    try await eventually("reload never started") { await reload.arrivals > 0 }
    // The result is known and the reload is still running: the button must already be free.
    try expect(store.syncing.isEmpty, "Sync now still busy during the reload")
    try expect(store.refreshing)
    guard case .finished(_, let events) = store.syncNotes[.spotify] else {
        throw CheckFailure(description: "expected finished, got \(String(describing: store.syncNotes[.spotify]))")
    }
    try expectEqual(events, 3)
    // A new sync can start while the old reload runs, and the old task's end must not clear it.
    store.sync(.spotify)
    try expect(store.syncing.contains(.spotify))
    try await eventually("second sync never polled") { await secondRuns.arrivals > 0 }
    try expectEqual(store.syncNotes[.spotify], nil)
    await reload.release()
    try await eventually("reload never finished") { !store.refreshing }
    try expectEqual(store.publishedLoads, 1) // the reload still ran and was published
    try expect(store.syncing.contains(.spotify), "the finished reload ended the second sync")
    await secondRuns.release()
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000"))) // ends the polling run
    await store.settle()
}

await harness.run("a server switch during the post-sync reload discards it and keeps the slot free") {
    let reload = Gate()
    let transport = HandlerTransport(honorsCancellation: false) { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true { return (200, runJSON(7, "spotify", status: "ok")) }
        if request.url?.port == 8080, request.url?.path == "/api/v1/health" { await reload.wait() }
        return liveAnswer(request, zone: request.url?.port == 8080 ? "Asia/Tokyo" : "UTC")
    }
    let store = Store(transport: transport, sleep: { _ in })
    store.sync(.spotify)
    try await eventually("reload never started") { await reload.arrivals > 0 }
    try expect(store.syncing.isEmpty)
    store.setServer(try unwrap(ServerAddress("http://127.0.0.1:9000")))
    await reload.release()
    await store.settle()
    try expect(store.snapshot.health?.timezone != "Asia/Tokyo", "A's reload was published for B")
}

await harness.run("a terminal result read after the poll deadline is unconfirmed (client)") {
    for status in ["ok", "error"] {
        let clock = FakeUptime()
        let transport = HandlerTransport { _ in
            clock.advance(.seconds(15) + .milliseconds(1)) // the read ends just past the 15 s budget
            return (200, runJSON(9, "spotify", status: status, events: 1, error: status == "error" ? "boom" : nil))
        }
        let client = Client(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
        let error = try await expectThrows {
            try await client.waitForRun(.spotify, id: 9, interval: .seconds(2), deadline: .seconds(15), attempts: 90)
        }
        try expectEqual(error as? ClientError, .syncPending)
        try expectEqual(transport.requests.count, 1)
    }
    // Control: the same read ending exactly at the deadline is still accepted.
    let clock = FakeUptime()
    let transport = HandlerTransport { _ in
        clock.advance(.seconds(15))
        return (200, runJSON(9, "spotify", status: "ok", events: 1))
    }
    let client = Client(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    let run = try await client.waitForRun(.spotify, id: 9, interval: .seconds(2), deadline: .seconds(15), attempts: 90)
    try expectEqual(run.eventsIngested, 1)
}

await harness.run("a terminal result after the poll deadline leaves Sync now free, unconfirmed, with no reload") {
    let clock = FakeUptime()
    let transport = HandlerTransport { request in
        if request.httpMethod == "POST" { return (202, #"{"run_id":7}"#) }
        if request.url?.path.hasSuffix("/runs") == true {
            clock.advance(.seconds(181))
            return (200, runJSON(7, "spotify", status: "ok", events: 5))
        }
        return liveAnswer(request)
    }
    let store = Store(transport: transport, sleep: { clock.sleep($0) }, uptime: clock.uptime)
    store.sync(.spotify)
    await store.settle()
    try expect(store.syncing.isEmpty)
    try expectEqual(store.syncNotes[.spotify], .unconfirmed(SyncNote.unconfirmedMessage))
    try expectEqual(transport.count("GET :8080/api/v1/health"), 0)
}

await harness.run("the transport deadline discards a response that finishes just after it") {
    let clock = ContinuousClock()
    // The timer never fires (the situation a late timer produces); the operation ignores the
    // deadline and answers 40 ms after it. The answer must not count.
    let never: @Sendable (ContinuousClock.Instant) async throws -> Void = { _ in try await Task.sleep(for: .seconds(60)) }
    let deadline = clock.now.advanced(by: .milliseconds(60))
    let error = try await expectThrows {
        try await URLSessionTransport.bounded(until: deadline, clock: clock, timer: never) {
            try? await Task.sleep(for: .milliseconds(100))
            return "late"
        }
    }
    try expectEqual((error as? URLError)?.code, .timedOut)
    // Controls: an answer well inside the deadline is returned; so is one on the real timer.
    let early = try await URLSessionTransport.bounded(
        until: clock.now.advanced(by: .seconds(5)), clock: clock, timer: never
    ) { "early" }
    try expectEqual(early, "early")
    let started = clock.now
    let hung = try await expectThrows {
        try await URLSessionTransport.bounded(until: started.advanced(by: .milliseconds(200)), clock: clock) {
            try await Task.sleep(for: .seconds(60))
            return "never"
        }
    }
    try expectEqual((hung as? URLError)?.code, .timedOut)
    let elapsed = clock.now - started
    try expect(elapsed >= .milliseconds(200) && elapsed < .milliseconds(450), "timer fired after \(elapsed)")
}

print("\n\(harness.passed) passed, \(harness.failed.count) failed")
if !harness.failed.isEmpty {
    print("Failed: " + harness.failed.joined(separator: ", "))
    exit(1)
}
