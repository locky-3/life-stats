import Charts
import StatquestKit
import SwiftUI

enum Screen: String, CaseIterable, Identifiable {
    case overview, github, spotify, health, settings

    var id: String { rawValue }
    var name: String {
        switch self {
        case .overview: "Przegląd"
        case .github: "GitHub"
        case .spotify: "Spotify"
        case .health: "Zdrowie"
        case .settings: "Ustawienia"
        }
    }

    var icon: String {
        switch self {
        case .overview: "square.grid.2x2"
        case .github: "chevron.left.forwardslash.chevron.right"
        case .spotify: "waveform"
        case .health: "heart"
        case .settings: "gearshape"
        }
    }

    var source: Source? {
        switch self {
        case .github: .github
        case .spotify: .spotify
        case .health: .appleHealth
        case .overview, .settings: nil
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

struct DashboardView: View {
    let model: Dashboard
    private var selection = State<Screen?>(wrappedValue: .overview)

    private var screen: Screen { selection.wrappedValue ?? .overview }

    var body: some View {
        NavigationSplitView {
            List(selection: selection.projectedValue) {
                Label(Screen.overview.name, systemImage: Screen.overview.icon).tag(Screen.overview)
                Section("Źródła") {
                    ForEach([Screen.github, .spotify, .health]) { item in
                        Label(item.name, systemImage: item.icon).tag(item)
                    }
                }
                Label(Screen.settings.name, systemImage: Screen.settings.icon).tag(Screen.settings)
            }
            .listStyle(.sidebar)
            .navigationTitle("Statquest")
            .navigationSplitViewColumnWidth(min: 170, ideal: 190)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                Label(connectionLabel, systemImage: model.connectionError == nil && model.health != nil
                    ? "checkmark.circle.fill" : "circle")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
        } detail: {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    if model.connectionError != nil {
                        MessageCard(
                            title: "Serwer lokalny jest niedostępny",
                            text: "Uruchom Docker i wykonaj docker compose up --build -d w katalogu Statquesta, a potem odśwież widok.",
                            symbol: "wifi.slash"
                        )
                    } else if model.health?.demoMode == true {
                        Label("Tryb demonstracyjny", systemImage: "info.circle")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }

                    switch screen {
                    case .overview: overview
                    case .github: sourcePage(.github)
                    case .spotify: sourcePage(.spotify)
                    case .health: sourcePage(.appleHealth)
                    case .settings: settings
                    }
                }
                .frame(maxWidth: 1100, alignment: .leading)
                .padding(28)
                .frame(maxWidth: .infinity, alignment: .center)
            }
            .background(Color(nsColor: .windowBackgroundColor))
            .navigationTitle(screen.name)
            .toolbar {
                ToolbarItem {
                    if model.refreshing {
                        ProgressView().controlSize(.small)
                    } else {
                        Button { Task { await model.refresh() } } label: {
                            Label("Odśwież", systemImage: "arrow.clockwise")
                        }
                        .help("Odśwież dane z lokalnego serwera")
                    }
                }
            }
        }
        .task {
            await model.refresh()
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(300)) } catch { break }
                await model.refresh()
            }
        }
        .environment(\.timeZone, model.timeZone)
    }

    private var connectionLabel: String {
        if model.connectionError != nil { return "Brak połączenia" }
        return model.health == nil ? "Łączenie z serwerem…" : "Serwer lokalny"
    }

    private var overview: some View {
        VStack(alignment: .leading, spacing: 18) {
            Heading(
                title: "Twoja aktywność",
                subtitle: formatDate(.now, as: .dateTime.weekday(.wide).day().month(.wide), in: model.timeZone)
            )
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 205), spacing: 14)], spacing: 14) {
                ForEach(Source.allCases) { source in
                    Button { selection.wrappedValue = Screen(source) } label: {
                        summary(source)
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("Otwiera szczegóły źródła")
                }
            }
            ForEach(Source.allCases) { source in
                if let payload = model.data[source], !payload.events.isEmpty {
                    ActivityCard(source: source, events: Array(payload.events.prefix(3)))
                }
            }
        }
    }

    private func summary(_ source: Source) -> some View {
        let item = Screen(source)
        let metric = source.kinds.first!
        let latest = model.data[source]?.metrics.last(where: { $0.kind == metric })
        return Panel {
            HStack {
                Label(item.name, systemImage: item.icon)
                    .font(.headline)
                Spacer()
                Image(systemName: "chevron.right").foregroundStyle(.tertiary).font(.caption)
            }
            Text(latest.map { render($0.sum, kind: metric) } ?? "—")
                .font(.system(size: 30, weight: .semibold)).monospacedDigit()
                .accessibilityLabel(latest.map { render($0.sum, kind: metric) } ?? "Brak danych")
            Text(latest.map { "\(metricTitle(metric)) · \(displayDay($0.day))" } ?? sourceStatus(source))
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
    }

    @ViewBuilder private func sourcePage(_ source: Source) -> some View {
        let item = Screen(source)
        HStack(alignment: .top) {
            Heading(title: item.name, subtitle: sourceStatus(source))
            Spacer()
            if source != .appleHealth && model.connectors[source.rawValue]?.enabled == true {
                Button {
                    Task { await model.sync(source) }
                } label: {
                    Label(model.syncing.contains(source) ? "Synchronizuję…" : "Synchronizuj",
                          systemImage: "arrow.clockwise")
                }
                .disabled(model.syncing.contains(source) || model.connectionError != nil)
            }
        }
        if let message = model.syncErrors[source] ?? model.errors[source] {
            MessageCard(title: "Nie udało się odświeżyć danych", text: message, symbol: "exclamationmark.circle")
        }
        if source == .github {
            if let profile = model.profile { GitHubCard(profile: profile, client: model.client) }
            if let message = model.profileError {
                MessageCard(title: "Profil GitHuba jest niedostępny", text: message, symbol: "person.crop.circle.badge.exclamationmark")
            }
        }
        if let payload = model.data[source] {
            ForEach(source.kinds, id: \.self) { kind in
                let rows = payload.metrics.filter { $0.kind == kind }
                if !rows.isEmpty { MetricChart(kind: kind, rows: rows) }
            }
            if payload.events.isEmpty {
                MessageCard(title: "Brak zdarzeń", text: emptyMessage(source), symbol: item.icon)
            } else {
                ActivityCard(source: source, events: payload.events)
            }
        } else if !model.refreshing && model.connectionError == nil {
            MessageCard(title: "Brak danych", text: emptyMessage(source), symbol: item.icon)
        }
        if source == .appleHealth {
            Link("Instrukcja synchronizacji z iPhone’a", destination: IntegrationLinks.url(source))
                .font(.subheadline)
        }
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 18) {
            Heading(title: "Ustawienia", subtitle: "Połączenie i integracje")
            Panel {
                Text("Serwer Statquesta").font(.headline)
                LabeledContent("Adres", value: "http://127.0.0.1:8080")
                if let health = model.health { LabeledContent("Strefa czasowa", value: health.timezone) }
                if let date = model.refreshedAt {
                    LabeledContent("Ostatni odczyt", value: displayTime(date, in: model.timeZone))
                }
            }
            Panel {
                Text("Źródła danych").font(.headline)
                ForEach(Source.allCases) { source in
                    if source != .github { Divider() }
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Label(Screen(source).name, systemImage: Screen(source).icon)
                            Text(sourceStatus(source)).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Link("Konfiguracja", destination: IntegrationLinks.url(source))
                    }
                }
            }
        }
    }

    private func sourceStatus(_ source: Source) -> String {
        if model.data[source]?.isDemo == true { return "Dane demonstracyjne" }
        if source == .appleHealth, let event = model.data[source]?.events.first {
            return "Ostatni pomiar: \(displayTime(event.endTs ?? event.ts, in: model.timeZone))"
        }
        let connector = model.connectors[source.rawValue]
        if let date = connector?.lastSyncAt {
            return "Ostatnia synchronizacja: \(displayTime(date, in: model.timeZone))"
        }
        if source == .appleHealth { return "Oczekuje na dane z iPhone’a" }
        return connector?.enabled == true ? "Oczekuje na synchronizację" : "Brak konfiguracji"
    }

    private func emptyMessage(_ source: Source) -> String {
        if source == .appleHealth { return "Skonfiguruj automatyzację Skrótów na iPhonie, aby przesyłać kroki, sen i treningi." }
        if model.connectors[source.rawValue]?.enabled == true {
            return "Źródło jest włączone. Uruchom synchronizację lub poczekaj na następny odczyt."
        }
        return "Uzupełnij ustawienia tego źródła w pliku .env serwera i uruchom go ponownie."
    }
}

enum IntegrationLinks {
    static func url(_ source: Source) -> URL {
        URL(string: "https://github.com/locky-3/life-stats/blob/main/docs/connectors/\(source.rawValue).md")!
    }
}
