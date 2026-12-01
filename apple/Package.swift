// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Otter",
    platforms: [.macOS(.v14)],
    dependencies: [.package(path: "Packages/SidecarHost")],
    targets: [.executableTarget(name: "Otter", dependencies: ["SidecarHost"], path: "App/macOS",
                                sources: ["OtterMain.swift"])]
)
