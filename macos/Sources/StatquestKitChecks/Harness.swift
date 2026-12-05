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
