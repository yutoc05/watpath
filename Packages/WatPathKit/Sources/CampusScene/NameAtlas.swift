#if canImport(Metal)
import CoreGraphics
import CoreText
import Foundation
import Metal

/// The names of streets, parks and lakes around campus: pictures of the text, all in one texture,
/// and where each goes. They're part of the scene, so they move with it and buildings hide them.
struct NameAtlas {
    /// `Name` in Campus.msl.
    struct Instance {
        var place, along: SIMD2<Float>
        /// Left, top, right and bottom, in the texture.
        var picture: SIMD4<Float>
        /// In points.
        var size: SIMD2<Float>
        var reach: Float
        var padding: Float = 0
        var color: SIMD4<Float>
    }

    private struct Style {
        var size: Double
        var weight: Double
        var spacing = 0.0
        var isItalic = false
        var color: SIMD3<Double>
    }

    /// Pixels to a point, as on every iPhone this is for.
    private static let scale = 3.0
    /// Points across, and how far the pale outline reaches around the letters.
    private static let width = 680.0, outline = 1.6

    /// The letters in one channel, and them with their outline in the other.
    let texture: any MTLTexture
    let instances: [Instance]

    init?(_ names: [SceneFile.Name], device: any MTLDevice) {
        struct Picture {
            let line, outlined: CTLine
            let origin, size: SIMD2<Double>
            let ascent: Double
        }
        var pictures: [String: Picture] = [:], next = SIMD2(0.0, 0.0), row = 0.0
        let margin = Self.outline + 0.7
        for name in names where pictures[name.text] == nil {
            let style = Self.style(of: name.kind), line = Self.line(name.text, style, isOutlined: false)
            var ascent: CGFloat = 0, descent: CGFloat = 0
            let length = CTLineGetTypographicBounds(line, &ascent, &descent, nil) - style.spacing
            let size = SIMD2(length + 2 * margin, ascent + descent + 2 * margin).rounded(.up)
            if next.x + size.x > Self.width { next = SIMD2(0, next.y + row); row = 0 }
            pictures[name.text] = Picture(line: line, outlined: Self.line(name.text, style, isOutlined: true), origin: next, size: size, ascent: ascent)
            next.x += size.x
            row = max(row, size.y)
        }
        let columns = Int(Self.width * Self.scale), rows = Int((next.y + row) * Self.scale)
        guard rows > 0 else { return nil }

        func painted(_ line: KeyPath<Picture, CTLine>) -> CGContext? {
            guard let context = CGContext(data: nil, width: columns, height: rows, bitsPerComponent: 8, bytesPerRow: columns, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
            context.scaleBy(x: Self.scale, y: Self.scale)
            context.setLineJoin(.round)
            for picture in pictures.values {
                context.textPosition = CGPoint(x: picture.origin.x + margin, y: Double(rows) / Self.scale - picture.origin.y - margin - picture.ascent)
                CTLineDraw(picture[keyPath: line], context)
            }
            return context
        }
        guard let letters = painted(\.line), let outlined = painted(\.outlined), let a = letters.data, let b = outlined.data else { return nil }
        var pixels = [UInt8](repeating: 0, count: 2 * columns * rows)
        for i in 0..<columns * rows {
            pixels[2 * i] = a.load(fromByteOffset: i, as: UInt8.self)
            pixels[2 * i + 1] = b.load(fromByteOffset: i, as: UInt8.self)
        }
        let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rg8Unorm, width: columns, height: rows, mipmapped: false)
        guard let texture = device.makeTexture(descriptor: descriptor) else { return nil }
        texture.replace(region: MTLRegionMake2D(0, 0, columns, rows), mipmapLevel: 0, withBytes: pixels, bytesPerRow: 2 * columns)
        self.texture = texture
        let whole = SIMD2(Self.width, Double(rows) / Self.scale)
        instances = names.compactMap { name in
            guard let picture = pictures[name.text] else { return nil }
            let low = SIMD2<Float>(picture.origin / whole), high = SIMD2<Float>((picture.origin + picture.size) / whole)
            let color = SIMD3<Float>(Self.style(of: name.kind).color)
            return Instance(
                place: SIMD2(Float(name.at[0]), Float(name.at[1])), along: SIMD2(Float(name.at[2]), Float(name.at[3])),
                picture: SIMD4(low.x, low.y, high.x, high.y), size: SIMD2<Float>(picture.size), reach: Float(name.reach), color: SIMD4(color, 1)
            )
        }
    }

    private static func style(of kind: SceneFile.Name.Kind) -> Style {
        switch kind {
        case .main: Style(size: 11.5, weight: 0.3, spacing: 0.5, color: SIMD3(0.36, 0.37, 0.40))
        case .street: Style(size: 9.5, weight: 0.2, spacing: 0.6, color: SIMD3(0.45, 0.45, 0.47))
        case .park: Style(size: 11.5, weight: 0.3, color: SIMD3(0.16, 0.48, 0.24))
        case .water: Style(size: 11, weight: 0.2, isItalic: true, color: SIMD3(0.16, 0.47, 0.66))
        case .stop: Style(size: 11, weight: 0.3, color: SIMD3(0.16, 0.36, 0.76))
        }
    }

    private static func line(_ text: String, _ style: Style, isOutlined: Bool) -> CTLine {
        let system = CTFontCreateUIFontForLanguage(.system, style.size, nil) ?? CTFontCreateWithName("Helvetica" as CFString, style.size, nil)
        let descriptor = CTFontDescriptorCreateCopyWithAttributes(CTFontCopyFontDescriptor(system), [kCTFontTraitsAttribute: [kCTFontWeightTrait: style.weight]] as CFDictionary)
        var font = CTFontCreateWithFontDescriptor(descriptor, style.size, nil)
        if style.isItalic { font = CTFontCreateCopyWithSymbolicTraits(font, 0, nil, .traitItalic, .traitItalic) ?? font }
        let white = CGColor(gray: 1, alpha: 1)
        var attributes: [CFString: Any] = [kCTFontAttributeName: font, kCTForegroundColorAttributeName: white, kCTKernAttributeName: style.spacing]
        if isOutlined {
            // In percent of the font's size, and negative to fill the letters in as well.
            attributes[kCTStrokeWidthAttributeName] = -200 * outline / style.size
            attributes[kCTStrokeColorAttributeName] = white
        }
        return CTLineCreateWithAttributedString(CFAttributedStringCreate(nil, text as CFString, attributes as CFDictionary))
    }
}
#endif
