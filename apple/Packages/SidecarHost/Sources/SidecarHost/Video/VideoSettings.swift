import CoreGraphics

struct VideoSettings: Equatable {
    let width: Int
    let height: Int
    let fps: Int
    let bitrateMbps: Int

    var resolutionLabel: String { "\(width)×\(height)" }

    func fitting(_ source: CGSize) -> Self {
        guard source.width > 0, source.height > 0 else { return self }
        let aspect = source.width / source.height
        let scaledHeight = Int(CGFloat(width) / aspect)
        let fittedWidth = scaledHeight > height ? Int(CGFloat(height) * aspect) : width
        let fittedHeight = min(height, scaledHeight)
        return Self(
            width: max(2, fittedWidth & ~1), height: max(2, fittedHeight & ~1),
            fps: fps, bitrateMbps: bitrateMbps)
    }
}
