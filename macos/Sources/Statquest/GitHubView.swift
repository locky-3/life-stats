import StatquestKit
import SwiftUI

struct GitHubView: View {
    let model: AppModel

    var body: some View {
        let snapshot = model.snapshot
        VStack(alignment: .leading, spacing: 18) {
            SourcePageHeader(model: model, source: .github)
            SourceSection(source: .github, state: snapshot.profile, subject: "the GitHub profile") { profile in
                ProfileCard(model: model, profile: profile, demo: snapshot.profile.isDemo)
            }
            SourceSection(source: .github, state: snapshot.state(.github), subject: "GitHub activity") { data in
                VStack(alignment: .leading, spacing: 14) {
                    HeadlineTiles(source: .github, data: data)
                    Panel(title: "Commits per day", caption: "Imported commits · last 30 days") {
                        DailyChart(kind: "commit", points: data.metrics.series("commit", over: data.range))
                    }
                    HStack(alignment: .top, spacing: 14) {
                        Panel(title: "Recent commits") {
                            listOrNote(data.events("commit"), note: "No commits imported yet.")
                        }
                        Panel(title: "Recent pull requests") {
                            listOrNote(data.events("pull_request"), note: "No pull requests imported yet.")
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder private func listOrNote(_ events: [Event], note: String) -> some View {
        if events.isEmpty {
            Text(note).font(.callout).foregroundStyle(.secondary)
        } else {
            EventList(source: .github, events: Array(events.prefix(10)), zone: model.snapshot.timeZone)
        }
    }
}

struct ProfileCard: View {
    let model: AppModel
    let profile: Profile
    let demo: Bool
    // `@State` is a macro in the macOS 27 SDK and its plugin ships only with Xcode, so state is
    // declared as a plain `State` value to keep the app buildable with the Command Line Tools.
    private var avatarState = State<NSImage?>(wrappedValue: nil)
    private var avatar: NSImage? {
        get { avatarState.wrappedValue }
        nonmutating set { avatarState.wrappedValue = newValue }
    }

    var body: some View {
        Panel {
            if let notice = profile.incompleteNotice {
                Label(notice, systemImage: "exclamationmark.triangle")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .accessibilityIdentifier("profile-partial")
            }
            HStack(spacing: 14) {
                Group {
                    if let avatar {
                        Image(nsImage: avatar).resizable().scaledToFill()
                    } else {
                        Image(systemName: "person.crop.circle.fill")
                            .resizable().scaledToFit().foregroundStyle(.tertiary)
                    }
                }
                .frame(width: 52, height: 52)
                .clipShape(.circle)
                .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 8) {
                        Text(profile.name ?? profile.login).font(.title2.weight(.semibold))
                        if demo { DemoBadge() }
                    }
                    Text("@\(profile.login)").font(.subheadline).foregroundStyle(.secondary).textSelection(.enabled)
                }
                Spacer()
                if let total = profile.totalContributions {
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(total.formatted()).font(.title2.weight(.semibold)).monospacedDigit()
                        Text("contributions in the last year").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Divider()
            if let note = profile.calendarNote {
                Text(note).font(.callout).foregroundStyle(.secondary)
            } else {
                ContributionCalendar(days: profile.days)
            }
            if !profile.repositories.isEmpty {
                Divider()
                Text("Repositories").font(.headline)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 220), spacing: 12, alignment: .leading)],
                          alignment: .leading, spacing: 8) {
                    ForEach(profile.repositories) { repo in
                        Label(repo.name, systemImage: repo.private ? "lock" : "book.closed")
                            .font(.callout)
                            .lineLimit(1)
                            .textSelection(.enabled)
                            .help(repo.private ? "Private repository" : "Public repository")
                    }
                }
            }
        }
        .task(id: profile.avatarId) {
            // The avatar is proxied by the local server; the app never contacts GitHub itself.
            guard let id = profile.avatarId, id > 0 else { avatar = nil; return }
            avatar = await model.avatar(id)
        }
    }
}

/// GitHub-style calendar: one column per week (Monday first), one cell per day.
struct ContributionCalendar: View {
    let days: [Profile.Day]

    var body: some View {
        let weeks = Self.weeks(days)
        let peak = max(days.map(\.count).max() ?? 1, 1)
        let total = Profile(login: "", name: nil, avatarId: nil, repositories: [], totalContributions: nil, days: days).calendarTotal
        VStack(alignment: .leading, spacing: 6) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(alignment: .top, spacing: 3) {
                    ForEach(weeks.indices, id: \.self) { index in
                        VStack(spacing: 3) {
                            ForEach(0..<7, id: \.self) { weekday in
                                cell(weeks[index][weekday], peak: peak)
                            }
                        }
                    }
                }
            }
            .defaultScrollAnchor(.trailing)
            HStack(spacing: 4) {
                Text("Less").font(.caption2).foregroundStyle(.secondary)
                ForEach([0, 1, 2, 3, 4], id: \.self) { level in
                    RoundedRectangle(cornerRadius: 2).fill(Self.color(level: level)).frame(width: 10, height: 10)
                }
                Text("More").font(.caption2).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Contribution calendar, \(total) contributions")
    }

    @ViewBuilder private func cell(_ day: Profile.Day?, peak: Int) -> some View {
        let level = day.map { Profile.level(count: $0.count, peak: peak) } ?? -1
        RoundedRectangle(cornerRadius: 2)
            .fill(level < 0 ? Color.clear : Self.color(level: level))
            .frame(width: 11, height: 11)
            .help(day.map { "\(dayLabel($0.day)): \($0.count) contribution\($0.count == 1 ? "" : "s")" } ?? "")
    }

    static func color(level: Int) -> Color {
        level == 0 ? Color.secondary.opacity(0.15) : Color.accentColor.opacity(0.25 + Double(level) * 0.18)
    }

    /// Groups days into Monday-first weeks; missing days are nil.
    static func weeks(_ days: [Profile.Day]) -> [[Profile.Day?]] {
        let calendar = Calendar.gmt
        let byDate = Dictionary(days.compactMap { day in ISODay.date(day.day).map { ($0, day) } },
                                uniquingKeysWith: { first, _ in first })
        guard let first = byDate.keys.min(), let last = byDate.keys.max(),
              let start = calendar.dateInterval(of: .weekOfYear, for: first)?.start else { return [] }
        var weeks: [[Profile.Day?]] = []
        var cursor = start
        while cursor <= last, weeks.count < 60 {
            weeks.append((0..<7).map { offset in
                calendar.date(byAdding: .day, value: offset, to: cursor).flatMap { byDate[$0] }
            })
            guard let next = calendar.date(byAdding: .day, value: 7, to: cursor) else { break }
            cursor = next
        }
        return weeks
    }
}

/// Title, status and (for pulled sources) a manual sync button.
struct SourcePageHeader: View {
    let model: AppModel
    let source: Source

    var body: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 10) {
                    PageHeader(title: Screen(source).title, subtitle: nil)
                    if model.snapshot.state(source).isDemo { DemoBadge() }
                }
                SourceStatusLine(model: model, source: source)
            }
            Spacer()
            if source.isPullable { SyncButton(model: model, source: source) }
        }
        if model.snapshot.isStoredHistoryOnly(source) { StoredHistoryNote(source: source) }
        if let note = model.syncNotes[source] { SyncNoteView(note: note, zone: model.snapshot.timeZone) }
    }
}

struct SyncButton: View {
    let model: AppModel
    let source: Source

    var body: some View {
        let syncing = model.syncing.contains(source)
        Button {
            model.sync(source)
        } label: {
            if syncing {
                HStack(spacing: 6) { ProgressView().controlSize(.small); Text("Syncing…") }
            } else {
                Label("Sync now", systemImage: "arrow.triangle.2.circlepath")
            }
        }
        .disabled(syncing || !canSync)
        .help(canSync ? "Ask the server to import new \(source.title) data now"
              : "\(source.title) must be enabled on the server to sync")
    }

    private var canSync: Bool {
        model.snapshot.canSync(source)
    }
}

struct SyncNoteView: View {
    let note: SyncNote
    let zone: TimeZone

    var body: some View {
        switch note {
        case .finished(let date, let events):
            Label("Sync finished \(date.shortStamp(in: zone)) · \(events) new or updated event\(events == 1 ? "" : "s")",
                  systemImage: "checkmark.circle")
                .font(.callout).foregroundStyle(.secondary)
        case .failed(let message):
            StateMessage(title: "Sync failed", message: message, symbol: "exclamationmark.triangle")
        case .unconfirmed(let message):
            Label(message, systemImage: "clock.arrow.circlepath")
                .font(.callout).foregroundStyle(.secondary)
        }
    }
}

/// Shown when a source's history is stored on the server but its connector is not enabled.
struct StoredHistoryNote: View {
    let source: Source

    var body: some View {
        Label("Showing stored \(source.title) history. The connector is not enabled on the server, so nothing new is imported.",
              systemImage: "archivebox")
            .font(.callout)
            .foregroundStyle(.secondary)
    }
}
