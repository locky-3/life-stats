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

/// The window's model: persistence and AppKit glue around `Store`, which owns the reload,
/// sync and avatar work and scopes it to the current server.
@MainActor
final class AppModel {
    static let serverKey = "serverAddress"

    let store: Store

    init() {
        let saved = UserDefaults.standard.string(forKey: Self.serverKey).flatMap(ServerAddress.init)
        store = Store(server: saved ?? .standard)
    }

    var server: ServerAddress { store.server }
    var snapshot: Snapshot { store.snapshot }
    var refreshing: Bool { store.refreshing }
    var syncing: Set<Source> { store.syncing }
    var syncNotes: [Source: SyncNote] { store.syncNotes }

    /// Reloads everything; a call made while a reload runs queues one more pass.
    func refresh() async { await store.refresh() }

    /// Starts a manual pull; data reloads after the server confirms the run finished.
    func sync(_ source: Source) { store.sync(source) }

    /// Returns false when the text is not a loopback HTTP address.
    func setServer(_ text: String) -> Bool {
        guard let address = ServerAddress(text) else { return false }
        if store.setServer(address) {
            UserDefaults.standard.set(address.description, forKey: Self.serverKey)
            Task { await store.refresh() }
        }
        return true
    }

    func avatar(_ id: Int) async -> NSImage? {
        await store.avatar(id).flatMap(NSImage.init(data:))
    }
}
