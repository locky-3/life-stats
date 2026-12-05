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

print("\n\(harness.passed) passed, \(harness.failed.count) failed")
if !harness.failed.isEmpty {
    print("Failed: " + harness.failed.joined(separator: ", "))
    exit(1)
}
