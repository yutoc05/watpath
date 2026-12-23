/// Which floor of each building is showing, when the map shows the inside.
///
/// A building is cut open just above the floor it shows: the floors above are gone, and the
/// ones below are closed. A level is a position among the building's floors, so 2 is its third
/// one, and 2.5 is halfway through changing to the next.
public struct Cutaway: Sendable, Equatable {
    /// How high above its floor a wall is cut, in meters. The compiler's `WALL`.
    public static let wall = 1.5

    /// Somewhere in a building: on one floor, or on the stairs between two.
    public struct Place: Sendable, Equatable {
        var building: Int
        var levels: ClosedRange<Double>
    }

    private let floors: [[Double]]
    private let names: [[String]]
    private let indices: [String: Int]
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
        levels = shown.map(Double.init)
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

    /// The place between two floors, which can be the same one. Nil if there's nothing drawn
    /// of either.
    public func place(in code: String, from: String, to: String) -> Place? {
        guard let building = index(of: code), let a = level(of: from, in: building), let b = level(of: to, in: building) else { return nil }
        return Place(building: building, levels: min(a, b)...max(a, b))
    }

    /// Whether the building is cut open where that place can be seen: its own floor, or for
    /// stairs, the floor at either end.
    public func shows(_ place: Place) -> Bool {
        place.levels.lowerBound - 0.5 < levels[place.building] && levels[place.building] < place.levels.upperBound + 0.5
    }

    /// The floor that shows, and how far along the change to the one above it is, from 0 to 1.
    public func position(_ building: Int) -> (floor: Int, change: Double) {
        let floor = Int(levels[building].rounded(.down))
        return (floor, levels[building] - Double(floor))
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
