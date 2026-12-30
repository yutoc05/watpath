import Foundation

/// The compiled 3D campus (build/CampusBundle/scene.bin, written by tools/compiler/scene.py):
/// a 16-byte header, a JSON directory, then vertex and index buffers ready for the GPU.
public struct SceneFile: Sendable {
    public static let supportedVersion: UInt32 = 9
    /// Bytes per vertex: position, normal, color, uv, params.
    public static let vertexStride = 32
    /// Where in a vertex its alpha and its kind are, and the kind of an invisible one that
    /// hides what's under it (scene_mesh.py's `COVER`).
    static let alphaOffset = 19, kindOffset = 31, cover = 3

    public struct Span: Sendable, Decodable {
        public var offset: Int
        public var length: Int
    }

    public struct Mesh: Sendable, Decodable {
        public var vertices: Span
        public var indices: Span
        public var vertexCount: Int
        public var indexCount: Int
    }

    /// A wall or floor finish: which pattern the shader draws, and its colors.
    public struct Look: Sendable, Decodable {
        public var style: Int
        public var window: [Float]
        public var wall: [Float]
        public var trim: [Float]
        public var glass: [Float]
    }

    /// Part of the inside mesh, or of the outside one: a stretch of its indices.
    public struct Run: Sendable, Decodable, Equatable {
        public var start: Int
        public var count: Int
    }

    /// One floor of a building, cut open.
    public struct Floor: Sendable, Decodable {
        public var name: String
        /// Meters above the ground.
        public var z: Double
        /// What there is of it inside, and what closes the building around it where it's cut off.
        public var own: Run
    }

    /// Every stair from one floor up to the next.
    public struct Stairs: Sendable, Decodable {
        /// Index of the lower floor.
        public var from: Int
        public var run: Run

        private enum CodingKeys: String, CodingKey { case from }

        public init(from decoder: any Decoder) throws {
            from = try decoder.container(keyedBy: CodingKeys.self).decode(Int.self, forKey: .from)
            run = try Run(from: decoder)
        }
    }

    public struct Building: Sendable, Decodable {
        public var code: String
        /// Meters from the ground to the highest roof.
        public var height: Double
        /// The same for each of its parts, in the campus bundle's order.
        public var roofs: [Double]
        /// Index of the floor to open on.
        public var shown: Int
        /// All of it from outside.
        public var outside: Run
        /// Bottom to top. Only the ones there's anything to see on.
        public var floors: [Floor]
        public var stairs: [Stairs]
    }

    /// One way across a bridge or tunnel. A two-storey bridge is two.
    public struct Bridge: Sendable, Decodable {
        public struct End: Sendable, Decodable, Equatable {
            /// Index into the scene's buildings, and into that building's floors.
            public var building: Int
            public var floor: Int
        }

        public var id: String
        public var z: Double
        public var ends: [End]
        public var run: Run

        private enum CodingKeys: String, CodingKey { case id, z, ends }

        public init(from decoder: any Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            id = try container.decode(String.self, forKey: .id)
            z = try container.decode(Double.self, forKey: .z)
            ends = try container.decode([End].self, forKey: .ends)
            run = try Run(from: decoder)
        }
    }

    /// A track of the light rail, in the direction its trains run.
    public struct Track: Sendable, Decodable {
        public var name: String
        /// On the map plane, from a train's length before the edge of the map to as far past it.
        public var points: [[Double]]
        /// Meters along it: where it enters and leaves the map, and where the middle of a train stops.
        public var enter: Double
        public var leave: Double
        public var stop: Double
    }

    /// Part of the city around campus, in one of its meshes.
    public struct Block: Sendable, Decodable {
        public var start: Int
        public var count: Int
        /// What it's in, on the map plane: west, south, east, north, and how high.
        public var box: [Double]
    }

    public struct City: Sendable, Decodable {
        public var land: [Block]
        public var neighbors: [Block]
    }

    /// A name written on the ground around campus.
    public struct Name: Sendable, Decodable {
        public enum Kind: String, Sendable, Decodable { case main, street, park, water, stop }

        public var text: String
        public var kind: Kind
        /// A place on the map plane, then the direction it runs in, which is nowhere for one that stays level.
        public var at: [Double]
        /// Meters from the camera at which it shows.
        public var reach: Double
    }

    /// Everywhere a goose could be (scene_geese.py).
    public struct Habitat: Sendable, Decodable {
        /// Corners of roofs: a place on the map plane, how high it is, and which way to look out from
        /// it, in radians counterclockwise from east.
        public var perches: [[Double]]
        /// Places on grass, and on water, each with the meters around it that are clear.
        public var lawns: [[Double]]
        public var ponds: [[Double]]
        /// How high the ponds are, against the ground.
        public var water: Double
    }

    public struct Trees: Sendable, Decodable {
        /// A place, a size, and which kind it is.
        static let stride = 16

        public var offset: Int
        public var length: Int
        /// How many there are of each kind, in the order TreeShape has them. They're stored that way too.
        public var kinds: [Int]
        public var count: Int { kinds.reduce(0, +) }
    }

    public struct Meshes: Sendable, Decodable {
        public var ground: Mesh
        public var outside: Mesh
        public var surroundings: Mesh
        public var inside: Mesh
        /// The city around campus, plain like Apple's map: the ground, then the buildings on it.
        public var land: Mesh
        public var neighbors: Mesh
    }

    private struct Directory: Decodable {
        var meshes: Meshes
        var looks: [Look]
        var buildings: [Building]
        var bridges: [Bridge]
        var patch: [[Double]]
        var trees: Trees
        var geese: Habitat
        var tracks: [Track]
        var highest: Double
        var zone: [Double]
        var names: [Name]
        var city: City
    }

    public enum LoadError: Error, Equatable {
        case notAScene
        case unsupportedVersion(UInt32)
        case truncated
    }

    public let meshes: Meshes
    public let looks: [Look]
    /// In the order vertices refer to them.
    public let buildings: [Building]
    public let bridges: [Bridge]
    /// The edge of the illustrated campus, on the map plane.
    public let patch: [SIMD2<Double>]
    public let trees: Trees
    public let geese: Habitat
    public let tracks: [Track]
    /// Meters to the top of the tallest thing there is, scenery included.
    public let highest: Double
    /// How far `land` goes, on the map plane: west, south, east and north.
    public let zone: SIMD4<Double>
    public let names: [Name]
    /// `land` and `neighbors`, in order.
    public let city: City
    private let payload: Data

    public init(_ data: Data) throws {
        guard data.count >= 16, data.prefix(4) == Data("WPSC".utf8) else { throw LoadError.notAScene }
        let words = data.withUnsafeBytes { bytes in (1..<3).map { bytes.loadUnaligned(fromByteOffset: 4 * $0, as: UInt32.self).littleEndian } }
        guard words[0] == Self.supportedVersion else { throw LoadError.unsupportedVersion(words[0]) }
        let start = 16 + Int(words[1])
        guard data.count >= start else { throw LoadError.truncated }
        let directory = try JSONDecoder().decode(Directory.self, from: data.dropFirst(16).prefix(Int(words[1])))
        meshes = directory.meshes
        looks = directory.looks
        buildings = directory.buildings
        bridges = directory.bridges
        patch = directory.patch.map { SIMD2($0[0], $0[1]) }
        trees = directory.trees
        geese = directory.geese
        tracks = directory.tracks
        highest = directory.highest
        names = directory.names
        city = directory.city
        for (blocks, mesh) in [(city.land, meshes.land), (city.neighbors, meshes.neighbors)] {
            guard blocks.allSatisfy({ $0.box.count == 5 && $0.start >= 0 && $0.count >= 0 && $0.start + $0.count <= mesh.indexCount }) else { throw LoadError.truncated }
        }
        guard geese.perches.allSatisfy({ $0.count == 4 }), (geese.lawns + geese.ponds).allSatisfy({ $0.count == 3 }) else { throw LoadError.truncated }
        guard directory.zone.count == 4, names.allSatisfy({ $0.at.count == 4 }) else { throw LoadError.truncated }
        zone = SIMD4(directory.zone)
        payload = data.dropFirst(start)
        let spans = [meshes.ground, meshes.outside, meshes.surroundings, meshes.inside, meshes.land, meshes.neighbors].flatMap { [$0.vertices, $0.indices] }
        guard (spans.map { $0.offset + $0.length } + [trees.offset + trees.length]).allSatisfy({ $0 <= payload.count }),
              tracks.allSatisfy({ $0.points.count > 1 && $0.points.allSatisfy { $0.count == 2 } }) else { throw LoadError.truncated }
        let inside = buildings.flatMap { $0.floors.map(\.own) + $0.stairs.map(\.run) } + bridges.map(\.run)
        guard trees.kinds.allSatisfy({ $0 >= 0 }), trees.count * Trees.stride == trees.length else { throw LoadError.truncated }
        for (runs, mesh) in [(inside, meshes.inside), (buildings.map(\.outside), meshes.outside)] {
            guard runs.allSatisfy({ $0.start >= 0 && $0.count >= 0 && $0.start + $0.count <= mesh.indexCount }) else { throw LoadError.truncated }
        }
    }

    public static func load(from directory: URL) throws -> SceneFile {
        try SceneFile(Data(contentsOf: directory.appendingPathComponent("scene.bin"), options: .mappedIfSafe))
    }

    public func bytes(_ span: Span) -> Data {
        payload.dropFirst(span.offset).prefix(span.length)
    }

    public var treeBytes: Data { bytes(Span(offset: trees.offset, length: trees.length)) }
}
