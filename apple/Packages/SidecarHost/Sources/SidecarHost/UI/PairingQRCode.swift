import CoreGraphics
import CoreImage
import CoreImage.CIFilterBuiltins

/// Renders a pairing invitation as a QR code with Core Image's built-in generator (no
/// third-party code). One module per pixel; the view scales it up without smoothing.
enum PairingQRCode {
    static func image(for text: String) -> CGImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        filter.correctionLevel = "M"
        guard let output = filter.outputImage else { return nil }
        return CIContext(options: [.useSoftwareRenderer: true]).createCGImage(output, from: output.extent)
    }
}
