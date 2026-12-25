import Foundation

/// The ground around campus (build/CampusBundle/land.json, written by tools/compiler/scene_beyond.py),
/// which the app draws in place of Apple's.
///
/// Points are flat lists of x and y, counted east and south from the north-west corner, `unit` to a map tile.
public struct Land: Sendable, Decodable {
    public struct Area: Sendable, Decodable {
        public var color: String
        /// Each a ring, then its holes.
        public var polygons: [[[Int32]]]
    }

    public struct Streets: Sendable, Decodable {
        /// Meters across.
        public var width: Double
        public var color: String
        public var edge: String
        public var lines: [[Int32]]
    }

    /// The map tiles it covers, the last ones included, and their zoom level.
    public var zoom: Int
    public var west: Int
    public var north: Int
    public var east: Int
    public var south: Int
    public var unit: Int
    public var land: String
    public var areas: [Area]
    /// In the order they're drawn: each group's edges go under all of its streets.
    public var streets: [[Streets]]

    public static func load(from directory: URL) throws -> Land {
        try JSONDecoder().decode(Land.self, from: Data(contentsOf: directory.appendingPathComponent("land.json")))
    }
}
