import StatquestKit
import SwiftUI

@main
struct StatquestApp: App {
    // `@State` is a macro in the macOS 27 SDK and its plugin ships only with Xcode, so state is
    // declared as a plain `State` value to keep the app buildable with the Command Line Tools.
    private var modelState = State(wrappedValue: AppModel())
    private var model: AppModel { modelState.wrappedValue }

    init() {
        #if DEBUG
        PageRenderer.runIfRequested(model)
        #endif
    }

    var body: some Scene {
        Window("Statquest", id: "main") {
            RootView(model: model)
                .frame(minWidth: 860, minHeight: 580)
        }
        .defaultSize(width: 1120, height: 780)
        .commands {
            CommandGroup(after: .toolbar) {
                Button("Reload Data") { Task { await model.refresh() } }
                    .keyboardShortcut("r")
                    .disabled(model.refreshing)
            }
        }
    }
}

/// Outcome of the last manual sync of a source, shown next to its refresh button.
enum SyncNote: Equatable {
    case finished(Date, events: Int)
    case failed(String)
}

@MainActor @Observable
final class AppModel {
    static let serverKey = "serverAddress"

    private(set) var server: ServerAddress
    private(set) var snapshot = Snapshot()
    private(set) var refreshing = false
    private(set) var syncing: Set<Source> = []
    private(set) var syncNotes: [Source: SyncNote] = [:]
    private var avatars: [Int: NSImage] = [:]
    private var generation = 0
    private var pending = false

    init() {
        let saved = UserDefaults.standard.string(forKey: Self.serverKey).flatMap(ServerAddress.init)
        server = saved ?? .standard
    }

    private let transport = URLSessionTransport()
    var client: Client { Client(server: server, transport: transport) }

    /// Reloads everything. A call made while a reload runs queues one more pass, so data
    /// requested after a sync or a server change is never dropped.
    func refresh() async {
        guard !refreshing else {
            pending = true
            return
        }
        refreshing = true
        defer { refreshing = false }
        repeat {
            pending = false
            let started = generation
            let next = await Loader(client: client).load()
            if started == generation { snapshot = next } else { pending = true }
        } while pending && !Task.isCancelled
    }

    /// Starts a manual pull and reloads only after the sync history reports the run finished.
    func sync(_ source: Source) async {
        guard source.isPullable, syncing.insert(source).inserted else { return }
        defer { syncing.remove(source) }
        syncNotes[source] = nil
        do {
            let run = try await client.sync(source)
            syncNotes[source] = .finished(run.finishedAt ?? .now, events: run.eventsIngested)
        } catch {
            syncNotes[source] = .failed(Failure(error).message)
        }
        await refresh()
    }

    /// Returns false when the text is not a loopback HTTP address.
    func setServer(_ text: String) -> Bool {
        guard let address = ServerAddress(text) else { return false }
        if address != server {
            server = address
            generation += 1
            snapshot = Snapshot()
            avatars = [:]
            UserDefaults.standard.set(address.description, forKey: Self.serverKey)
            Task { await refresh() }
        }
        return true
    }

    func avatar(_ id: Int) async -> NSImage? {
        if let cached = avatars[id] { return cached }
        guard let data = try? await client.avatar(id: id), let image = NSImage(data: data) else { return nil }
        avatars[id] = image
        return image
    }
}
