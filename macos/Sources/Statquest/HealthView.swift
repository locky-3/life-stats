import StatquestKit
import SwiftUI

struct HealthView: View {
    let model: AppModel

    var body: some View {
        let snapshot = model.snapshot
        VStack(alignment: .leading, spacing: 18) {
            SourcePageHeader(model: model, source: .appleHealth)
            SourceSection(source: .appleHealth, state: snapshot.state(.appleHealth)) { data in
                VStack(alignment: .leading, spacing: 14) {
                    LatestMeasurements(data: data, zone: snapshot.timeZone)
                    HeadlineTiles(source: .appleHealth, data: data)
                    Panel(title: "Steps", caption: "Per day · last 30 days") {
                        DailyChart(kind: "steps", points: data.metrics.series("steps", over: data.range))
                    }
                    Panel(title: "Sleep", caption: "Counted on the day you woke up · last 30 days") {
                        DailyChart(kind: "sleep", points: data.metrics.series("sleep", over: data.range))
                    }
                    Panel(title: "Workouts", caption: "Minutes per day · last 30 days") {
                        DailyChart(kind: "workout", points: data.metrics.series("workout", over: data.range), height: 120)
                        let workouts = data.events("workout")
                        if !workouts.isEmpty {
                            Divider()
                            EventList(source: .appleHealth, events: Array(workouts.prefix(6)), zone: snapshot.timeZone)
                        }
                    }
                }
            }
            Panel(title: "Sending data from iPhone") {
                Text("Statquest receives Apple Health data from Shortcuts automations on your iPhone. The guide covers steps, sleep and workouts, and how to combine them with a one-off export without counting days twice.")
                    .font(.callout).foregroundStyle(.secondary)
                Link(destination: Guides.appleHealth) {
                    Label("Open the Shortcuts guide", systemImage: "arrow.up.right.square")
                }
            }
        }
    }
}

/// When each kind was last measured, so a stalled iPhone automation is easy to spot.
struct LatestMeasurements: View {
    let data: SourceData
    let zone: TimeZone

    var body: some View {
        Panel(title: "Latest measurements") {
            Grid(alignment: .leading, horizontalSpacing: 24, verticalSpacing: 8) {
                ForEach(Source.appleHealth.kinds, id: \.self) { kind in
                    GridRow {
                        Label(KindFormat.title(kind), systemImage: KindFormat.symbol(kind))
                        if let date = data.latestMeasurement(kind) {
                            Text(date.shortStamp(in: zone)).monospacedDigit()
                            Text(date.relative()).foregroundStyle(stale(date) ? .orange : .secondary)
                        } else {
                            Text("None received").foregroundStyle(.secondary)
                            Text("")
                        }
                    }
                    .font(.callout)
                }
            }
        }
    }

    /// Daily automations should deliver at least once a day; flag anything older than two days.
    private func stale(_ date: Date) -> Bool { Date.now.timeIntervalSince(date) > 2 * 86_400 }
}

enum Guides {
    static let base = "https://github.com/locky-3/life-stats/blob/main/docs/"
    static let appleHealth = URL(string: base + "macos/apple-health-shortcuts.md")!
    static let install = URL(string: base + "macos/install.md")!

    static func connector(_ source: Source) -> URL {
        URL(string: base + "connectors/\(source.rawValue).md")!
    }
}
