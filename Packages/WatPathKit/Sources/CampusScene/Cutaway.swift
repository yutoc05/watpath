/// Which floor of each building is showing, when the map shows the inside.
///
/// A building is cut open just above the floor it shows: the floors above are gone, and the
/// ones below are closed. A level is a position among the building's floors, so 2 is its third
/// one, and 2.5 is halfway through changing to the next.
public struct Cutaway: Sendable, Equatable {
    /// How high above its floor a wall is cut, in meters. The compiler's `WALL`.
    public static let wall = 1.5

    /// Somewhere in a building: on one floor, or on the stairs between two.
    struct Place: Sendable, Equatable {
        var building: Int
        var levels: ClosedRange<Double>
    }

    private let floors: [[Double]]
    private let names: [[String]]
    private let indices: [String: Int]
    /// The level each building starts out at.
    private let usual: [Double]
    /// One for each of the scene's buildings.
    public private(set) var levels: [Double]

    public init(_ scene: SceneFile) {
        self.init(
            codes: scene.buildings.map(\.code), floors: scene.buildings.map { $0.floors.map(\.z) },
            names: scene.buildings.map { $0.floors.map(\.name) }, shown: scene.buildings.map(\.shown)
        )
    }

    /// From the height and name of every building's floors, bottom to top.
    init(codes: [String], floors: [[Double]], names: [[String]], shown: [Int]) {
        self.floors = floors
        self.names = names
        indices = Dictionary(uniqueKeysWithValues: codes.enumerated().map { ($1, $0) })
        usual = shown.map(Double.init)
        levels = usual
    }

    public subscript(building: Int) -> Double {
        get { levels[building] }
        set { levels[building] = min(max(newValue, 0), Double(max(floors[building].count - 1, 0))) }
    }

    /// A building's index, by its code.
    public func index(of code: String) -> Int? {
        indices[code]
    }

    /// The level that shows the floor called `name`, or nil if there's nothing drawn of it.
    public func level(of name: String, in building: Int) -> Double? {
        names[building].firstIndex(of: name).map(Double.init)
    }

    /// Whether what runs from one floor to another shows: a hall or a stair where its building is
    /// cut open to it, and a bridge while there's more of it than not.
    public func shows(from start: (building: String, floor: String), to end: (building: String, floor: String)) -> Bool {
        if start.building == end.building {
            return place(in: start.building, from: start.floor, to: end.floor).map(shows) ?? true
        }
        return presence(joining: [start, end].compactMap { side in
            guard let building = index(of: side.building), let level = level(of: side.floor, in: building) else { return nil }
            return SceneFile.Bridge.End(building: building, floor: Int(level))
        }) > 0.5
    }

    /// The place between two floors, which can be the same one. Nil if there's nothing drawn
    /// of either.
    func place(in code: String, from: String, to: String) -> Place? {
        guard let building = index(of: code), let a = level(of: from, in: building), let b = level(of: to, in: building) else { return nil }
        return Place(building: building, levels: min(a, b)...max(a, b))
    }

    /// Whether the building is cut open where that place can be seen: its own floor, or for
    /// stairs, the floor at either end.
    func shows(_ place: Place) -> Bool {
        place.levels.lowerBound - 0.5 < levels[place.building] && levels[place.building] < place.levels.upperBound + 0.5
    }

    /// The floor that shows, and how far along the change to the one above it is, from 0 to 1.
    public func position(_ building: Int) -> (floor: Int, change: Double) {
        let floor = Int(levels[building].rounded(.down))
        return (floor, levels[building] - Double(floor))
    }

    /// How much of a bridge there is to see, from 0 to 1. One over the floors shown at all its ends
    /// goes with the storeys cut off there, and so does one over a building taken further down than
    /// it starts out, whose floor it would hide.
    func presence(joining ends: [SceneFile.Bridge.End]) -> Double {
        guard !ends.isEmpty else { return 1 }
        let left = { (end: SceneFile.Bridge.End, floor: Double) in min(max(levels[end.building] - floor + 1, 0), 1) }
        let reached = ends.map { left($0, Double($0.floor)) }.max() ?? 1
        let uncovered = ends.map { left($0, min(Double($0.floor), usual[$0.building])) }.min() ?? 1
        return min(reached, uncovered)
    }

    /// How high the floor someone would stand on is, in meters.
    public func ground(_ building: Int) -> Double {
        between(building) { $0 }
    }

    /// How high a building stands, with walls drawn `rise` times their height.
    public func top(_ building: Int, rise: Double = 1) -> Double {
        between(building) { $0 + Self.wall * rise }
    }

    private func between(_ building: Int, _ height: (Double) -> Double) -> Double {
        guard !floors[building].isEmpty else { return 0 }
        let (floor, change) = position(building)
        let low = height(floors[building][floor])
        return change > 0 ? low + (height(floors[building][floor + 1]) - low) * change : low
    }
}
