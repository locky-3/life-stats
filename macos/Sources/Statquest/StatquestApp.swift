import StatquestKit
import SwiftUI

@main
struct StatquestApp: App {
    private var dashboard = State(wrappedValue: Dashboard())
    private var model: Dashboard { dashboard.wrappedValue }

    var body: some Scene {
        WindowGroup {
            DashboardView(model: model)
                .frame(minWidth: 800, minHeight: 560)
        }
        .defaultSize(width: 1080, height: 760)
        .commands {
            CommandGroup(after: .toolbar) {
                Button("Odśwież Statquest") { Task { await model.refresh() } }
                    .keyboardShortcut("r")
                    .disabled(model.refreshing)
            }
        }
    }
}

@MainActor @Observable
final class Dashboard {
    let client = Client()
    var health: Health?
    var connectors: [String: Connector] = [:]
    var data: [Source: SourceData] = [:]
    var errors: [Source: String] = [:]
    var profile: Profile?
    var profileError: String?
    var connectionError: String?
    var refreshedAt: Date?
    var refreshing = false
    var syncing: Set<Source> = []
    var syncErrors: [Source: String] = [:]

    func refresh() async {
        guard !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        do {
            async let nextHealth = client.health()
            async let nextConnectors = client.connectors()
            let (health, connectors) = try await (nextHealth, nextConnectors)
            if self.health?.demoMode != health.demoMode {
                data = [:]
                profile = nil
            }
            self.health = health
            self.connectors = Dictionary(uniqueKeysWithValues: connectors.map { ($0.id, $0) })
            connectionError = nil

            await withTaskGroup(of: Void.self) { group in
                for source in Source.allCases {
                    group.addTask { await self.refreshSource(source) }
                }
                group.addTask { await self.refreshProfile() }
            }
            refreshedAt = .now
        } catch is CancellationError {
            return
        } catch {
            if !Task.isCancelled { connectionError = error.localizedDescription }
        }
    }

    private func refreshSource(_ source: Source) async {
        let connector = connectors[source.rawValue]
        let real = source == .appleHealth ? (connector?.eventsTotal ?? 0) > 0 : connector?.enabled == true
        let demo = health?.demoMode == true && !real
        guard demo || real || (source == .appleHealth && connector?.enabled == true) else {
            data.removeValue(forKey: source)
            errors.removeValue(forKey: source)
            return
        }
        if data[source]?.isDemo != demo { data.removeValue(forKey: source) }
        do {
            data[source] = try await client.source(source, demo: demo)
            errors.removeValue(forKey: source)
        } catch {
            if !Task.isCancelled { errors[source] = error.localizedDescription }
        }
    }

    private func refreshProfile() async {
        guard connectors[Source.github.rawValue]?.enabled == true else {
            profile = health?.demoMode == true ? .demo : nil
            profileError = nil
            return
        }
        if profile?.login == Profile.demo.login { profile = nil }
        do {
            profile = try await client.profile()
            profileError = nil
        } catch {
            if !Task.isCancelled { profileError = error.localizedDescription }
        }
    }

    func sync(_ source: Source) async {
        guard syncing.insert(source).inserted else { return }
        defer { syncing.remove(source) }
        syncErrors.removeValue(forKey: source)
        do {
            try await client.sync(source)
            if !refreshing {
                await refresh()
            } else {
                await refreshSource(source)
            }
        } catch {
            if !Task.isCancelled { syncErrors[source] = error.localizedDescription }
        }
    }

    var timeZone: TimeZone {
        health.flatMap { TimeZone(identifier: $0.timezone) } ?? .current
    }
}
