import CampusGeo
import Foundation

/// Finds the building under a tap, now that buildings stand up: a tap on a tower's roof
/// lands on the ground well behind it. It also tells what they hide from the camera.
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
    /// A building this close in front of a spot, or standing this little above the line of sight,
    /// doesn't hide it, in meters: from overhead a wall leans over its own doors.
    private static let nearby = 4.0, slightly = 3.0
    public let footprints: [Footprint]
    private let boxes: [(low: SIMD2<Double>, high: SIMD2<Double>)]

    public init(footprints: [Footprint]) {
        self.footprints = footprints
        boxes = footprints.map { footprint in
            let points = footprint.rings.first ?? []
            return (
                points.reduce(SIMD2(repeating: .infinity)) { pointwiseMin($0, $1) },
                points.reduce(SIMD2(repeating: -.infinity)) { pointwiseMax($0, $1) }
            )
        }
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

    /// Whether a building stands between the camera's `eye` and a spot on the ground.
    public func hides(_ spot: SIMD2<Double>, from eye: SIMD3<Double>, height: (Footprint) -> Double) -> Bool {
        guard eye.z > 0 else { return false }
        let away = SIMD2(eye.x, eye.y) - spot
        let length = (away * away).sum().squareRoot()
        guard length > Self.nearby else { return false }
        let start = spot + away * (Self.nearby / length)
        return footprints.indices.contains { index in
            // As far as this building could be in the way: beyond that, the line of sight is above it.
            let share = min((height(footprints[index]) - Self.slightly) / eye.z, 1)
            guard share * length > Self.nearby else { return false }
            let end = spot + away * share
            let low = pointwiseMin(start, end), high = pointwiseMax(start, end), box = boxes[index]
            guard low.x <= box.high.x, low.y <= box.high.y, high.x >= box.low.x, high.y >= box.low.y else { return false }
            return PolygonGeometry.meets(footprints[index].rings, from: start, to: end)
        }
    }

    /// The nearest open ground to a door, which may be mapped on its wall or back under an
    /// overhang. Nil if there's none within a few meters.
    public func openGround(by door: SIMD2<Double>) -> SIMD2<Double>? {
        for radius in [0.6, 1.2, 2, 3, 4.5, 6, 8, 11] {
            let free = (0..<24).map { SIMD2(cos(Double($0) * .pi / 12), sin(Double($0) * .pi / 12)) }
                .filter { way in !footprints.contains { PolygonGeometry.contains($0.rings, door + way * radius) } }
            guard !free.isEmpty else { continue }
            // Straight out, which is the middle of the ways that are free.
            let middle = free.reduce(.zero, +)
            return door + (free.max { ($0 * middle).sum() < ($1 * middle).sum() } ?? free[0]) * radius
        }
        return nil
    }
}
