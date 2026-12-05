# Statquest for macOS

Native SwiftUI client for the local Statquest server. Install and usage:
[docs/macos/install.md](../docs/macos/install.md). Apple Health from iPhone:
[docs/macos/apple-health-shortcuts.md](../docs/macos/apple-health-shortcuts.md).

| Target | What |
|---|---|
| `StatquestKit` | Typed API client, loopback-only `ServerAddress`, day ranges and trends, error → section-state mapping, parallel `Loader`, `Store` (reloads, syncs and avatar cache scoped to the current server; sync reloads only after a confirmed terminal run), overflow-safe formatting (`Quantity`) |
| `Statquest` | The app: sidebar with Overview, GitHub, Spotify, Health, Settings |
| `StatquestKitChecks` | Library checks against captured JSON fixtures (`swift run StatquestKitChecks`); stands in for XCTest, which the Command Line Tools lack |

```bash
swift run StatquestKitChecks   # checks
swift build -c release         # release build
./build-app.sh                 # dist/Statquest.app
```
