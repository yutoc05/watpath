import CampusGeo
import Foundation

/// The walking graph (build/CampusBundle/graph.json, built by tools/compiler/graph.py):
/// every floor's halls and the stairs between them indoors, and OSM's footpaths outdoors,
/// joined at doors.
public struct WalkGraph: Sendable, Decodable {
    public static let supportedSchemaVersion = 11

    public enum LoadError: Error, Equatable {
        case unsupportedSchema(Int)
    }

    /// One floor of one building.
    public struct Level: Sendable, Hashable, Decodable {
        public var building: String
        /// Its short name, like "2" or "B".
        public var floor: String

        public init(building: String, floor: String) {
            self.building = building
            self.floor = floor
        }
    }

    public struct Node: Sendable, Equatable {
        public var place: RoutePoint
        /// Nil outdoors, and in the middle of a bridge.
        public var level: Level?

        public init(_ coordinate: GeoCoordinate, height: Double = 0, level: Level? = nil) {
            place = RoutePoint(coordinate, height: height)
            self.level = level
        }
    }

    public struct Edge: Sendable, Decodable {
        public enum Kind: String, Sendable, Decodable {
            /// A hallway.
            case corridor
            /// From one floor to the next.
            case stairs
            /// From a corridor to a door: there's no line, only that the door is there.
            case door
            case bridge, tunnel
            /// Where a corridor passes into the next building. It has no length.
            case link
            case outdoor

            public var isInside: Bool { self != .outdoor }
        }

        public var a: Int
        public var b: Int
        public var kind: Kind
        /// True meters across the ground.
        public var length: Double
        /// Bends between `a` and `b`.
        public var points: [RoutePoint]
        /// How many storeys it climbs, for stairs.
        public var storeys: Double
        /// Walkable only from `a` to `b`.
        public var isOneWay: Bool

        private enum CodingKeys: String, CodingKey {
            case a, b, kind, length, points, storeys, oneWay
        }

        public init(a: Int, b: Int, kind: Kind, length: Double, points: [RoutePoint] = [], storeys: Double = 0, isOneWay: Bool = false) {
            self.a = a
            self.b = b
            self.kind = kind
            self.length = length
            self.points = points
            self.storeys = storeys
            self.isOneWay = isOneWay
        }

        public init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            a = try container.decode(Int.self, forKey: .a)
            b = try container.decode(Int.self, forKey: .b)
            kind = try container.decode(Kind.self, forKey: .kind)
            length = try container.decode(Double.self, forKey: .length)
            points = try container.decodeIfPresent([[Double]].self, forKey: .points)?.map(RoutePoint.init(numbers:)) ?? []
            storeys = try container.decodeIfPresent(Double.self, forKey: .storeys) ?? 0
            isOneWay = try container.decodeIfPresent(Bool.self, forKey: .oneWay) ?? false
        }
    }

    /// How routes reach a building.
    public struct Building: Sendable, Decodable, Equatable {
        /// With lines: the point on them nearest the building's middle. Without: its
        /// doors, and the ends of any lines that reach it.
        public var anchors: [Int]
        public var hasLines: Bool

        public init(anchors: [Int], hasLines: Bool) {
            self.anchors = anchors
            self.hasLines = hasLines
        }
    }

    /// One edge leaving a node.
    struct Step: Sendable {
        var edge: Int
        var to: Int
        var isForward: Bool
    }

    public var nodes: [Node]
    public var edges: [Edge]
    public var doors: [String: Int]
    public var buildings: [String: Building]
    /// The edges leaving each node.
    let steps: [[Step]]

    private enum CodingKeys: String, CodingKey {
        case schemaVersion, levels, nodes, edges, doors, buildings
    }

    public init(nodes: [Node], edges: [Edge], doors: [String: Int] = [:], buildings: [String: Building] = [:]) {
        self.nodes = nodes
        self.edges = edges
        self.doors = doors
        self.buildings = buildings
        steps = Self.steps(nodeCount: nodes.count, edges: edges)
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let schema = try container.decode(Int.self, forKey: .schemaVersion)
        guard schema == Self.supportedSchemaVersion else { throw LoadError.unsupportedSchema(schema) }
        let levels = try container.decode([Level].self, forKey: .levels)
        let nodes = try container.decode([[Double]].self, forKey: .nodes).map { numbers in
            // [longitude, latitude, height, index into the levels or -1]
            let place = RoutePoint(numbers: numbers), level = Int(numbers[3])
            return Node(place.coordinate, height: place.height, level: levels.indices.contains(level) ? levels[level] : nil)
        }
        try self.init(
            nodes: nodes,
            edges: container.decode([Edge].self, forKey: .edges),
            doors: container.decode([String: Int].self, forKey: .doors),
            buildings: container.decode([String: Building].self, forKey: .buildings)
        )
    }

    public static func load(from directory: URL) throws -> WalkGraph {
        try JSONDecoder().decode(WalkGraph.self, from: Data(contentsOf: directory.appendingPathComponent("graph.json")))
    }

    private static func steps(nodeCount: Int, edges: [Edge]) -> [[Step]] {
        var steps = [[Step]](repeating: [], count: nodeCount)
        for (index, edge) in edges.enumerated() {
            steps[edge.a].append(Step(edge: index, to: edge.b, isForward: true))
            if !edge.isOneWay {
                steps[edge.b].append(Step(edge: index, to: edge.a, isForward: false))
            }
        }
        return steps
    }

    /// The edge's whole line, from `a` to `b`.
    func line(of edge: Edge) -> [RoutePoint] {
        [nodes[edge.a].place] + edge.points + [nodes[edge.b].place]
    }
}

/// A place on a route: where it is on the map, and how high.
public struct RoutePoint: Sendable, Equatable {
    public var coordinate: GeoCoordinate
    /// Meters above the ground.
    public var height: Double

    public init(_ coordinate: GeoCoordinate, height: Double = 0) {
        self.coordinate = coordinate
        self.height = height
    }

    /// From the bundle's order: longitude, latitude, height.
    init(numbers: [Double]) {
        self.init(GeoCoordinate(latitude: numbers[1], longitude: numbers[0]), height: numbers.count > 2 ? numbers[2] : 0)
    }
}
