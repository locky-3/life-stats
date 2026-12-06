import Foundation
import Observation

/// Outcome of the last manual sync of a source, shown next to its sync button.
public enum SyncNote: Equatable, Sendable {
    /// The sync history reported the accepted run as `ok`.
    case finished(Date, events: Int)
    /// The server refused the sync, or reported the accepted run as `error`.
    case failed(String)
    /// The server accepted the sync, but no terminal status was seen (still running, or the
    /// history could not be read). Data is not reloaded on this outcome.
    case unconfirmed(String)

    public static let unconfirmedMessage =
        "The server accepted the sync but has not reported a result yet. Reload in a moment to see whether it finished."
}

/// Everything the window shows, and the work that keeps it current. All state belongs to one
/// server *generation*: switching the server starts a new generation, cancels the old one's
/// loads, syncs and avatar requests, and every result is checked against its generation after
/// each `await`, so nothing from server A is ever shown for server B. Work is also bound to its
/// generation when it is *started*: a sync captures the client of the server the user pressed
/// *Sync now* for, so even a queued task that only begins running after a switch can never
/// address the new server.
///
/// Reloads run in a task the store owns, not in the caller's task. Closing a window therefore
/// never cancels a reload that another window (or a sync) is waiting for, and cancelled work is
/// never published.
@MainActor @Observable
public final class Store {
    public private(set) var server: ServerAddress
    public private(set) var generation = 0
    public private(set) var snapshot = Snapshot()
    public private(set) var syncNotes: [Source: SyncNote] = [:]
    private var refreshTask: Task<Void, Never>?
    private var syncTasks: [Source: Task<Void, Never>] = [:]

    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let days: Int
    @ObservationIgnored private let now: @Sendable () -> Date
    @ObservationIgnored private let sleep: @Sendable (Duration) async throws -> Void
    @ObservationIgnored private let pollInterval: Duration
    @ObservationIgnored private let pollAttempts: Int
    @ObservationIgnored private let pollDeadline: Duration
    @ObservationIgnored private let uptime: Uptime
    @ObservationIgnored private var pending = false
    @ObservationIgnored private var currentLoad: Task<Snapshot, Never>?
    @ObservationIgnored private var avatars: [Int: Data] = [:]
    @ObservationIgnored private var avatarTasks: [Int: Task<Data?, Never>] = [:]
    /// Number of loads whose result was published; lets checks count passes.
    @ObservationIgnored public private(set) var publishedLoads = 0

    public init(
        server: ServerAddress = .standard,
        transport: any HTTPTransport = URLSessionTransport(),
        days: Int = 30,
        now: @escaping @Sendable () -> Date = { .now },
        sleep: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        pollInterval: Duration = .seconds(2),
        pollAttempts: Int = 90,
        pollDeadline: Duration = Client.syncDeadline,
        uptime: @escaping Uptime = systemUptime
    ) {
        self.server = server
        self.transport = transport
        self.days = days
        self.now = now
        self.sleep = sleep
        self.pollInterval = pollInterval
        self.pollAttempts = pollAttempts
        self.pollDeadline = pollDeadline
        self.uptime = uptime
    }

    public var client: Client { Client(server: server, transport: transport, sleep: sleep, uptime: uptime) }
    public var refreshing: Bool { refreshTask != nil }
    public var syncing: Set<Source> { Set(syncTasks.keys) }

    // MARK: Reload

    /// Reloads everything and returns once a reload that started after this call has been
    /// published (or superseded by a server switch). Calls made while a reload runs queue one
    /// more pass instead of starting a second one.
    public func refresh() async {
        pending = true
        let task: Task<Void, Never>
        if let refreshTask {
            task = refreshTask
        } else {
            task = Task { await self.drain() }
            refreshTask = task
        }
        await task.value
    }

    private func drain() async {
        while pending {
            pending = false
            let started = generation
            let loader = Loader(client: client, days: days)
            let date = now()
            let load = Task { await loader.load(now: date) }
            currentLoad = load
            let next = await load.value
            if currentLoad == load { currentLoad = nil }
            // A load cancelled by a server switch, or started for an older server, is dropped
            // and the loop reloads for the current server.
            guard started == generation, !load.isCancelled else {
                pending = true
                continue
            }
            snapshot = next
            publishedLoads += 1
        }
        refreshTask = nil
    }

    // MARK: Server

    /// Switches to `address`. Returns false when it is already the current server. The caller
    /// starts the first reload of the new generation.
    @discardableResult
    public func setServer(_ address: ServerAddress) -> Bool {
        guard address != server else { return false }
        server = address
        generation += 1
        snapshot = Snapshot()
        syncNotes = [:]
        currentLoad?.cancel()
        currentLoad = nil
        for task in syncTasks.values { task.cancel() }
        syncTasks = [:]
        for task in avatarTasks.values { task.cancel() }
        avatarTasks = [:]
        avatars = [:]
        return true
    }

    // MARK: Sync

    /// Starts a manual pull of `source`. Data reloads only after the sync history confirms a
    /// terminal result for the accepted run within the poll deadline (three minutes of elapsed
    /// time after the server accepted the sync, a history read still in flight included).
    /// *Sync now* is released when that result (or the unconfirmed outcome) is known, whatever
    /// it is; the reload then continues without holding the button.
    public func sync(_ source: Source) {
        guard source.isPullable, syncTasks[source] == nil else { return }
        // Bind the work to the server and generation the user pressed *Sync now* for. The task
        // may only start running after a later `setServer` in the same main-actor turn; it
        // must then neither read the new server's client nor send anything.
        let started = generation
        let client = self.client
        syncNotes[source] = nil
        syncTasks[source] = Task { await self.runSync(source, client: client, generation: started) }
    }

    private func runSync(_ source: Source, client: Client, generation started: Int) async {
        // Only the current generation's task owns the `syncTasks` slot; an old task unwinding
        // late must not clear a sync the user started on the new server. The slot is released
        // as soon as the result is known, before the reload; after that the task no longer
        // owns it (the user may already have started another sync), so it clears it only once.
        var released = false
        func release() {
            guard !released else { return }
            released = true
            if generation == started { syncTasks[source] = nil }
        }
        defer { release() }
        // A task queued before a server switch starts here already superseded: send nothing.
        guard generation == started, !Task.isCancelled else { return }
        let runId: Int
        do {
            runId = try await client.startSync(source)
        } catch {
            // Without a run ID (no 202, or a 202 whose body could not be decoded; the server may
            // still have queued a run), this task skips polling and reloading.
            guard generation == started, !Task.isCancelled else { return }
            syncNotes[source] = .failed(Failure(error).message)
            return
        }
        let note: SyncNote
        let terminal: Bool
        do {
            let run = try await client.waitForRun(
                source, id: runId, interval: pollInterval, deadline: pollDeadline, attempts: pollAttempts
            )
            note = .finished(run.finishedAt ?? now(), events: run.eventsIngested)
            terminal = true
        } catch ClientError.syncFailed(let detail) {
            note = .failed(detail ?? "The sync finished with an error.")
            terminal = true
        } catch {
            note = .unconfirmed(SyncNote.unconfirmedMessage)
            terminal = false
        }
        guard generation == started, !Task.isCancelled else { return }
        syncNotes[source] = note
        // Sync now is free again here: the reload below can be slow (it has its own request
        // limits) and must not extend the button's busy time past the poll deadline.
        release()
        if terminal { await refresh() }
    }

    // MARK: Avatar

    /// GitHub avatar bytes through the server's proxy, cached per server generation.
    public func avatar(_ id: Int) async -> Data? {
        guard id > 0 else { return nil }
        if let cached = avatars[id] { return cached }
        let started = generation
        let task: Task<Data?, Never>
        if let existing = avatarTasks[id] {
            task = existing
        } else {
            let client = self.client
            task = Task { try? await client.avatar(id: id) }
            avatarTasks[id] = task
        }
        let data = await task.value
        guard generation == started, !task.isCancelled else { return nil }
        if avatarTasks[id] == task { avatarTasks[id] = nil }
        if let data { avatars[id] = data }
        return data
    }

    /// Number of cached avatars (for checks).
    public var cachedAvatarCount: Int { avatars.count }

    // MARK: Checks

    /// Waits until no reload or sync of the current generation is running.
    public func settle() async {
        while true {
            if let task = syncTasks.values.first {
                await task.value
            } else if let task = refreshTask {
                await task.value
            } else {
                return
            }
        }
    }
}
