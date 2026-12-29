import Foundation

/// A Canada goose somewhere on campus.
public struct Goose: Sendable, Equatable {
    /// In the order GooseShape has them.
    public enum Pose: Int, Sendable, CaseIterable { case standing, grazing, resting, oneLegged }

    /// Its feet, or where it sits, on the map plane and up.
    public var place: SIMD3<Float>
    /// Radians counterclockwise from east.
    public var heading: Float
    /// Meters from its feet to the top of its head, if it stood up.
    public var size: Float
    public var pose: Pose
}

/// Puts geese on campus, somewhere else every time: one looking out over it from the corner of a
/// roof, and a few flocks on lawns and ponds. One of those on the ground has only one leg.
///
/// They're about twice as big as real ones, and the one on the roof more, to be seen from above.
public enum Geese {
    static let flocks = 9
    /// At most this many of the flocks are on the water.
    static let flocksAfloat = 2
    /// Meters between two flocks, so there's rarely more than one in view.
    static let apart: Float = 130
    /// Meters between two geese in one, middle to middle.
    static let elbowRoom: Float = 2.1
    static let sizes: ClosedRange<Float> = 2.1...2.6, lookoutSize: Float = 3.8
    /// How likely a flock is to have 1 goose, 2 geese, and so on.
    private static let flockSizes = [3, 4, 4, 3, 3, 2, 1, 1]
    private static let onLand: [Goose.Pose] = [.standing, .standing, .grazing, .grazing, .grazing, .resting]

    public static func scattered(over habitat: SceneFile.Habitat, using generator: inout some RandomNumberGenerator) -> [Goose] {
        var geese: [Goose] = []
        var places: [SIMD2<Float>] = [], afloat = 0
        for _ in 0..<flocks * 30 where places.count < flocks {
            // The first is on land, for the goose with one leg to be in.
            let isAfloat = !places.isEmpty && afloat < flocksAfloat && Int.random(in: 0..<5, using: &generator) == 0
            guard let spot = (isAfloat ? habitat.ponds : habitat.lawns).randomElement(using: &generator) else { continue }
            let middle = SIMD2(Float(spot[0]), Float(spot[1]))
            guard places.allSatisfy({ length(middle - $0) >= apart }) else { continue }
            places.append(middle)
            afloat += isAfloat ? 1 : 0
            geese += flock(around: middle, room: Float(spot[2]), afloatAt: isAfloat ? Float(habitat.water) : nil, using: &generator)
        }
        if let unlucky = geese.indices.filter({ geese[$0].place.z == 0 }).randomElement(using: &generator) {
            geese[unlucky].pose = .oneLegged
        }
        if let perch = habitat.perches.randomElement(using: &generator) {
            geese.append(Goose(place: SIMD3(Float(perch[0]), Float(perch[1]), Float(perch[2])), heading: Float(perch[3]), size: lookoutSize, pose: .standing))
        }
        return geese
    }

    private static func flock(around middle: SIMD2<Float>, room: Float, afloatAt water: Float?, using generator: inout some RandomNumberGenerator) -> [Goose] {
        var draw = Int.random(in: 0..<flockSizes.reduce(0, +), using: &generator)
        let count = 1 + (flockSizes.firstIndex { share in
            draw -= share
            return draw < 0
        } ?? 0)
        let reach = max(min(room - 1, 0.6 + 1.6 * Float(count).squareRoot()), 0)
        let way = Float.random(in: 0..<2 * .pi, using: &generator)
        var geese: [Goose] = []
        for _ in 0..<count * 12 where geese.count < count {
            let turn = Float.random(in: 0..<2 * .pi, using: &generator), out = reach * Float.random(in: 0...1, using: &generator).squareRoot()
            let place = middle + SIMD2(cos(turn), sin(turn)) * out
            guard geese.allSatisfy({ length(place - SIMD2($0.place.x, $0.place.y)) >= elbowRoom }) else { continue }
            // They mostly face the same way, and in a bigger flock one always keeps watch.
            let pose = water != nil ? .resting : geese.isEmpty && count > 2 ? .standing : onLand.randomElement(using: &generator) ?? .standing
            let strays: Float = pose == .grazing ? 1.3 : 0.5
            geese.append(Goose(
                place: SIMD3(place.x, place.y, water ?? 0), heading: way + Float.random(in: -strays...strays, using: &generator),
                size: Float.random(in: sizes, using: &generator), pose: pose
            ))
        }
        return geese
    }

    private static func length(_ v: SIMD2<Float>) -> Float { (v * v).sum().squareRoot() }
}
