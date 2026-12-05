import StatquestKit
import SwiftUI

struct SpotifyView: View {
    let model: AppModel

    var body: some View {
        let snapshot = model.snapshot
        VStack(alignment: .leading, spacing: 18) {
            SourcePageHeader(model: model, source: .spotify)
            SourceSection(source: .spotify, state: snapshot.state(.spotify)) { data in
                VStack(alignment: .leading, spacing: 14) {
                    tiles(data)
                    Panel(title: "Listening trend",
                          caption: "Estimated from imported plays · last 30 days. History starts at the first sync.") {
                        DailyChart(kind: "music_listen", points: data.metrics.series("music_listen", over: data.range))
                    }
                    HStack(alignment: .top, spacing: 14) {
                        Panel(title: "Recently played") {
                            let tracks = data.events("music_listen")
                            if tracks.isEmpty {
                                Text("No plays imported yet.").font(.callout).foregroundStyle(.secondary)
                            } else {
                                EventList(source: .spotify, events: tracks, zone: snapshot.timeZone)
                            }
                        }
                        .frame(minWidth: 380)
                        Panel(title: "Artists", caption: "Among recently played tracks") {
                            artists(data)
                        }
                        .frame(maxWidth: 300)
                    }
                }
            }
        }
    }

    private func tiles(_ data: SourceData) -> some View {
        let week = data.metrics.series("music_listen", over: data.range).suffix(7)
        let minutes = week.reduce(0) { $0 + $1.value }
        let plays = data.metrics.filter { $0.kind == "music_listen" && week.map(\.day).contains($0.day) }
            .reduce(0) { $0 + $1.count }
        return LazyVGrid(columns: [GridItem(.adaptive(minimum: 200), spacing: 12)], spacing: 12) {
            StatTile(title: "Listening time", value: KindFormat.minutes(minutes),
                     trend: data.metrics.trend("music_listen", over: data.range),
                     footnote: "Last 7 days", symbol: "headphones")
            StatTile(title: "Daily average", value: KindFormat.minutes(minutes / 7), trend: nil,
                     footnote: "Last 7 days", symbol: "calendar")
            StatTile(title: "Plays", value: plays.formatted(), trend: nil,
                     footnote: "Last 7 days", symbol: "play.circle")
        }
    }

    @ViewBuilder private func artists(_ data: SourceData) -> some View {
        let counts = Dictionary(grouping: data.events("music_listen").compactMap { $0.attributes["artist"]?.text },
                                by: { $0 }).mapValues(\.count)
        let top = counts.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }.prefix(8)
        if top.isEmpty {
            Text("No artists yet.").font(.callout).foregroundStyle(.secondary)
        } else {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(top), id: \.key) { artist, plays in
                    HStack {
                        Text(artist).lineLimit(1)
                        Spacer()
                        Text("\(plays)").monospacedDigit().foregroundStyle(.secondary)
                    }
                    .font(.callout)
                }
            }
        }
    }
}
