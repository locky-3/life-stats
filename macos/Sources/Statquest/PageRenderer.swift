#if DEBUG
import AppKit
import StatquestKit
import SwiftUI

/// Debug-only: `swift run Statquest -renderPages <dir> [-serverAddress <url>]` loads data once,
/// writes a PNG of every page in light and dark appearance, and quits. Used to review layout
/// without screen-recording permissions. Not compiled into release builds.
@MainActor
enum PageRenderer {
    static func runIfRequested(_ model: AppModel) {
        guard let directory = UserDefaults.standard.string(forKey: "renderPages") else { return }
        Task { @MainActor in
            await model.refresh()
            let pages: [(String, AnyView)] = [
                ("overview", AnyView(OverviewView(model: model, open: { _ in }))),
                ("github", AnyView(GitHubView(model: model))),
                ("spotify", AnyView(SpotifyView(model: model))),
                ("health", AnyView(HealthView(model: model))),
                ("settings", AnyView(SettingsView(model: model))),
            ]
            for (name, page) in pages {
                for scheme in [ColorScheme.light, .dark] {
                    let view = VStack(alignment: .leading, spacing: 20) {
                        ConnectionBanner(model: model)
                        page
                    }
                    .padding(28)
                    .frame(width: 1000, alignment: .leading)
                    .background(Color(nsColor: .windowBackgroundColor))
                    .environment(\.colorScheme, scheme)
                    let renderer = ImageRenderer(content: view)
                    renderer.scale = 1
                    guard let image = renderer.cgImage else { continue }
                    let rep = NSBitmapImageRep(cgImage: image)
                    let url = URL(fileURLWithPath: directory).appendingPathComponent("\(name)-\(scheme == .dark ? "dark" : "light").png")
                    try? rep.representation(using: .png, properties: [:])?.write(to: url)
                }
            }
            NSApp.terminate(nil)
        }
    }
}
#endif
