import CampusGeo

/// Finds the building under a tap, now that buildings stand up: a tap on a tower's roof
/// lands on the ground well behind it.
public struct BuildingPicker: Sendable {
    /// One building, or one of those that make up a place, which may stand at different heights.
    public struct Footprint: Sendable {
        public var code: String
        /// Which of the building's parts it is.
        public var part: Int
        public var rings: [[SIMD2<Double>]]

        public init(code: String, part: Int = 0, rings: [[SIMD2<Double>]]) {
            self.code = code
            self.part = part
            self.rings = rings
        }
    }

    /// Meters between the levels a tap is checked at.
    private static let step = 1.0
    public var footprints: [Footprint]

    public init(footprints: [Footprint]) {
        self.footprints = footprints
    }

    /// Follows the line of sight down and returns the first building it enters. `height` gives
    /// how high each one stands now, in meters: lower when it's cut open, and below the
    /// ground when that's at its basement.
    public func building(at screen: SIMD2<Double>, projector: PinholeProjector, height: (Footprint) -> Double) -> Footprint? {
        let heights = footprints.map(height)
        guard let top = heights.max(), let bottom = heights.min() else { return nil }
        var level = max(top, 0)
        while level > min(bottom, 0) - Self.step {
            if let point = projector.unproject(screen, height: level) {
                let hit = footprints.indices.first { level <= heights[$0] && PolygonGeometry.contains(footprints[$0].rings, SIMD2(point.x, point.y)) }
                if let hit { return footprints[hit] }
            }
            level -= Self.step
        }
        return nil
    }
}
