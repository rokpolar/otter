import Foundation
import IOKit

struct USBLinkInfo: Equatable {
    let protocolName: String
    let speed: String

    static func read(serial: String? = nil, accessory: Bool = false) -> Self? {
        guard accessory || serial?.isEmpty == false else { return nil }
        var iterator: io_iterator_t = 0
        guard IOServiceGetMatchingServices(kIOMainPortDefault,
                    IOServiceMatching("IOUSBHostDevice"), &iterator) == KERN_SUCCESS else { return nil }
        defer { IOObjectRelease(iterator) }
        var matches: [USBLinkInfo] = []
        while case let device = IOIteratorNext(iterator), device != 0 {
            defer { IOObjectRelease(device) }
            var properties: Unmanaged<CFMutableDictionary>?
            guard IORegistryEntryCreateCFProperties(device, &properties, nil, 0) == KERN_SUCCESS,
                  let values = properties?.takeRetainedValue() as? [String: Any] else { continue }
            let isAccessory = (values["idVendor"] as? NSNumber)?.intValue == 0x18d1
                && [0x2d00, 0x2d01].contains((values["idProduct"] as? NSNumber)?.intValue ?? -1)
            let matchesSerial = serial != nil && values["USB Serial Number"] as? String == serial
            guard accessory ? isAccessory : matchesSerial,
                  let speed = values["Device Speed"] as? NSNumber,
                  let link = negotiated(speed: speed.intValue) else { continue }
            matches.append(link)
        }
        // Do not attribute another connected device's link to this session.
        return matches.count == 1 ? matches[0] : nil
    }

    static func productName(serial: String? = nil, accessory: Bool = false) -> String? {
        guard accessory || serial?.isEmpty == false else { return nil }
        var iterator: io_iterator_t = 0
        guard IOServiceGetMatchingServices(kIOMainPortDefault,
                    IOServiceMatching("IOUSBHostDevice"), &iterator) == KERN_SUCCESS else { return nil }
        defer { IOObjectRelease(iterator) }
        var names: [String] = []
        while case let device = IOIteratorNext(iterator), device != 0 {
            defer { IOObjectRelease(device) }
            var properties: Unmanaged<CFMutableDictionary>?
            guard IORegistryEntryCreateCFProperties(device, &properties, nil, 0) == KERN_SUCCESS,
                  let values = properties?.takeRetainedValue() as? [String: Any] else { continue }
            let isAccessory = (values["idVendor"] as? NSNumber)?.intValue == 0x18d1
                && [0x2d00, 0x2d01].contains((values["idProduct"] as? NSNumber)?.intValue ?? -1)
            let matchesSerial = serial != nil && values["USB Serial Number"] as? String == serial
            guard accessory ? isAccessory : matchesSerial,
                  let raw = values["USB Product Name"] as? String else { continue }
            let cleaned = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !cleaned.isEmpty,
                  !["android", "android accessory"].contains(cleaned.lowercased()) else { continue }
            names.append(cleaned)
        }
        return names.count == 1 ? names[0] : nil
    }

    static func negotiated(speed: Int) -> Self? {
        // "Device Speed" uses the kUSBDeviceSpeed constants in IOKit/usb/USB.h.
        switch speed {
        case 0: return Self(protocolName: "USB 1.x (Low-Speed)", speed: "1.5 Mbps")
        case 1: return Self(protocolName: "USB 1.x (Full-Speed)", speed: "12 Mbps")
        case 2: return Self(protocolName: "USB 2.0 (High-Speed)", speed: "480 Mbps")
        case 3: return Self(protocolName: "USB 3.x (SuperSpeed)", speed: "5 Gbps")
        case 4: return Self(protocolName: "USB 3.x (SuperSpeedPlus)", speed: "10 Gbps")
        case 5: return Self(protocolName: "USB 3.x (SuperSpeedPlus ×2)", speed: "20 Gbps")
        default: return nil
        }
    }
}
