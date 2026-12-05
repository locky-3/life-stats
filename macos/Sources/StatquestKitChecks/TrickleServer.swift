import Darwin
import Foundation

/// A real HTTP/1.1 server on 127.0.0.1 (ephemeral port) for checks that need the production
/// `URLSessionTransport`. `POST …/sync` answers 202 at once. The first `fastRuns` requests to
/// `GET …/runs` answer at once with a running run; later ones send headers promising a large
/// body and then trickle one byte every `trickle`, so URLSession's idle request timeout keeps
/// restarting and never fires. Everything else is 404. Every response closes its connection.
///
/// It only uses threads it created and stops them in `stop()` (no external processes).
final class TrickleServer: @unchecked Sendable {
    let port: Int
    private let listener: Int32
    private let trickle: Duration
    private let fastRuns: Int
    private let lock = NSLock()
    private let threads = DispatchGroup()
    private var stopped = false
    private var received: [String] = []
    private var trickledBytes = 0

    init(trickle: Duration, fastRuns: Int = 0) throws {
        self.trickle = trickle
        self.fastRuns = fastRuns
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw CheckFailure(description: "socket() failed: \(errno)") }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = 0
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        let size = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, size) }
        }
        guard bound == 0, listen(fd, 16) == 0 else {
            close(fd)
            throw CheckFailure(description: "bind/listen failed: \(errno)")
        }
        var actual = sockaddr_in()
        var length = size
        _ = withUnsafeMutablePointer(to: &actual) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(fd, $0, &length) }
        }
        listener = fd
        port = Int(UInt16(bigEndian: actual.sin_port))
        threads.enter()
        Thread.detachNewThread { [self] in
            acceptLoop()
            threads.leave()
        }
    }

    /// `"METHOD /path"` (no query) of every request received so far.
    var requests: [String] { lock.withLock { received } }
    func count(_ key: String) -> Int { requests.filter { $0 == key }.count }
    /// Body bytes trickled so far, over all slow responses.
    var trickled: Int { lock.withLock { trickledBytes } }
    private var isStopped: Bool { lock.withLock { stopped } }

    /// Stops accepting, ends every trickle and waits (≤ 2 s) for the server's threads.
    func stop() {
        lock.withLock { stopped = true }
        _ = threads.wait(timeout: .now() + 2)
        close(listener)
    }

    private func acceptLoop() {
        while !isStopped {
            var waiting = pollfd(fd: listener, events: Int16(POLLIN), revents: 0)
            guard poll(&waiting, 1, 50) > 0 else { continue }
            let connection = accept(listener, nil, nil)
            guard connection >= 0 else { continue }
            var yes: Int32 = 1
            setsockopt(connection, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
            threads.enter()
            Thread.detachNewThread { [self] in
                serve(connection)
                close(connection)
                threads.leave()
            }
        }
    }

    private func serve(_ connection: Int32) {
        guard let head = readHead(connection) else { return }
        let line = head.split(separator: "\r\n", maxSplits: 1).first.map(String.init) ?? ""
        let parts = line.split(separator: " ")
        guard parts.count >= 2 else { return }
        let method = String(parts[0])
        let path = String(parts[1].split(separator: "?", maxSplits: 1)[0])
        let key = "\(method) \(path)"
        let runsSoFar: Int = lock.withLock {
            received.append(key)
            return received.filter { $0.hasPrefix("GET ") && $0.hasSuffix("/runs") }.count
        }
        if method == "POST", path.hasSuffix("/sync") {
            respond(connection, status: "202 Accepted", body: #"{"run_id":7}"#)
        } else if method == "GET", path.hasSuffix("/runs") {
            if runsSoFar <= fastRuns {
                respond(connection, status: "200 OK", body: runJSON(7, "spotify", status: "running"))
            } else {
                trickleForever(connection)
            }
        } else {
            respond(connection, status: "404 Not Found", body: #"{"detail":"Not Found","errors":[]}"#)
        }
    }

    private func readHead(_ connection: Int32) -> String? {
        var bytes: [UInt8] = []
        var buffer = [UInt8](repeating: 0, count: 1024)
        while bytes.count < 16_384 {
            var waiting = pollfd(fd: connection, events: Int16(POLLIN), revents: 0)
            if isStopped { return nil }
            guard poll(&waiting, 1, 50) > 0 else { continue }
            let count = recv(connection, &buffer, buffer.count, 0)
            guard count > 0 else { return nil }
            bytes.append(contentsOf: buffer[0..<count])
            if let text = String(bytes: bytes, encoding: .utf8), text.contains("\r\n\r\n") { return text }
        }
        return nil
    }

    private func respond(_ connection: Int32, status: String, body: String) {
        let payload = Data(body.utf8)
        let head = "HTTP/1.1 \(status)\r\nContent-Type: application/json\r\nContent-Length: \(payload.count)\r\n"
            + "Connection: close\r\n\r\n"
        _ = write(connection, Data(head.utf8) + payload)
    }

    /// Promises a megabyte of JSON whitespace and sends one byte per `trickle` until the client
    /// goes away or the server stops.
    private func trickleForever(_ connection: Int32) {
        let head = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000000\r\n"
            + "Connection: close\r\n\r\n"
        guard write(connection, Data(head.utf8)) else { return }
        while !isStopped {
            guard write(connection, Data(" ".utf8)) else { return }
            lock.withLock { trickledBytes += 1 }
            Thread.sleep(forTimeInterval: Double(trickle.components.attoseconds) / 1e18
                + Double(trickle.components.seconds))
        }
    }

    private func write(_ connection: Int32, _ data: Data) -> Bool {
        data.withUnsafeBytes { raw in
            var offset = 0
            while offset < raw.count {
                let sent = send(connection, raw.baseAddress! + offset, raw.count - offset, 0)
                guard sent > 0 else { return false }
                offset += sent
            }
            return true
        }
    }
}

/// Thread-safe value box for state shared with `@Sendable` closures in checks.
final class Box<Value>: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Value
    init(_ value: Value) { stored = value }
    var value: Value { lock.withLock { stored } }
    func update<T>(_ change: (inout Value) -> T) -> T { lock.withLock { change(&stored) } }
}
