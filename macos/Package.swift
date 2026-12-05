// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "StatquestMac",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "Statquest", targets: ["Statquest"])],
    targets: [
        .target(name: "StatquestKit"),
        .executableTarget(name: "Statquest", dependencies: ["StatquestKit"]),
        .testTarget(name: "StatquestKitTests", dependencies: ["StatquestKit"])
    ]
)
