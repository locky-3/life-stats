import StatquestKit
import SwiftUI

struct OverviewView: View {
    let model: AppModel
    let open: (Screen) -> Void

    var body: some View {
        let snapshot = model.snapshot
        VStack(alignment: .leading, spacing: 22) {
            PageHeader(title: "Overview", subtitle: todayLabel(snapshot))
            ForEach(Source.allCases) { source in
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .firstTextBaseline) {
                        Label(source.title, systemImage: source.symbol).font(.title3.weight(.semibold))
                        if snapshot.state(source).isDemo { DemoBadge() }
                        Spacer()
                        SourceStatusLine(model: model, source: source)
                        Button("Details") { open(Screen(source)) }
                            .buttonStyle(.link)
                            .accessibilityHint("Opens the \(source.title) page")
                    }
                    SourceSection(source: source, state: snapshot.state(source)) { data in
                        VStack(alignment: .leading, spacing: 12) {
                            HeadlineTiles(source: source, data: data)
                            // Hourly step buckets are not meaningful activity; show the rest.
                            let recent = Array(data.events.filter { $0.kind != "steps" }.prefix(3))
                            if !recent.isEmpty {
                                Panel(title: "Latest activity") {
                                    EventList(source: source, events: recent, zone: snapshot.timeZone)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func todayLabel(_ snapshot: Snapshot) -> String? {
        guard let health = snapshot.health else { return nil }
        var style = Date.FormatStyle.dateTime.weekday(.wide).day().month(.wide)
        style.timeZone = health.timeZone
        return "\(Date.now.formatted(style)) · \(health.timezone)"
    }
}

/// Numbers first: a tile per metric kind with its week-over-week trend.
struct HeadlineTiles: View {
    let source: Source
    let data: SourceData

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 200), spacing: 12)], spacing: 12) {
            ForEach(source.kinds, id: \.self) { kind in
                let headline = Headline(kind: kind, data: data)
                StatTile(
                    title: headline.title, value: headline.value, trend: headline.trend,
                    footnote: headline.footnote, symbol: KindFormat.symbol(kind)
                )
            }
        }
    }
}

/// The headline number for a kind: point-in-time kinds show their latest day, cumulative
/// kinds the last 7 days.
struct Headline {
    let title: String
    let value: String
    let footnote: String
    let trend: Trend

    init(kind: String, data: SourceData) {
        let trend = data.metrics.trend(kind, over: data.range)
        self.trend = trend
        switch kind {
        case "steps", "sleep":
            let latest = data.metrics.latest(kind)
            title = kind == "sleep" ? "Sleep, last night" : "Steps, latest day"
            value = latest.map { KindFormat.value($0.sum, kind: kind) } ?? "–"
            footnote = latest.map { dayLabel($0.day) } ?? "No data in the last 30 days"
        default:
            let week = data.metrics.series(kind, over: data.range).suffix(7).reduce(0) { $0 + $1.value }
            title = KindFormat.title(kind)
            value = KindFormat.value(week, kind: kind)
            footnote = "Last 7 days"
        }
    }
}

/// "Last sync" for pulled sources, "Latest measurement" for Apple Health.
struct SourceStatusLine: View {
    let model: AppModel
    let source: Source

    var body: some View {
        let snapshot = model.snapshot
        let zone = snapshot.timeZone
        Group {
            if model.syncing.contains(source) {
                Label("Syncing…", systemImage: "arrow.triangle.2.circlepath")
            } else if source == .appleHealth, let data = snapshot.state(source).value {
                if let latest = data.latestMeasurement() {
                    Text("\(snapshot.modes[source] == .demo ? "Demo · latest" : "Latest") measurement \(latest.shortStamp(in: zone))")
                } else {
                    Text("No recent measurements")
                }
            } else if let connector = statusConnector(snapshot) {
                if connector.lastStatus == "error" {
                    Label("Last sync failed", systemImage: "exclamationmark.triangle")
                        .help(connector.lastError ?? "")
                } else if let date = connector.lastSyncAt {
                    Text("Synced \(date.shortStamp(in: zone))")
                } else if connector.lastStatus == "running" {
                    Text("First sync running…")
                }
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
    }

    /// In demo mode the data comes from the `mock` connector, so its sync time is shown.
    private func statusConnector(_ snapshot: Snapshot) -> Connector? {
        switch snapshot.modes[source] {
        case .live: snapshot.connectors[source.rawValue]
        case .demo: snapshot.connectors["mock"]
        default: nil
        }
    }
}

struct EventList: View {
    let source: Source
    let events: [Event]
    let zone: TimeZone

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(events.enumerated()), id: \.element.id) { index, event in
                if index > 0 { Divider().padding(.leading, 34) }
                EventRow(source: source, event: event, zone: zone)
            }
        }
    }
}

struct EventRow: View {
    let source: Source
    let event: Event
    let zone: TimeZone

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: KindFormat.symbol(event.kind))
                .foregroundStyle(KindFormat.color(event.kind))
                .frame(width: 24)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).fontWeight(.medium).lineLimit(1)
                Text(detail).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 12)
            Text(event.measuredAt.shortStamp(in: zone))
                .font(.caption)
                .foregroundStyle(.secondary)
                .monospacedDigit()
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .combine)
    }

    private var title: String {
        switch event.kind {
        case "commit", "pull_request": event.attributes["repo"]?.text ?? KindFormat.title(event.kind)
        case "music_listen": event.attributes["track"]?.text ?? "Unknown track"
        case "workout": event.attributes["sport"]?.text.map(sportName) ?? "Workout"
        default: KindFormat.title(event.kind)
        }
    }

    private var detail: String {
        switch event.kind {
        case "commit": "Commit"
        case "pull_request":
            switch event.attributes["action"]?.text {
            case "opened": "Pull request opened"
            case "merged": "Pull request merged"
            case "reviewed": "Pull request reviewed"
            case let other?: "Pull request \(other)"
            case nil: "Pull request"
            }
        case "music_listen":
            [event.attributes["artist"]?.text, KindFormat.minutes(event.value)].compactMap { $0 }.joined(separator: " · ")
        default:
            KindFormat.value(event.value, kind: event.kind)
        }
    }

    private func sportName(_ raw: String) -> String {
        // Apple Health exports use names like "Running"; Shortcuts and demo data use "run".
        raw.prefix(1).uppercased() + raw.dropFirst()
    }
}
