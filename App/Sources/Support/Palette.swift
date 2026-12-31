import CampusModel
import SwiftUI

/// The University of Waterloo's colors, from its brand guide. Gold and black mark the way: the
/// route, the buttons, the bridges and the door that's picked. A faculty's color marks its
/// buildings, here in the softer tone it has on the Path Map. On gold the ink is always black,
/// since white can't be read on it.
enum Palette {
    static let gold = UIColor(rgb: 0xFED34C)
    static let paleGold = UIColor(rgb: 0xF2EDA8)
    static let paleGray = UIColor(rgb: 0xDFDFDF)
    static let lightGray = UIColor(rgb: 0xA2A2A2)
    static let gray = UIColor(rgb: 0x787878)
}

/// A color to fill something small with, and the ink that can be read on it.
struct Swatch {
    static let gold = Swatch(fill: Color(Palette.gold), ink: .black)

    let fill: Color
    let ink: Color
}

extension Building {
    /// Its faculty's or college's color, or gold if the whole university shares it.
    var swatch: Swatch {
        guard let color, let rgb = UInt32(color.dropFirst(), radix: 16) else { return .gold }
        return Swatch(fill: Color(UIColor(rgb: rgb)), ink: UIColor.luminance(of: rgb) > 0.3 ? .black : .white)
    }
}

extension View {
    /// The one button on screen that moves things along: black on gold.
    func mainButton() -> some View {
        buttonStyle(.glassProminent).tint(Swatch.gold.fill).foregroundStyle(Swatch.gold.ink)
    }
}

extension UIColor {
    fileprivate convenience init(rgb: UInt32) {
        let (red, green, blue) = Self.channels(of: rgb)
        self.init(red: red, green: green, blue: blue, alpha: 1)
    }

    /// How bright it looks, from 0 to 1, as WCAG measures it.
    fileprivate static func luminance(of rgb: UInt32) -> Double {
        func light(_ value: Double) -> Double { value <= 0.04045 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4) }
        let (red, green, blue) = channels(of: rgb)
        return 0.2126 * light(red) + 0.7152 * light(green) + 0.0722 * light(blue)
    }

    private static func channels(of rgb: UInt32) -> (Double, Double, Double) {
        (Double(rgb >> 16 & 0xFF) / 255, Double(rgb >> 8 & 0xFF) / 255, Double(rgb & 0xFF) / 255)
    }
}
