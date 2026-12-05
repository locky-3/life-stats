import Foundation
import StatquestKit

/// Minimal assertion harness. XCTest and swift-testing need Xcode; this runs with the
/// Command Line Tools via `swift run StatquestKitChecks` and exits non-zero on failure.
struct CheckFailure: Error, CustomStringConvertible {
    let description: String
}

@MainActor
final class Harness {
    private(set) var passed = 0
    private(set) var failed: [String] = []

    func run(_ name: String, _ body: () async throws -> Void) async {
        do {
            try await body()
            passed += 1
            print("  ok    \(name)")
        } catch {
            failed.append(name)
            print("  FAIL  \(name): \(error)")
        }
    }
}

func expect(
    _ condition: @autoclosure () throws -> Bool, _ message: @autoclosure () -> String = "",
    file: StaticString = #fileID, line: UInt = #line
) throws {
    guard try condition() else { throw CheckFailure(description: "\(file):\(line) \(message())") }
}

func expectEqual<T: Equatable>(
    _ actual: T, _ expected: T, file: StaticString = #fileID, line: UInt = #line
) throws {
    guard actual == expected else {
        throw CheckFailure(description: "\(file):\(line) expected \(expected), got \(actual)")
    }
}

func unwrap<T>(_ value: T?, file: StaticString = #fileID, line: UInt = #line) throws -> T {
    guard let value else { throw CheckFailure(description: "\(file):\(line) unexpected nil") }
    return value
}

@MainActor
func expectThrows<T>(
    _ body: () async throws -> T, file: StaticString = #fileID, line: UInt = #line
) async throws -> any Error {
    do {
        let value = try await body()
        throw CheckFailure(description: "\(file):\(line) expected an error, got \(value)")
    } catch let error as CheckFailure {
        throw error
    } catch {
        return error
    }
}

func fixture(_ name: String) throws -> Data {
    let url = try unwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try Data(contentsOf: url)
}

/// Transport that answers from a routing table and records every request. It never touches
/// the network, so checks also prove what the client would send.
final class StubTransport: HTTPTransport, @unchecked Sendable {
    struct Reply {
        let status: Int
        let body: Data
    }

    private let lock = NSLock()
    private var routes: [String: [Reply]] = [:]
    private var failures: [String: URLError.Code] = [:]
    private(set) var requests: [URLRequest] = []

    /// `key` is `"METHOD /api/v1/path"` (no query). Multiple replies are served in order;
    /// the last one repeats.
    func on(_ key: String, status: Int = 200, json: String) {
        on(key, status: status, body: Data(json.utf8))
    }

    func on(_ key: String, status: Int = 200, body: Data) {
        lock.withLock { routes[key, default: []].append(Reply(status: status, body: body)) }
    }

    func fail(_ key: String, _ code: URLError.Code) {
        lock.withLock { failures[key] = code }
    }

    var paths: [String] { lock.withLock { requests.map { $0.url?.path ?? "" } } }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let key = "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")"
        let (reply, failure): (Reply?, URLError.Code?) = lock.withLock {
            requests.append(request)
            if let code = failures[key] { return (nil, code) }
            guard var queue = routes[key], let first = queue.first else { return (nil, nil) }
            if queue.count > 1 { queue.removeFirst(); routes[key] = queue }
            return (first, nil)
        }
        if let failure { throw URLError(failure) }
        let chosen = reply ?? Reply(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8))
        let response = HTTPURLResponse(
            url: request.url!, statusCode: chosen.status, httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (chosen.body, response)
    }
}

/// Holds requests until `release()`, so checks can interleave work deterministically.
actor Gate {
    private var isOpen = false
    private var waiters: [CheckedContinuation<Void, Never>] = []
    private(set) var arrivals = 0

    func wait() async {
        arrivals += 1
        if isOpen { return }
        await withCheckedContinuation { waiters.append($0) }
    }

    func release() {
        isOpen = true
        for waiter in waiters { waiter.resume() }
        waiters = []
    }
}

/// Transport that answers through a closure (which may suspend on a `Gate`) and records
/// requests. Like `URLSession`, it reports `URLError(.cancelled)` when the calling task was
/// cancelled while the request was in flight.
final class HandlerTransport: HTTPTransport, @unchecked Sendable {
    typealias Handler = @Sendable (URLRequest) async throws -> (Int, String)
    private let lock = NSLock()
    private var recorded: [URLRequest] = []
    private let handler: Handler
    /// false: answer even after cancellation, like a response that raced the cancel.
    private let honorsCancellation: Bool

    init(honorsCancellation: Bool = true, _ handler: @escaping Handler) {
        self.honorsCancellation = honorsCancellation
        self.handler = handler
    }

    var requests: [URLRequest] { lock.withLock { recorded } }

    /// Requests whose `METHOD :port/path` equals `key`, e.g. `"GET :8080/api/v1/health"`.
    func count(_ key: String) -> Int {
        requests.filter { "\($0.httpMethod ?? "GET") :\($0.url?.port ?? 0)\($0.url?.path ?? "")" == key }.count
    }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        lock.withLock { recorded.append(request) }
        let (status, body) = try await handler(request)
        if honorsCancellation, Task.isCancelled { throw URLError(.cancelled) }
        let response = HTTPURLResponse(
            url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (Data(body.utf8), response)
    }
}

/// Minimal live (non-demo) server answers, keyed by path; `zone` tells servers apart.
func liveAnswer(_ request: URLRequest, zone: String = "UTC", github: Bool = true) -> (Int, String) {
    switch request.url?.path ?? "" {
    case "/api/v1/health":
        return (200, #"{"status":"ok","demo_mode":false,"timezone":"\#(zone)","last_recompute_at":null}"#)
    case "/api/v1/connectors":
        return (200, """
        [{"id":"github","enabled":\(github),"configured":\(github),"modes":["pull"],"events_total":0},
         {"id":"spotify","enabled":true,"configured":true,"modes":["pull"],"events_total":0},
         {"id":"apple_health","enabled":true,"configured":true,"modes":["push"],"events_total":0}]
        """)
    case "/api/v1/events":
        return (200, #"{"items":[],"next_before":null,"next_cursor":null}"#)
    case "/api/v1/metrics/daily":
        return (200, "[]")
    case "/api/v1/connectors/github/profile":
        return (200, #"{"login":"tester","name":null,"avatar_id":42,"repositories":[],"total_contributions":null,"days":[],"partial":false}"#)
    default:
        return (404, #"{"detail":"Not Found","errors":[]}"#)
    }
}

func runJSON(_ id: Int, _ source: String, status: String, events: Int = 0, error: String? = nil) -> String {
    let finished = status == "running" ? "null" : #""2026-12-05T10:00:03Z""#
    let detail = error.map { #""\#($0)""# } ?? "null"
    return #"[{"id":\#(id),"connector_id":"\#(source)","trigger":"manual","started_at":"2026-12-05T10:00:00Z","finished_at":\#(finished),"status":"\#(status)","events_ingested":\#(events),"error":\#(detail)}]"#
}

/// Polls `condition` (yielding and sleeping briefly) until it holds or two seconds pass.
@MainActor
func eventually(
    _ message: String = "condition never held", file: StaticString = #fileID, line: UInt = #line,
    _ condition: () async -> Bool
) async throws {
    for _ in 0..<400 {
        if await condition() { return }
        try await Task.sleep(for: .milliseconds(5))
    }
    throw CheckFailure(description: "\(file):\(line) \(message)")
}

/// Gives detached work a chance to run (used before asserting that something did NOT happen).
func quiesce() async {
    for _ in 0..<20 {
        await Task.yield()
        try? await Task.sleep(for: .milliseconds(5))
    }
}
