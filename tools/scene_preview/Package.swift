// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "scene-preview",
    platforms: [.macOS(.v15)],
    dependencies: [.package(path: "../../Packages/WatPathKit")],
    targets: [
        .executableTarget(name: "scene-preview", dependencies: [
            .product(name: "CampusGeo", package: "WatPathKit"),
            .product(name: "CampusScene", package: "WatPathKit"),
        ]),
    ]
)
