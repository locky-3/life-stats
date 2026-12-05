import Charts
import StatquestKit
import SwiftUI

// MARK: Layout

struct PageHeader: View {
    let title: String
    let subtitle: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.largeTitle.weight(.semibold)).accessibilityAddTraits(.isHeader)
            if let subtitle {
                Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
            }
        }
    }
}

struct Panel<Content: View>: View {
    var title: String?
    var caption: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if title != nil || caption != nil {
                VStack(alignment: .leading, spacing: 2) {
                    if let title { Text(title).font(.headline) }
                    if let caption { Text(caption).font(.caption).foregroundStyle(.secondary) }
                }
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.background.secondary, in: .rect(cornerRadius: 10))
        .overlay {
            RoundedRectangle(cornerRadius: 10)
                .strokeBorder(.separator.opacity(0.7))
                .allowsHitTesting(false)
        }
    }
}

/// Neutral pill used to mark demo data and connector status.
struct Badge: View {
    let text: String
    var symbol: String?
    var tint: Color = .secondary

    var body: some View {
        Label {
            Text(text)
        } icon: {
            if let symbol { Image(systemName: symbol) }
        }
        .labelStyle(.titleAndIcon)
        .font(.caption.weight(.medium))
        .foregroundStyle(tint)
        .padding(.horizontal, 8)
        .padding(.vertical, 3)
        .background(tint.opacity(0.12), in: .capsule)
    }
}

struct DemoBadge: View {
    var body: some View {
        Badge(text: "Demo data", symbol: "testtube.2", tint: .orange)
            .help("Synthetic numbers from the server's demo source. They never replace a configured account.")
            .accessibilityIdentifier("demo-badge")
    }
}

// MARK: Section states

/// Renders the non-ready states of a section with a consistent explanation of what to do.
struct StateMessage: View {
    let title: String
    let message: String
    let symbol: String
    var detail: String?

    var body: some View {
        Panel {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: symbol)
                    .font(.title2)
                    .foregroundStyle(.secondary)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.headline)
                    Text(message).font(.subheadline).foregroundStyle(.secondary)
                    if let detail {
                        Text(detail)
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .padding(.top, 2)
                    }
                }
            }
        }
    }
}

/// Shows the state of a source section, or `content` once data is ready.
struct SourceSection<Value: Sendable, Content: View>: View {
    let source: Source
    let state: SectionState<Value>
    /// What the section shows, used in messages ("the GitHub profile").
    var subject: String?
    var emptyMessage: String?
    @ViewBuilder var content: (Value) -> Content

    var body: some View {
        switch state {
        case .loading:
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Loading…").foregroundStyle(.secondary)
            }
            .padding(.vertical, 8)
        case .offline:
            // The page banner explains how to start the server; keep sections quiet.
            Label("Waiting for the local server", systemImage: "bolt.horizontal.circle")
                .font(.callout)
                .foregroundStyle(.secondary)
                .padding(.vertical, 6)
        case .unconfigured(let detail):
            StateMessage(
                title: "\(source.title) is not connected",
                message: source.setupHint,
                symbol: "link.badge.plus",
                detail: detail
            )
        case .empty:
            StateMessage(
                title: "No data yet",
                message: emptyMessage ?? source.emptyHint,
                symbol: "tray"
            )
        case .failed(let message):
            StateMessage(
                title: "Could not load \(subject ?? source.title)",
                message: message,
                symbol: "exclamationmark.triangle"
            )
        case .ready(let value, _):
            content(value)
        }
    }
}

extension Source {
    var title: String {
        switch self {
        case .github: "GitHub"
        case .spotify: "Spotify"
        case .appleHealth: "Apple Health"
        }
    }

    var symbol: String {
        switch self {
        case .github: "chevron.left.forwardslash.chevron.right"
        case .spotify: "music.note"
        case .appleHealth: "heart"
        }
    }

    var setupHint: String {
        switch self {
        case .github:
            "Set STATQUEST_GITHUB_USERNAME and STATQUEST_GITHUB_TOKEN in the server's .env and restart it. The token stays on the server."
        case .spotify:
            "Set STATQUEST_SPOTIFY_CLIENT_ID, _CLIENT_SECRET and _REFRESH_TOKEN in the server's .env and restart it. Credentials stay on the server."
        case .appleHealth:
            "Enable the apple_health connector on the server and send data from your iPhone with Shortcuts."
        }
    }

    var emptyHint: String {
        switch self {
        case .github: "GitHub is connected. Sync now or wait for the next scheduled import."
        case .spotify: "Spotify is connected. Sync now or wait for the next scheduled import. History starts with the tracks available at the first sync."
        case .appleHealth: "Nothing has arrived from your iPhone yet. Set up the Shortcuts automations to send steps, sleep and workouts."
        }
    }
}

// MARK: Charts

/// Daily bar chart over an explicit server-day range.
struct DailyChart: View {
    let kind: String
    let points: [SeriesPoint]
    var height: CGFloat = 160

    var body: some View {
        Chart(points) { point in
            BarMark(
                x: .value("Day", point.date, unit: .day),
                y: .value(KindFormat.title(kind), point.value)
            )
            .foregroundStyle(KindFormat.color(kind).gradient)
            .clipShape(.rect(cornerRadius: 2))
        }
        .chartXAxis {
            AxisMarks(values: .stride(by: .day, count: 7)) { _ in
                AxisGridLine()
                AxisValueLabel(format: .dateTime.day().month(.abbreviated))
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading, values: ticks) { value in
                AxisGridLine()
                AxisValueLabel {
                    if let amount = value.as(Double.self) { Text(KindFormat.axis(amount, kind: kind)) }
                }
            }
        }
        // Server days are dates without a zone; plot them as UTC midnights.
        .environment(\.timeZone, .gmt)
        .frame(height: height)
        .accessibilityLabel("\(KindFormat.title(kind)) per day")
    }

    /// Durations get whole-hour (or half-hour) ticks; counts use automatic ticks.
    private var ticks: AxisMarkValues {
        guard KindFormat.isDuration(kind) else { return .automatic(desiredCount: 4) }
        let peak = max(points.map(\.value).max() ?? 0, 1)
        let step = [15.0, 30, 60, 120, 180, 240, 360, 480].first { peak / $0 <= 4 } ?? 720
        return .stride(by: step)
    }
}

/// One headline number with a week-over-week change.
struct StatTile: View {
    let title: String
    let value: String
    let trend: Trend?
    var footnote: String?
    var symbol: String?

    var body: some View {
        Panel {
            if let symbol {
                Label(title, systemImage: symbol).font(.subheadline.weight(.medium)).foregroundStyle(.secondary)
            } else {
                Text(title).font(.subheadline.weight(.medium)).foregroundStyle(.secondary)
            }
            Text(value)
                .font(.system(size: 28, weight: .semibold, design: .rounded))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.6)
            HStack(spacing: 6) {
                if let change = trend?.change {
                    Label(change.formatted(.percent.precision(.fractionLength(0))),
                          systemImage: change >= 0 ? "arrow.up.right" : "arrow.down.right")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                        .help("Daily average of the last 7 days vs. the 7 days before")
                }
                if let footnote {
                    Text(footnote).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
            }
        }
    }
}

// MARK: Formatting

enum KindFormat {
    static func title(_ kind: String) -> String {
        switch kind {
        case "commit": "Commits"
        case "pull_request": "Pull requests"
        case "music_listen": "Listening time"
        case "steps": "Steps"
        case "sleep": "Sleep"
        case "workout": "Workouts"
        default: kind
        }
    }

    static func isDuration(_ kind: String) -> Bool { ["sleep", "workout", "music_listen"].contains(kind) }

    static func value(_ amount: Double, kind: String) -> String {
        guard isDuration(kind) else { return amount.formatted(.number.precision(.fractionLength(0))) }
        return minutes(amount)
    }

    static func minutes(_ amount: Double) -> String {
        let total = Int(amount.rounded())
        let hours = total / 60, minutes = total % 60
        if hours == 0 { return "\(minutes) min" }
        return minutes == 0 ? "\(hours) h" : "\(hours) h \(minutes) min"
    }

    static func axis(_ amount: Double, kind: String) -> String {
        if isDuration(kind) {
            if amount == 0 { return "0" }
            return amount >= 60
                ? "\((amount / 60).formatted(.number.precision(.fractionLength(0...1)))) h" : "\(Int(amount)) min"
        }
        return amount.formatted(.number.notation(.compactName))
    }

    static func color(_ kind: String) -> Color {
        switch kind {
        case "sleep": .indigo
        case "steps": .teal
        case "workout": .orange
        case "music_listen": .green
        case "pull_request": .purple
        default: .blue
        }
    }

    static func symbol(_ kind: String) -> String {
        switch kind {
        case "steps": "figure.walk"
        case "sleep": "bed.double"
        case "workout": "figure.run"
        case "music_listen": "music.note"
        case "pull_request": "arrow.triangle.pull"
        default: "point.3.connected.trianglepath.dotted"
        }
    }
}

extension Date {
    /// Absolute date and time in the server's zone, e.g. "5 Dec, 23:14".
    func shortStamp(in zone: TimeZone) -> String {
        var style = Date.FormatStyle.dateTime.day().month(.abbreviated).hour().minute()
        style.timeZone = zone
        return formatted(style)
    }

    func relative() -> String {
        formatted(.relative(presentation: .named, unitsStyle: .abbreviated))
    }
}

func dayLabel(_ day: String) -> String {
    guard let date = ISODay.date(day) else { return day }
    var style = Date.FormatStyle.dateTime.weekday(.abbreviated).day().month(.abbreviated)
    style.timeZone = .gmt
    return date.formatted(style)
}
