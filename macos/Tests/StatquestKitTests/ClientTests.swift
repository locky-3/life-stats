import Foundation
import Testing
@testable import StatquestKit

@Test func dailyMetricsKeepQueryValuesIntact() throws {
    let client = Client()
    let url = client.url("metrics/daily", query: ["source": "apple_health", "kinds": "steps,sleep"])
    let components = try #require(URLComponents(url: url, resolvingAgainstBaseURL: false))
    #expect(components.host == "127.0.0.1")
    #expect(components.port == 8080)
    #expect(components.path == "/api/v1/metrics/daily")
    #expect(components.queryItems?.contains(URLQueryItem(name: "kinds", value: "steps,sleep")) == true)
}

@Test func timestampsWithAndWithoutFractionsDecode() throws {
    let decoder = Client.decoder()
    let health = try decoder.decode(Health.self, from: Data("""
    {"timezone":"Europe/Warsaw","demo_mode":false,"last_recompute_at":"2026-12-05T13:42:12.123456Z"}
    """.utf8))
    #expect(health.lastRecomputeAt != nil)
    #expect(!health.demoMode)
    let rows = try decoder.decode([Event].self, from: Data("""
    [{"source":"github","source_event_id":"a","kind":"commit","ts":"2026-12-05T13:42:12+00:00",
    "value":1,"unit":"count","attributes":{"repo":"tester/project","part":4,"raw":null}}]
    """.utf8))
    #expect(rows.first?.attributes["repo"]?.text == "tester/project")
}
