import Charts
import StatquestKit
import SwiftUI

struct Heading: View {
    let title: String
    let subtitle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.system(size: 32, weight: .semibold)).accessibilityAddTraits(.isHeader)
            Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
        }
    }
}

struct Panel<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) { content }
            .padding(17)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(nsColor: .controlBackgroundColor), in: .rect(cornerRadius: 13))
            .overlay {
                RoundedRectangle(cornerRadius: 13)
                    .strokeBorder(Color(nsColor: .separatorColor).opacity(0.65))
                    .allowsHitTesting(false)
            }
    }
}

struct MessageCard: View {
    let title: String
    let text: String
    let symbol: String

    var body: some View {
        Panel {
            Label(title, systemImage: symbol).font(.headline)
            Text(text).font(.subheadline).foregroundStyle(.secondary).textSelection(.enabled)
        }
    }
}

struct MetricChart: View {
    let kind: String
    let rows: [Metric]

    var body: some View {
        let points = rows.compactMap { metric in
            calendarDate(metric.day).map { ChartDay(date: $0, value: metric.sum) }
        }
        Panel {
            Text(metricTitle(kind)).font(.headline)
            Text("Ostatnie 30 dni · \(metricUnit(kind))").font(.caption).foregroundStyle(.secondary)
            Chart(points, id: \.date) { point in
                BarMark(x: .value("Dzień", point.date, unit: .day), y: .value(metricTitle(kind), point.value))
                    .foregroundStyle(metricColor(kind).gradient)
                    .clipShape(.rect(cornerRadius: 2))
            }
            .chartXAxis {
                AxisMarks(values: .stride(by: .day, count: 7)) { _ in
                    AxisGridLine()
                    AxisValueLabel(format: .dateTime.day().month(.abbreviated))
                }
            }
            .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) }
            .environment(\.timeZone, .gmt)
            .frame(height: 145)
        }
    }
}

private struct ChartDay {
    let date: Date
    let value: Double
}

struct ActivityCard: View {
    let source: Source
    let events: [Event]
    @Environment(\.timeZone) private var timeZone

    var body: some View {
        Panel {
            Label("Aktywność · \(Screen(source).name)", systemImage: Screen(source).icon)
                .font(.headline)
            ForEach(events) { event in
                if event.id != events.first?.id { Divider() }
                HStack(spacing: 12) {
                    Image(systemName: eventIcon(event.kind))
                        .font(.subheadline)
                        .foregroundStyle(metricColor(event.kind))
                        .frame(width: 24)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(title(event)).fontWeight(.medium)
                        Text(detail(event)).foregroundStyle(.secondary).font(.caption)
                    }
                    Spacer()
                    Text(displayTime(event.endTs ?? event.ts, in: timeZone))
                        .foregroundStyle(.secondary)
                        .font(.caption)
                }
                .padding(.vertical, 2)
            }
        }
    }

    private func title(_ event: Event) -> String {
        switch source {
        case .github: event.attributes["repo"]?.text ?? metricTitle(event.kind)
        case .spotify: event.attributes["track"]?.text ?? "Odsłuch"
        case .appleHealth: metricTitle(event.kind)
        }
    }

    private func detail(_ event: Event) -> String {
        switch source {
        case .github:
            switch event.attributes["action"]?.text {
            case "opened": "Otwarcie pull requesta"
            case "merged": "Scalenie pull requesta"
            case "reviewed": "Recenzja pull requesta"
            default: metricTitle(event.kind)
            }
        case .spotify:
            event.attributes["artist"]?.text ?? render(event.value, kind: event.kind)
        case .appleHealth:
            render(event.value, kind: event.kind)
        }
    }
}

struct GitHubCard: View {
    let profile: Profile
    let client: Client

    var body: some View {
        Panel {
            HStack(spacing: 14) {
                if let id = profile.avatarId, id > 0 {
                    AsyncImage(url: client.url("connectors/github/avatar/\(id)")) { image in
                        image.resizable().scaledToFit()
                    } placeholder: { avatarPlaceholder }
                    .frame(width: 48, height: 48).clipShape(.circle)
                } else {
                    avatarPlaceholder.frame(width: 48, height: 48)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(profile.name ?? profile.login).font(.title2.weight(.semibold))
                    Text("@\(profile.login)").font(.subheadline).foregroundStyle(.secondary)
                }
            }
            if let total = profile.totalContributions {
                Divider()
                Text("\(total.formatted()) contributions · ostatni rok").font(.subheadline.weight(.medium))
                if !profile.days.isEmpty { ContributionGrid(days: profile.days) }
            } else {
                Text("Kalendarz aktywności jest niedostępny dla tego konta lub tokenu.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !profile.repositories.isEmpty {
                Divider()
                Text("Repozytoria").font(.headline)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 205), spacing: 14)], spacing: 10) {
                    ForEach(profile.repositories) { repo in
                        Label(repo.name, systemImage: repo.private ? "lock" : "book.closed")
                            .font(.subheadline)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .textSelection(.enabled)
                    }
                }
            }
        }
    }

    private var avatarPlaceholder: some View {
        Image(systemName: "person.crop.circle.fill")
            .resizable().scaledToFit().foregroundStyle(.secondary)
            .accessibilityHidden(true)
    }
}

struct ContributionGrid: View {
    let days: [Profile.Day]

    var body: some View {
        let sorted = days.sorted { $0.day < $1.day }
        let byDay = Dictionary(sorted.map { ($0.day, $0.count) }, uniquingKeysWith: { first, _ in first })
        if let first = sorted.first.flatMap({ calendarDate($0.day) }),
           let last = sorted.last.flatMap({ calendarDate($0.day) }) {
            let calendar = chartCalendar
            let start = calendar.dateInterval(of: .weekOfYear, for: first)?.start ?? first
            let columns = min(54, max(1, (calendar.dateComponents([.day], from: start, to: last).day ?? 0) / 7 + 1))
            ScrollView(.horizontal) {
                HStack(spacing: 3) {
                    ForEach(0..<columns, id: \.self) { week in
                        VStack(spacing: 3) {
                            ForEach(0..<7, id: \.self) { weekday in
                                let date = calendar.date(byAdding: .day, value: week * 7 + weekday, to: start)
                                let key = date.map { $0.formatted(.iso8601.year().month().day().dateSeparator(.dash)) }
                                let count = key.flatMap { byDay[$0] }
                                RoundedRectangle(cornerRadius: 2)
                                    .fill(color(count))
                                    .frame(width: 9, height: 9)
                                    .help(key.map { "\($0) · \(count ?? 0)" } ?? "")
                            }
                        }
                    }
                }
            }
            .accessibilityLabel("Kalendarz codziennej aktywności")
        }
    }

    private func color(_ count: Int?) -> Color {
        guard let count else { return .clear }
        if count == 0 { return Color(nsColor: .separatorColor).opacity(0.6) }
        return Color.indigo.opacity(min(1, 0.26 + Double(count) * 0.14))
    }
}

private var chartCalendar: Calendar {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = .gmt
    calendar.firstWeekday = 2
    return calendar
}

private func calendarDate(_ day: String) -> Date? {
    try? Date.ISO8601FormatStyle().year().month().day().dateSeparator(.dash).parse(day)
}

func displayDay(_ day: String) -> String {
    calendarDate(day).map { formatDate($0, as: .dateTime.day().month(.abbreviated), in: .gmt) } ?? day
}

func displayTime(_ date: Date, in zone: TimeZone) -> String {
    formatDate(date, as: .dateTime.day().month(.abbreviated).hour().minute(), in: zone)
}

func metricTitle(_ kind: String) -> String {
    switch kind {
    case "commit": "Commity"
    case "pull_request": "Pull requesty"
    case "music_listen": "Czas słuchania"
    case "steps": "Kroki"
    case "sleep": "Sen"
    case "workout": "Trening"
    default: kind
    }
}

func metricUnit(_ kind: String) -> String {
    ["sleep", "workout", "music_listen"].contains(kind) ? "minuty" : "liczba"
}

func render(_ amount: Double, kind: String) -> String {
    guard metricUnit(kind) == "minuty" else {
        return amount.formatted(.number.precision(.fractionLength(0)))
    }
    let hours = (amount / 60).rounded(.down)
    let minutes = (amount.truncatingRemainder(dividingBy: 60)).rounded(.down)
    let formatted = minutes.formatted(.number.precision(.fractionLength(0)))
    if hours < 1 { return "\(formatted) min" }
    return "\(hours.formatted(.number.precision(.fractionLength(0)))) godz. \(formatted) min"
}

private func eventIcon(_ kind: String) -> String {
    switch kind {
    case "steps": "figure.walk"
    case "sleep": "moon.zzz"
    case "workout": "figure.run"
    case "music_listen": "music.note"
    default: "chevron.left.forwardslash.chevron.right"
    }
}

private func metricColor(_ kind: String) -> Color {
    switch kind {
    case "sleep": .indigo
    case "steps", "workout": .teal
    case "music_listen": .green
    default: .blue
    }
}

func formatDate(_ date: Date, as style: Date.FormatStyle, in zone: TimeZone) -> String {
    var format = style.locale(Locale(identifier: "pl_PL"))
    format.timeZone = zone
    return date.formatted(format)
}
