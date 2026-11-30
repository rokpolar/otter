// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SidecarHost",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "SidecarHost", targets: ["SidecarHost"])
    ],
    targets: [
        .testTarget(name: "SidecarHostTests", dependencies: ["SidecarHost"]),
        .target(
            name: "SidecarHostC",
            path: "Sources/SidecarHostC",
            publicHeadersPath: ".",
            linkerSettings: [
                .linkedFramework("IOKit"),
                .linkedFramework("CoreFoundation"),
                .linkedFramework("CoreGraphics"),
                .linkedFramework("Foundation"),
            ]
        ),
        .target(
            name: "SidecarHost",
            dependencies: ["SidecarHostC"],
            path: "Sources/SidecarHost",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("CoreGraphics"),
                .linkedFramework("CoreMedia"),
                .linkedFramework("CoreVideo"),
                .linkedFramework("IOKit"),
                .linkedFramework("ScreenCaptureKit"),
                .linkedFramework("SwiftUI"),
                .linkedFramework("VideoToolbox"),
            ]
        ),
    ]
)
