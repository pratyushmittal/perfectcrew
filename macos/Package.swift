// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "PerfectCrewApp",
    platforms: [
        .macOS(.v13)
    ],
    products: [
        .executable(name: "PerfectCrewApp", targets: ["PerfectCrewApp"])
    ],
    targets: [
        .executableTarget(
            name: "PerfectCrewApp",
            path: "Sources/PerfectCrewApp"
        )
    ]
)
