import Foundation

/// The compiled 3D campus (build/CampusBundle/scene.bin, written by tools/compiler/scene.py):
/// a 16-byte header, a JSON directory, then vertex and index buffers ready for the GPU.
public struct SceneFile: Sendable {
    public static let supportedVersion: UInt32 = 1
    /// Bytes per vertex: position, normal, color, uv, params.
    public static let vertexStride = 32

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

    public struct Building: Sendable, Decodable {
        public var code: String
        /// Meters from the ground to the highest roof.
        public var height: Double
    }

    public struct Trees: Sendable, Decodable {
        public var offset: Int
        public var length: Int
        public var count: Int
    }

    public struct Meshes: Sendable, Decodable {
        public var ground: Mesh
        public var outside: Mesh
        public var surroundings: Mesh
        public var inside: Mesh
    }

    private struct Directory: Decodable {
        var meshes: Meshes
        var looks: [Look]
        var buildings: [Building]
        var patch: [[Double]]
        var trees: Trees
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
    /// The edge of the illustrated campus, on the map plane.
    public let patch: [SIMD2<Double>]
    public let trees: Trees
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
        patch = directory.patch.map { SIMD2($0[0], $0[1]) }
        trees = directory.trees
        payload = data.dropFirst(start)
        let spans = [meshes.ground, meshes.outside, meshes.surroundings, meshes.inside].flatMap { [$0.vertices, $0.indices] }
        guard (spans.map { $0.offset + $0.length } + [trees.offset + trees.length]).allSatisfy({ $0 <= payload.count }) else { throw LoadError.truncated }
    }

    public static func load(from directory: URL) throws -> SceneFile {
        try SceneFile(Data(contentsOf: directory.appendingPathComponent("scene.bin"), options: .mappedIfSafe))
    }

    public func bytes(_ span: Span) -> Data {
        payload.dropFirst(span.offset).prefix(span.length)
    }

    public var treeBytes: Data { bytes(Span(offset: trees.offset, length: trees.length)) }

    /// How tall a building stands, for putting its label on its roof.
    public func height(of code: String) -> Double {
        buildings.first { $0.code == code }?.height ?? 0
    }
}
