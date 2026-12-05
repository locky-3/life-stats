import StatquestKit
import SwiftUI

enum Screen: String, CaseIterable, Identifiable, Hashable {
    case overview, github, spotify, health, settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .overview: "Overview"
        case .github: "GitHub"
        case .spotify: "Spotify"
        case .health: "Health"
        case .settings: "Settings"
        }
    }

    var symbol: String {
        switch self {
        case .overview: "square.grid.2x2"
        case .github: Source.github.symbol
        case .spotify: Source.spotify.symbol
        case .health: Source.appleHealth.symbol
        case .settings: "gearshape"
        }
    }

    init(_ source: Source) {
        switch source {
        case .github: self = .github
        case .spotify: self = .spotify
        case .appleHealth: self = .health
        }
    }
}

struct RootView: View {
    let model: AppModel
    // `@State` is a macro in the macOS 27 SDK and its plugin ships only with Xcode, so state is
    // declared as a plain `State` value to keep the app buildable with the Command Line Tools.
    private var selectionState = State<Screen?>(wrappedValue: .overview)
    @SceneStorage("screen") private var storedScreen = Screen.overview.rawValue

    private var selection: Screen? {
        get { selectionState.wrappedValue }
        nonmutating set { selectionState.wrappedValue = newValue }
    }
    private var screen: Screen { selection ?? .overview }

    var body: some View {
        NavigationSplitView {
            List(selection: selectionState.projectedValue) {
                row(.overview)
                Section("Sources") {
                    row(.github)
                    row(.spotify)
                    row(.health)
                }
                row(.settings)
            }
            .listStyle(.sidebar)
            .navigationSplitViewColumnWidth(min: 180, ideal: 200)
            .safeAreaInset(edge: .bottom, spacing: 0) { ConnectionFooter(model: model) }
        } detail: {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    ConnectionBanner(model: model)
                    switch screen {
                    case .overview: OverviewView(model: model, open: { selection = $0 })
                    case .github: GitHubView(model: model)
                    case .spotify: SpotifyView(model: model)
                    case .health: HealthView(model: model)
                    case .settings: SettingsView(model: model)
                    }
                }
                .frame(maxWidth: 1100, alignment: .leading)
                .padding(28)
                .frame(maxWidth: .infinity)
            }
            .navigationTitle(screen.title)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        Task { await model.refresh() }
                    } label: {
                        Label("Reload", systemImage: "arrow.clockwise")
                    }
                    .help("Reload data from the local Statquest server (⌘R)")
                    .disabled(model.refreshing)
                }
            }
        }
        .onAppear { selection = Screen(rawValue: storedScreen) ?? .overview }
        .onChange(of: selection) { _, value in storedScreen = (value ?? .overview).rawValue }
        .task {
            // Reload on launch and every five minutes while the window is open.
            while !Task.isCancelled {
                await model.refresh()
                try? await Task.sleep(for: .seconds(300))
            }
        }
    }

    private func row(_ item: Screen) -> some View {
        Label(item.title, systemImage: item.symbol)
            .badge(badge(item))
            .tag(item)
    }

    private func badge(_ item: Screen) -> Text? {
        let source: Source? = switch item {
        case .github: .github
        case .spotify: .spotify
        case .health: .appleHealth
        default: nil
        }
        guard let source, case .failed = model.snapshot.state(source) else { return nil }
        return Text(Image(systemName: "exclamationmark.triangle"))
    }
}

/// Shown above every page when the server is unreachable or in demo mode.
struct ConnectionBanner: View {
    let model: AppModel

    var body: some View {
        switch model.snapshot.connection {
        case .offline:
            StateMessage(
                title: "Statquest server is not running",
                message: "The app reads data from the local server at \(model.server). Start Docker (or Colima), run the command below in the Statquest folder, then reload.",
                symbol: "bolt.horizontal.circle",
                detail: "docker compose up -d"
            )
        case .failed(let message):
            StateMessage(
                title: "The server returned an error",
                message: message,
                symbol: "exclamationmark.triangle"
            )
        case .online(let health) where health.demoMode:
            HStack(spacing: 10) {
                DemoBadge()
                Text("The server runs in demo mode. Sections marked as demo show synthetic data until a source is configured.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
        case .online, .connecting:
            EmptyView()
        }
    }
}

struct ConnectionFooter: View {
    let model: AppModel

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: symbol).foregroundStyle(tint).imageScale(.small)
            VStack(alignment: .leading, spacing: 1) {
                Text(label).font(.caption)
                if let loaded = model.snapshot.loadedAt {
                    Text("Updated \(loaded.formatted(date: .omitted, time: .shortened))")
                        .font(.caption2).foregroundStyle(.secondary)
                }
            }
            Spacer()
            if model.refreshing { ProgressView().controlSize(.mini) }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .accessibilityElement(children: .combine)
    }

    private var label: String {
        switch model.snapshot.connection {
        case .connecting: "Connecting…"
        case .online(let health): health.demoMode ? "Local server · demo" : "Local server"
        case .offline: "Offline"
        case .failed: "Server error"
        }
    }

    private var symbol: String {
        switch model.snapshot.connection {
        case .online: "circle.fill"
        case .connecting: "circle.dotted"
        case .offline, .failed: "circle"
        }
    }

    private var tint: Color {
        switch model.snapshot.connection {
        case .online: .green
        case .connecting: .secondary
        case .offline, .failed: .red
        }
    }
}
