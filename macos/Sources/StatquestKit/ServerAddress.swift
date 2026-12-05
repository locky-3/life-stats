import Foundation

/// The Statquest server the app talks to. Only plain HTTP on a loopback host is accepted:
/// the desktop client reads the local Docker server and never reaches out over the network.
public struct ServerAddress: Equatable, Sendable, CustomStringConvertible {
    public static let loopbackHosts: Set<String> = ["127.0.0.1", "localhost", "::1"]
    public static let standard = ServerAddress(validatedHost: "127.0.0.1", port: 8080)

    public let host: String
    public let port: Int

    private init(validatedHost host: String, port: Int) {
        self.host = host
        self.port = port
    }

    /// Accepts `http://<loopback>[:port][/]`, e.g. `http://127.0.0.1:8080` or `localhost:8000`.
    /// Rejects other schemes, non-loopback hosts, credentials, paths, queries and fragments.
    public init?(_ text: String) {
        var raw = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !raw.contains("://") { raw = "http://" + raw }
        guard let parts = URLComponents(string: raw),
              parts.scheme?.lowercased() == "http",
              parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/",
              let rawHost = parts.host?.lowercased()
        else { return nil }
        let host = rawHost.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        guard Self.loopbackHosts.contains(host) else { return nil }
        let port = parts.port ?? 80
        guard (1...65_535).contains(port) else { return nil }
        self.init(validatedHost: host, port: port)
    }

    public var description: String {
        let shown = host.contains(":") ? "[\(host)]" : host
        return "http://\(shown):\(port)"
    }

    /// Builds `/api/v1/<path>` on this server. Query items are sorted for stable URLs and
    /// percent-encoded. Each path segment is encoded separately.
    public func url(_ path: String, query: [String: String] = [:]) -> URL {
        var components = URLComponents()
        components.scheme = "http"
        if host.contains(":") { components.percentEncodedHost = "[\(host)]" } else { components.host = host }
        components.port = port
        let segments = path.split(separator: "/").map {
            String($0).addingPercentEncoding(withAllowedCharacters: .urlPathAllowed.subtracting(["/"])) ?? ""
        }
        components.percentEncodedPath = "/api/v1/" + segments.joined(separator: "/")
        if !query.isEmpty {
            // `+` would be read as a space by the server, so it is escaped along with `&` and `=`.
            let allowed = CharacterSet.urlQueryAllowed.subtracting(["+", "&", "=", "#"])
            func encode(_ text: String) -> String { text.addingPercentEncoding(withAllowedCharacters: allowed) ?? "" }
            components.percentEncodedQueryItems = query.sorted { $0.key < $1.key }.map {
                URLQueryItem(name: encode($0.key), value: encode($0.value))
            }
        }
        // Host is one of the loopback literals and the port is range-checked, so this cannot fail.
        return components.url!
    }

    /// True when `url` points at this server's API, used to guard every outgoing request.
    public func owns(_ url: URL) -> Bool {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        let host = (parts.host ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "[]")).lowercased()
        return parts.scheme == "http" && host == self.host && (parts.port ?? 80) == port
            && parts.path.hasPrefix("/api/v1/")
    }
}
