import CampusModel
import MapKit
import UIKit

/// The ground around campus, in place of Apple's. MapKit can't leave its gray buildings out, and they
/// can't be put behind campus or in front of it, but it draws none where an overlay replaces its map.
/// Its labels stay, on top. SceneRenderer stands our own buildings on this.
nonisolated final class LandTiles: MKTileOverlay, @unchecked Sendable {
    private struct Shape {
        let path: CGPath
        let bounds: CGRect
    }

    private struct Streets {
        let width: Double
        let color, edge: CGColor
        let lines: [Shape]
    }

    /// Points across, at least, however far out the map is.
    private static let thinnest = 1.0
    /// How far a street's edge shows on each side, in meters, and at least in points.
    private static let edge = (meters: 0.5, points: 0.5)

    private let land: Land
    private let metersPerUnit: Double
    private let color: CGColor
    private let areas: [(color: CGColor, shapes: [Shape])]
    private let streets: [[Streets]]

    @concurrent
    static func load(from directory: URL) async throws -> LandTiles {
        LandTiles(try Land.load(from: directory))
    }

    init(_ land: Land) {
        self.land = land
        let latitude = MKMapPoint(x: 0, y: MKMapSize.world.height * (Double(land.north + land.south + 1) / 2) / pow(2, Double(land.zoom))).coordinate.latitude
        metersPerUnit = MKMetersPerMapPointAtLatitude(latitude) * MKMapSize.world.width / pow(2, Double(land.zoom)) / Double(land.unit)
        color = Self.color(land.land)
        areas = land.areas.map { area in (Self.color(area.color), area.polygons.map { Self.shape($0, closed: true) }) }
        streets = land.streets.map { groups in
            groups.map { Streets(width: $0.width, color: Self.color($0.color), edge: Self.color($0.edge), lines: $0.lines.map { Self.shape([$0], closed: false) }) }
        }
        super.init(urlTemplate: nil)
        canReplaceMapContent = true
    }

    override var boundingMapRect: MKMapRect {
        let side = MKMapSize.world.width / pow(2, Double(land.zoom))
        return MKMapRect(
            x: Double(land.west) * side, y: Double(land.north) * side,
            width: Double(land.east - land.west + 1) * side, height: Double(land.south - land.north + 1) * side
        )
    }

    override func loadTile(at path: MKTileOverlayPath, result: @escaping (Data?, (any Error)?) -> Void) {
        // MapKit asks for the tiles just outside as well, and shows its own map where there's an error.
        let side = side(of: path), seen = MKMapRect(x: Double(path.x) * side, y: Double(path.y) * side, width: side, height: side)
        let shared = seen.intersection(boundingMapRect)
        guard shared.width > side / 1000, shared.height > side / 1000 else { return result(nil, CocoaError(.fileNoSuchFile)) }
        let format = UIGraphicsImageRendererFormat()
        format.scale = path.contentScaleFactor
        format.preferredRange = .standard
        result(UIGraphicsImageRenderer(size: tileSize, format: format).pngData { draw(path, in: $0.cgContext) }, nil)
    }

    /// In map points.
    private func side(of tile: MKTileOverlayPath) -> Double { MKMapSize.world.width / pow(2, Double(tile.z)) }

    private func draw(_ tile: MKTileOverlayPath, in context: CGContext) {
        // How much of the ground it shows, in the land's units.
        let side = Double(land.unit) * pow(2, Double(land.zoom - tile.z))
        let origin = CGPoint(x: Double(tile.x) * side - Double(land.west * land.unit), y: Double(tile.y) * side - Double(land.north * land.unit))
        let scale = tileSize.width / side, metersToUnits = 1 / metersPerUnit
        context.scaleBy(x: scale, y: scale)
        context.translateBy(x: -origin.x, y: -origin.y)
        // A tile from far out can reach past the edge.
        context.clip(to: CGRect(x: 0, y: 0, width: (land.east - land.west + 1) * land.unit, height: (land.south - land.north + 1) * land.unit))
        context.setFillColor(color)
        context.fill(CGRect(origin: origin, size: CGSize(width: side, height: side)))
        let seen = CGRect(x: origin.x, y: origin.y, width: side, height: side)

        for area in areas {
            context.setFillColor(area.color)
            for shape in area.shapes where shape.bounds.intersects(seen) {
                context.addPath(shape.path)
                context.fillPath(using: .evenOdd)
            }
        }
        context.setLineCap(.round)
        context.setLineJoin(.round)
        let edge = 2 * max(Self.edge.meters * metersToUnits, Self.edge.points / scale)
        for groups in streets {
            for isEdge in [true, false] {
                for group in groups {
                    let width = max(group.width * metersToUnits, Self.thinnest / scale) + (isEdge ? edge : 0)
                    for line in group.lines where line.bounds.insetBy(dx: -width, dy: -width).intersects(seen) { context.addPath(line.path) }
                    context.setLineWidth(width)
                    context.setStrokeColor(isEdge ? group.edge : group.color)
                    context.strokePath()
                }
            }
        }
    }

    private static func shape(_ rings: [[Int32]], closed: Bool) -> Shape {
        let path = CGMutablePath()
        for ring in rings {
            path.addLines(between: stride(from: 0, to: ring.count - 1, by: 2).map { CGPoint(x: Double(ring[$0]), y: Double(ring[$0 + 1])) })
            if closed { path.closeSubpath() }
        }
        return Shape(path: path, bounds: path.boundingBoxOfPath)
    }

    private static func color(_ hex: String) -> CGColor {
        let value = Int(hex.dropFirst(), radix: 16) ?? 0
        return CGColor(srgbRed: Double(value >> 16 & 255) / 255, green: Double(value >> 8 & 255) / 255, blue: Double(value & 255) / 255, alpha: 1)
    }
}
