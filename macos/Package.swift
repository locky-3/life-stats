// swift-tools-version: 6.0
import PackageDescription

// Builds with the Command Line Tools alone (no Xcode). XCTest and swift-testing are not
// available there, so library checks live in the `StatquestKitChecks` executable:
//   swift run StatquestKitChecks
let package = Package(
    name: "StatquestMac",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Statquest", targets: ["Statquest"]),
        .executable(name: "StatquestKitChecks", targets: ["StatquestKitChecks"]),
    ],
    targets: [
        .target(name: "StatquestKit"),
        .executableTarget(name: "Statquest", dependencies: ["StatquestKit"]),
        .executableTarget(
            name: "StatquestKitChecks",
            dependencies: ["StatquestKit"],
            resources: [.copy("Fixtures")]
        ),
    ]
)
