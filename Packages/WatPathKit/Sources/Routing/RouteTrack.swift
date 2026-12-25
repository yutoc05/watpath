import CampusGeo
import Foundation

/// A line through space, measured along the ground beneath it.
struct MeasuredLine: Sendable {
    let points: [SIMD3<Double>]
    /// How far along the line each point is.
    let offsets: [Double]

    var length: Double { offsets.last ?? 0 }

    init(_ line: [SIMD3<Double>]) {
        var points: [SIMD3<Double>] = []
        var offsets: [Double] = []
        for point in line where points.last != point {
            offsets.append((offsets.last ?? 0) + (points.last.map { Self.distance($0, point) } ?? 0))
            points.append(point)
        }
        self.init(points: points, offsets: offsets)
    }

    init(points: [SIMD3<Double>], offsets: [Double]) {
        self.points = points
        self.offsets = offsets
    }

    func point(at offset: Double) -> SIMD3<Double> {
        guard let first = points.first, let last = points.last else { return .zero }
        guard offset > 0 else { return first }
        guard offset < length else { return last }
        var low = 0, high = offsets.count - 1
        while high - low > 1 {
            let middle = (low + high) / 2
            if offsets[middle] <= offset { low = middle } else { high = middle }
        }
        let share = (offset - offsets[low]) / (offsets[high] - offsets[low])
        return points[low] + (points[high] - points[low]) * share
    }

    func point(atShare share: Double) -> SIMD3<Double> {
        point(at: share * length)
    }

    /// Across the ground.
    static func distance(_ a: SIMD3<Double>, _ b: SIMD3<Double>) -> Double {
        hypot(b.x - a.x, b.y - a.y)
    }
}

/// Where someone is among a building's floors.
public struct FloorPosition: Sendable, Equatable {
    public var building: String
    /// The floors they're between: the same one twice, except on stairs.
    public var from: String
    public var to: String
    /// How far up or down from one to the other, from 0 to 1.
    public var share: Double

    public init(building: String, from: String, to: String, share: Double = 0) {
        self.building = building
        self.from = from
        self.to = to
        self.share = share
    }
}

/// A route as something to move along: where a distance along it falls, how high, and which
/// way it's heading there. Distances are the route's own true meters. The map plane differs
/// from those by at most about 0.2%, so positions go by share of the way.
public struct RouteTrack: Sendable {
    /// One of the dots that mark the way.
    public struct Dot: Sendable {
        public var distance: Double
        public var point: SIMD3<Double>
        /// The floors of the part of the route it's on, as in `Route.Span`: nil outdoors.
        public var from: WalkGraph.Level?
        public var to: WalkGraph.Level?
    }

    /// Part of the route inside one building, on one floor or one stair.
    private struct Stretch: Sendable {
        var range: ClosedRange<Double>
        var building: String
        var from: String
        var to: String
        var heights: (from: Double, to: Double)
    }

    /// Meters.
    public let length: Double
    private let line: MeasuredLine
    /// The line with its corners rounded, for the camera to follow, in even steps along
    /// the route. It's shorter than the route, since it cuts corners, so it's read by
    /// step and not by length: that way the two can't drift apart along a long route.
    private let cameraPath: [SIMD3<Double>]
    /// Which way the route runs, in even steps along it. Angles carry on past a full turn.
    private let facings: [Double]
    private let stretches: [Stretch]
    /// Where each part of the route ends, and the floors it runs between.
    private let levels: [(end: Double, from: WalkGraph.Level?, to: WalkGraph.Level?)]
    private let outdoorStretches: [ClosedRange<Double>]
    private let places: [(end: Double, place: RoutePlace)]

    public init(route: Route, plane: MapPlane, tuning: NavigationTuning = .standard) {
        func place(_ point: RoutePoint) -> SIMD3<Double> {
            let ground = plane.planar(point.coordinate)
            return SIMD3(ground.x, ground.y, point.height)
        }
        length = route.distance
        places = RoutePlace.along(route, shortest: tuning.shortestPlace)
        line = MeasuredLine(route.points.map(place))
        cameraPath = Self.rounded(line, spacing: tuning.splineSpacing)

        var stretches: [Stretch] = []
        var levels: [(end: Double, from: WalkGraph.Level?, to: WalkGraph.Level?)] = []
        var outdoors: [ClosedRange<Double>] = []
        // Stairs that double back would spin the camera, so for facing they run straight
        // from bottom to top, over the same length of route.
        var straight = (points: [SIMD3<Double>](), offsets: [Double]())
        var walked = 0.0
        for span in route.spans {
            let range = walked...(walked + span.length)
            walked = range.upperBound
            levels.append((walked, span.from, span.to))
            if span.kind == .outdoor {
                if let last = outdoors.last, last.upperBound == range.lowerBound {
                    outdoors[outdoors.count - 1] = last.lowerBound...range.upperBound
                } else {
                    outdoors.append(range)
                }
            }
            if let from = span.from, let to = span.to, from.building == to.building {
                stretches.append(Stretch(
                    range: range, building: from.building, from: from.floor, to: to.floor,
                    heights: (span.points.first?.height ?? 0, span.points.last?.height ?? 0)
                ))
            }
            var measured = MeasuredLine(span.points.map(place))
            if span.kind == .stairs, let first = measured.points.first, let last = measured.points.last {
                measured = MeasuredLine(points: [first, last], offsets: [0, measured.length])
            }
            let scale = measured.length > 0 ? span.length / measured.length : 0
            for (point, offset) in zip(measured.points, measured.offsets) {
                let offset = range.lowerBound + offset * scale
                guard offset > (straight.offsets.last ?? -1) else { continue }
                straight.points.append(point)
                straight.offsets.append(offset)
            }
        }
        self.stretches = stretches
        self.levels = levels
        outdoorStretches = outdoors.filter { $0.upperBound - $0.lowerBound >= tuning.shortestOutdoorStretch }
        facings = Self.facings(along: MeasuredLine(points: straight.points, offsets: straight.offsets), tuning: tuning)
    }

    /// The exact spot on the route.
    public func point(at distance: Double) -> SIMD3<Double> {
        line.point(atShare: share(distance))
    }

    /// Where the camera looks: on the route, or close to it where it rounds a corner.
    public func aim(at distance: Double) -> SIMD3<Double> {
        guard cameraPath.count > 1 else { return point(at: distance) }
        return Self.read(cameraPath, at: share(distance)) { $0 + ($1 - $0) * $2 }
    }

    /// The way the route runs around `distance`, in radians clockwise from north. It
    /// leans on what's ahead, so the camera turns into a corner rather than after it.
    public func facing(at distance: Double) -> Double {
        Self.read(facings, at: share(distance)) { $0 + ($1 - $0) * $2 }
    }

    /// Which floor to look at in each building the route goes through: the one the route is
    /// on where it's nearest to `distance`. So a building ahead shows the floor it's entered
    /// on, and one left behind stays as it was.
    public func floors(at distance: Double) -> [FloorPosition] {
        var nearest: [String: (gap: Double, stretch: Stretch)] = [:]
        for stretch in stretches {
            let gap = max(stretch.range.lowerBound - distance, distance - stretch.range.upperBound, 0)
            if let known = nearest[stretch.building], known.gap <= gap { continue }
            nearest[stretch.building] = (gap, stretch)
        }
        return nearest.values.map { position(on: $0.stretch, at: distance) }
    }

    /// The building and floor there, or whatever is between them. Nil if the route doesn't say.
    public func place(at distance: Double) -> RoutePlace? {
        let place = (places.first { distance < $0.end } ?? places.last)?.place
        // Before the first step and after the last, it's on a floor.
        if case .stairs(let building, let from, let to) = place, distance <= 0 || distance >= length {
            return .floor(.init(building: building, floor: distance <= 0 ? from : to))
        }
        return place
    }

    public func isOutside(at distance: Double) -> Bool {
        outdoorStretches.contains { $0.contains(distance) }
    }

    /// True within `margin` meters of an outdoor stretch, either way along the route.
    public func isNearOutside(at distance: Double, within margin: Double) -> Bool {
        outdoorStretches.contains { $0.lowerBound - margin <= distance && distance <= $0.upperBound + margin }
    }

    /// Evenly spaced points along the route, for its dots.
    public func dots(every spacing: Double) -> [Dot] {
        guard length > 0, spacing > 0 else { return [] }
        var part = 0
        return (0...Int(length / spacing)).map { index in
            let distance = Double(index) * spacing
            while part < levels.count - 1, levels[part].end < distance { part += 1 }
            return Dot(distance: distance, point: point(at: distance), from: levels[part].from, to: levels[part].to)
        }
    }

    private func position(on stretch: Stretch, at distance: Double) -> FloorPosition {
        let climb = stretch.heights.to - stretch.heights.from
        var share = 0.0
        if stretch.from != stretch.to {
            let distance = min(max(distance, stretch.range.lowerBound), stretch.range.upperBound)
            // By height, since a landing is part of the way but no closer to the next floor.
            share = abs(climb) > 0.1 ? (point(at: distance).z - stretch.heights.from) / climb : (distance > stretch.range.lowerBound ? 1 : 0)
        }
        return FloorPosition(building: stretch.building, from: stretch.from, to: stretch.to, share: min(max(share, 0), 1))
    }

    private func share(_ distance: Double) -> Double {
        length > 0 ? min(max(distance / length, 0), 1) : 0
    }

    /// The value a `share` of the way along evenly spaced `values`.
    private static func read<Value>(_ values: [Value], at share: Double, _ mix: (Value, Value, Double) -> Value) -> Value {
        guard values.count > 1 else { return values[0] }
        let position = share * Double(values.count - 1)
        let step = min(Int(position), values.count - 2)
        return mix(values[step], values[step + 1], position - Double(step))
    }

    /// Meters between the spots `facings` are worked out at.
    private static let facingStep = 0.5
    /// A route that gets no farther than this over the camera's window is going round and
    /// round on the spot, as on a tall stair, and has no direction of its own there.
    private static let shortestHeading = 2.0

    private static func facings(along line: MeasuredLine, tuning: NavigationTuning) -> [Double] {
        let path = rounded(line, spacing: tuning.splineSpacing)
        func aim(_ distance: Double) -> SIMD3<Double> {
            guard path.count > 1 else { return line.point(at: distance) }
            return read(path, at: min(max(distance / line.length, 0), 1)) { $0 + ($1 - $0) * $2 }
        }
        func angle(_ from: SIMD3<Double>, _ to: SIMD3<Double>) -> Double { atan2(to.x - from.x, to.y - from.y) }

        let count = max(Int((line.length / facingStep).rounded(.up)), 1)
        // The angle wherever there is one, each within half a turn of the one before.
        var known: [(step: Int, angle: Double)] = []
        for step in 0...count {
            let distance = Double(step) / Double(count) * line.length
            let behind = aim(distance - tuning.lookBehind), ahead = aim(distance + tuning.lookAhead)
            // At the very start and end, the window closes up on one side.
            let window = min(distance + tuning.lookAhead, line.length) - max(distance - tuning.lookBehind, 0)
            guard MeasuredLine.distance(behind, ahead) > min(shortestHeading, window / 2) else { continue }
            let next = angle(behind, ahead), last = known.last?.angle ?? next
            known.append((step, last + HeadingSpring.wrapped(next - last)))
        }
        guard let first = known.first, let last = known.last else {
            guard let start = line.points.first, let end = line.points.last else { return [0] }
            return [angle(start, end)]
        }
        // Steadily from one to the next where there's none.
        var facings = [Double](repeating: first.angle, count: first.step)
        for (a, b) in zip(known, known.dropFirst()) {
            for step in a.step..<b.step {
                facings.append(a.angle + (b.angle - a.angle) * Double(step - a.step) / Double(b.step - a.step))
            }
        }
        return facings + [Double](repeating: last.angle, count: count + 1 - last.step)
    }

    /// A centripetal Catmull-Rom spline through points spaced evenly along `line`. The
    /// spacing makes corners round off within a few meters and leaves straights straight,
    /// and the centripetal form never overshoots or loops at a sharp corner.
    private static func rounded(_ line: MeasuredLine, spacing: Double) -> [SIMD3<Double>] {
        let count = Int((line.length / spacing).rounded())
        guard count >= 2 else { return [] }
        let knots = (0...count).map { line.point(at: Double($0) / Double(count) * line.length) }
        // Mirrored ends, so the spline runs all the way to the first and last points.
        let padded = [knots[0] * 2 - knots[1]] + knots + [knots[count] * 2 - knots[count - 1]]
        var result = [knots[0]]
        for index in 1..<(padded.count - 2) {
            for step in 1...substeps {
                result.append(catmullRom(padded[index - 1], padded[index], padded[index + 1], padded[index + 2], Double(step) / Double(substeps)))
            }
        }
        return result
    }

    private static let substeps = 6

    /// The Barry–Goldman form, `share` of the way from `b` to `c`.
    private static func catmullRom(_ a: SIMD3<Double>, _ b: SIMD3<Double>, _ c: SIMD3<Double>, _ d: SIMD3<Double>, _ share: Double) -> SIMD3<Double> {
        func gap(_ p: SIMD3<Double>, _ q: SIMD3<Double>) -> Double {
            max((((q - p) * (q - p)).sum()).squareRoot().squareRoot(), 1e-6)
        }
        let t0 = 0.0, t1 = t0 + gap(a, b), t2 = t1 + gap(b, c), t3 = t2 + gap(c, d)
        let t = t1 + share * (t2 - t1)
        func mix(_ p: SIMD3<Double>, _ q: SIMD3<Double>, _ from: Double, _ to: Double) -> SIMD3<Double> {
            p * ((to - t) / (to - from)) + q * ((t - from) / (to - from))
        }
        let a1 = mix(a, b, t0, t1), a2 = mix(b, c, t1, t2), a3 = mix(c, d, t2, t3)
        return mix(mix(a1, a2, t0, t2), mix(a2, a3, t1, t3), t1, t2)
    }
}
