import CampusGeo

/// Finds the building under a tap, now that buildings stand up: a tap on a tower's roof
/// lands on the ground well behind it.
public struct BuildingPicker: Sendable {
    public struct Footprint: Sendable {
        public var code: String
        public var rings: [[SIMD2<Double>]]
        /// Meters.
        public var height: Double

        public init(code: String, rings: [[SIMD2<Double>]], height: Double) {
            self.code = code
            self.rings = rings
            self.height = height
        }
    }

    /// Meters between the levels a tap is checked at.
    private static let step = 1.0
    public var footprints: [Footprint]

    public init(footprints: [Footprint]) {
        self.footprints = footprints
    }

    /// Follows the line of sight down to the ground and returns the first building it
    /// enters. `standing` is how much of their height buildings show, from 0 (cut open) to 1.
    public func building(at screen: SIMD2<Double>, projector: PinholeProjector, standing: Double = 1) -> String? {
        var level = ((footprints.map(\.height).max() ?? 0) * standing / Self.step).rounded(.up) * Self.step
        while level >= 0 {
            if let point = projector.unproject(screen, height: level) {
                let hit = footprints.first { level <= $0.height * standing && PolygonGeometry.contains($0.rings, SIMD2(point.x, point.y)) }
                if let hit { return hit.code }
            }
            level -= Self.step
        }
        return nil
    }
}
