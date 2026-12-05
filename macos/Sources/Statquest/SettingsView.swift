import StatquestKit
import SwiftUI

struct SettingsView: View {
    let model: AppModel
    // `@State` is a macro in the macOS 27 SDK and its plugin ships only with Xcode, so state is
    // declared as a plain `State` value to keep the app buildable with the Command Line Tools.
    private var addressState = State(wrappedValue: "")
    private var invalidState = State(wrappedValue: false)
    private var address: String {
        get { addressState.wrappedValue }
        nonmutating set { addressState.wrappedValue = newValue }
    }
    private var invalid: Bool {
        get { invalidState.wrappedValue }
        nonmutating set { invalidState.wrappedValue = newValue }
    }

    var body: some View {
        let snapshot = model.snapshot
        VStack(alignment: .leading, spacing: 18) {
            PageHeader(title: "Settings", subtitle: "Server connection and data sources")

            Panel(title: "Statquest server",
                  caption: "The app only talks to a server on this Mac. Connector credentials stay in the server's .env and are never sent to the app.") {
                HStack {
                    TextField("http://127.0.0.1:8080", text: addressState.projectedValue)
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 280)
                        .onSubmit(apply)
                    Button("Apply", action: apply)
                        .disabled(address.isEmpty || address == model.server.description)
                    Button("Default") {
                        address = ServerAddress.standard.description
                        apply()
                    }
                    .disabled(model.server == .standard)
                }
                if invalid {
                    Label("Use an http:// address on 127.0.0.1, localhost or [::1].", systemImage: "xmark.octagon")
                        .font(.caption).foregroundStyle(.red)
                }
                Grid(alignment: .leading, horizontalSpacing: 20, verticalSpacing: 6) {
                    GridRow { Text("Status").foregroundStyle(.secondary); Text(status(snapshot)) }
                    if let health = snapshot.health {
                        GridRow { Text("Time zone").foregroundStyle(.secondary); Text(health.timezone) }
                        if let version = health.version {
                            GridRow { Text("Server version").foregroundStyle(.secondary); Text(version) }
                        }
                        GridRow {
                            Text("Demo mode").foregroundStyle(.secondary)
                            Text(health.demoMode ? "On – sources without data show synthetic numbers" : "Off")
                        }
                    }
                    if let loaded = snapshot.loadedAt {
                        GridRow {
                            Text("Last reload").foregroundStyle(.secondary)
                            Text(loaded.shortStamp(in: snapshot.timeZone))
                        }
                    }
                }
                .font(.callout)
            }

            Panel(title: "Data sources") {
                ForEach(Array(Source.allCases.enumerated()), id: \.element) { index, source in
                    if index > 0 { Divider() }
                    ConnectorRow(model: model, source: source)
                }
            }

            Panel(title: "Help") {
                Link(destination: Guides.install) { Label("Installing and running the app", systemImage: "book") }
                Link(destination: Guides.appleHealth) {
                    Label("Sending Apple Health data with Shortcuts", systemImage: "iphone")
                }
            }
        }
        .onAppear { address = model.server.description }
    }

    private func apply() {
        invalid = !model.setServer(address)
        if !invalid { address = model.server.description }
    }

    private func status(_ snapshot: Snapshot) -> String {
        switch snapshot.connection {
        case .connecting: "Connecting to \(model.server)…"
        case .online: "Connected to \(model.server)"
        case .offline: "Not reachable at \(model.server)"
        case .failed(let message): "Error: \(message)"
        }
    }
}

struct ConnectorRow: View {
    let model: AppModel
    let source: Source

    var body: some View {
        let snapshot = model.snapshot
        let connector = snapshot.connectors[source.rawValue]
        let zone = snapshot.timeZone
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: source.symbol).frame(width: 22).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    Text(source.title).font(.headline)
                    status(connector, snapshot: snapshot)
                }
                if let connector {
                    if source == .appleHealth {
                        // Only real Apple Health data counts here, never the demo source.
                        let latest = snapshot.modes[source] == .live
                            ? snapshot.state(.appleHealth).value?.latestMeasurement() : nil
                        Text(latest.map { "Latest measurement \($0.shortStamp(in: zone))" }
                             ?? (connector.eventsTotal > 0 ? "\(connector.eventsTotal.formatted()) events received"
                                 : "Nothing received from iPhone yet"))
                    } else if let date = connector.lastSyncAt {
                        Text("Last sync \(date.shortStamp(in: zone)) · \(connector.eventsTotal.formatted()) events stored"
                             + (connector.intervalMinutes.map { " · every \($0) min" } ?? ""))
                    } else if connector.enabled {
                        Text("Not synced yet")
                    }
                    if connector.lastStatus == "error", let error = connector.lastError {
                        Text(error).foregroundStyle(.red).textSelection(.enabled)
                    }
                    if !connector.enabled {
                        Text(source.setupHint)
                    }
                } else if snapshot.health != nil {
                    Text("This server does not provide the \(source.rawValue) connector.")
                }
                if let note = model.syncNotes[source] { SyncNoteView(note: note, zone: zone) }
            }
            .font(.callout)
            .foregroundStyle(.secondary)
            Spacer()
            if source.isPullable {
                SyncButton(model: model, source: source)
            } else {
                Link("Shortcuts guide", destination: Guides.appleHealth)
            }
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder private func status(_ connector: Connector?, snapshot: Snapshot) -> some View {
        if snapshot.health == nil {
            EmptyView()
        } else if connector?.lastStatus == "error" {
            Badge(text: "Error", symbol: "exclamationmark.triangle", tint: .red)
        } else if connector?.enabled == true && (source != .appleHealth || snapshot.modes[source] == .live) {
            Badge(text: "Connected", symbol: "checkmark.circle", tint: .green)
        } else if snapshot.modes[source] == .demo {
            DemoBadge()
        } else if connector?.configured == true {
            Badge(text: "Disabled", symbol: "pause.circle")
        } else {
            Badge(text: "Not configured", symbol: "minus.circle")
        }
    }
}
