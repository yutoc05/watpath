#if canImport(Metal)
import Foundation
import simd

/// The geese's meshes, one for each pose, a meter from feet to crown, x forward and y to the left.
/// Round and simple, in the colors of the goose on the app's icon.
enum GooseShape {
    private static let brown = SIMD3<UInt8>(150, 122, 92), wing = SIMD3<UInt8>(112, 88, 66), breast = SIMD3<UInt8>(232, 220, 202)
    private static let white = SIMD3<UInt8>(255, 255, 255), black = SIMD3<UInt8>(34, 32, 31), beak = SIMD3<UInt8>(50, 46, 44)

    /// `runs` are the indices of each pose.
    static func build() -> (vertices: Data, indices: Data, runs: [Range<Int>]) {
        var mesh = Builder()
        let runs = Goose.Pose.allCases.map { pose in
            let start = mesh.indices.count
            add(pose, to: &mesh)
            return start..<mesh.indices.count
        }
        return (mesh.vertices, mesh.indices.withUnsafeBytes { Data($0) }, runs)
    }

    private static func add(_ pose: Goose.Pose, to mesh: inout Builder) {
        // Sitting, or afloat, the body is all the way down.
        let low: Float = pose == .resting ? 0.165 : 0
        // With one leg, it leans over it.
        let lean = simd_quatf(angle: pose == .oneLegged ? -0.12 : 0, axis: [1, 0, 0])
        func placed(_ p: SIMD3<Float>) -> SIMD3<Float> { lean.act(p) - SIMD3(0, 0, low) }

        mesh.blob(detail: 2, color: brown, patches: [([0.96, 0, 0.28], 0.44, breast), ([-0.78, 0, -0.62], 0.55, white)]) { d in
            // Narrower behind, and turned up a little.
            let behind = max(-d.x, 0)
            return placed([-0.02 + 0.32 * d.x, 0.205 * d.y * (1 - 0.35 * behind), 0.36 + 0.215 * d.z * (1 - 0.30 * behind) + 0.07 * behind * behind])
        }
        let raised = simd_quatf(angle: 0.55, axis: [0, 1, 0]), folded = simd_quatf(angle: 0.16, axis: [0, 1, 0])
        mesh.blob(detail: 1, color: black) { d in placed([-0.36, 0, 0.455] + raised.act(d * SIMD3(0.135, 0.075, 0.034))) }
        for side: Float in [-1, 1] {
            mesh.blob(detail: 2, color: wing) { d in
                placed([-0.07, side * 0.150, 0.405] + folded.act(d * SIMD3(0.255, 0.072, 0.125)))
            }
        }

        let neck: [(SIMD3<Float>, Float)], head: SIMD3<Float>, nod: Float
        switch pose {
        case .grazing:
            neck = [([0.15, 0, 0.40], 0.115), ([0.31, 0, 0.45], 0.083), ([0.42, 0, 0.37], 0.071), ([0.47, 0, 0.23], 0.069), ([0.50, 0, 0.13], 0.069)]
            (head, nod) = ([0.515, 0, 0.115], 0.95)
        case .resting:
            neck = [([0.16, 0, 0.42], 0.112), ([0.225, 0, 0.55], 0.083), ([0.235, 0, 0.66], 0.071), ([0.245, 0, 0.75], 0.071)]
            (head, nod) = ([0.265, 0, 0.785], 0.05)
        case .standing, .oneLegged:
            neck = [([0.16, 0, 0.42], 0.112), ([0.225, 0, 0.58], 0.083), ([0.240, 0, 0.74], 0.071), ([0.250, 0, 0.87], 0.071)]
            (head, nod) = ([0.270, 0, 0.900], 0)
        }
        mesh.tube(neck.map { (placed($0), $1) }, color: black)
        let tilt = simd_quatf(angle: nod, axis: [0, 1, 0])
        func onHead(_ p: SIMD3<Float>) -> SIMD3<Float> { placed(head + tilt.act(p)) }
        mesh.blob(detail: 1, color: black) { d in onHead(d * SIMD3(0.118, 0.092, 0.100)) }
        mesh.cone(from: onHead([0.085, 0, -0.012]), to: onHead([0.225, 0, -0.030]), radius: 0.046, color: beak)
        for side: Float in [-1, 1] {
            mesh.blob(detail: 1, color: white) { d in onHead([-0.028, side * 0.056, -0.018] + d * SIMD3(0.050, 0.047, 0.068)) }
            mesh.blob(detail: 0, color: white) { d in onHead([0.066, side * 0.070, 0.030] + d * 0.0175) }
        }

        let legs: [Float] = switch pose {
        case .resting: []
        case .oneLegged: [0.045]
        case .standing, .grazing: [-0.085, 0.085]
        }
        for y in legs {
            mesh.tube([([0, y, 0.20], 0.026), ([0, y, 0.015], 0.022)], color: beak)
            // A webbed foot.
            let heel = SIMD3<Float>(-0.035, y, 0), toes = [SIMD3<Float>(0.115, y - 0.065, 0), [0.150, y, 0], [0.115, y + 0.065, 0]], instep = SIMD3<Float>(0, y, 0.045)
            for (a, b) in zip([heel] + toes, toes + [heel]) { mesh.triangle([a, b, instep], color: beak) }
        }
    }

    /// Collects triangles, in the layout every mesh of the scene has.
    private struct Builder {
        var vertices = Data(), indices: [UInt32] = []

        mutating func vertex(_ p: SIMD3<Float>, _ normal: SIMD3<Float>, _ color: SIMD3<UInt8>) {
            withUnsafeBytes(of: (p.x, p.y, p.z)) { vertices.append(contentsOf: $0) }
            vertices.append(contentsOf: [normal.x, normal.y, normal.z].map { UInt8(bitPattern: Int8($0 * 127)) } + [0])
            vertices.append(contentsOf: [color.x, color.y, color.z, 255])
            withUnsafeBytes(of: (Float(0), Float(0))) { vertices.append(contentsOf: $0) }
            vertices.append(contentsOf: [0, 255, 0, 0])
            indices.append(UInt32(indices.count))
        }

        mutating func triangle(_ corners: [SIMD3<Float>], color: SIMD3<UInt8>) {
            let normal = simd_normalize(simd_cross(corners[1] - corners[0], corners[2] - corners[0]))
            for corner in corners { vertex(corner, normal, color) }
        }

        /// Triangles that share their corners' normals, so they look round.
        private mutating func smooth(_ faces: [([SIMD3<Float>], SIMD3<UInt8>)]) {
            func key(_ p: SIMD3<Float>) -> SIMD3<Int32> { SIMD3<Int32>((p * 20_000).rounded(.toNearestOrEven)) }
            var normals: [SIMD3<Int32>: SIMD3<Float>] = [:]
            for (face, _) in faces {
                let across = simd_cross(face[1] - face[0], face[2] - face[0])
                for corner in face { normals[key(corner), default: .zero] += across }
            }
            for (face, color) in faces {
                for corner in face { vertex(corner, simd_normalize(normals[key(corner)] ?? [0, 0, 1]), color) }
            }
        }

        /// A sphere, with every point of it moved to wherever `shape` says. A patch is another color,
        /// on the points more than so far in some direction from the middle.
        mutating func blob(detail: Int, color: SIMD3<UInt8>, patches: [(toward: SIMD3<Float>, from: Float, color: SIMD3<UInt8>)] = [], shape: (SIMD3<Float>) -> SIMD3<Float>) {
            var rest = TreeShape.icosphere(detail: detail), colored: [([SIMD3<Float>], SIMD3<UInt8>)] = []
            for patch in patches {
                let halves = rest.map { Self.cut($0) { simd_dot($0, patch.toward) - patch.from } }
                colored += halves.flatMap(\.over).map { ($0, patch.color) }
                rest = halves.flatMap(\.under)
            }
            smooth((colored + rest.map { ($0, color) }).map { ($0.0.map(shape), $0.1) })
        }

        /// A triangle on a sphere in two parts, by whether `height` is over 0 there, as triangles.
        private static func cut(_ face: [SIMD3<Float>], height: (SIMD3<Float>) -> Float) -> (over: [[SIMD3<Float>]], under: [[SIMD3<Float>]]) {
            func part(_ sign: Float) -> [[SIMD3<Float>]] {
                var kept: [SIMD3<Float>] = []
                for i in 0..<3 {
                    let a = face[i], b = face[(i + 1) % 3], x = height(a) * sign, y = height(b) * sign
                    if x >= 0 { kept.append(a) }
                    if (x > 0 && y < 0) || (x < 0 && y > 0) { kept.append(simd_normalize(a + (b - a) * (x / (x - y)))) }
                }
                return kept.count < 3 ? [] : (2..<kept.count).map { [kept[0], kept[$0 - 1], kept[$0]] }
            }
            return (part(1), part(-1))
        }

        /// A round tube through some points, each with its radius. Its ends are open: they're inside something.
        mutating func tube(_ path: [(SIMD3<Float>, Float)], color: SIMD3<UInt8>, sides: Int = 8) {
            let rings = path.indices.map { i in
                let along = simd_normalize(path[min(i + 1, path.count - 1)].0 - path[max(i - 1, 0)].0)
                let across = SIMD3<Float>(0, 1, 0), up = simd_cross(along, across)
                return (0..<sides).map { side in
                    let turn = Float(side) / Float(sides) * 2 * .pi
                    return path[i].0 + (across * cos(turn) + up * sin(turn)) * path[i].1
                }
            }
            var faces: [([SIMD3<Float>], SIMD3<UInt8>)] = []
            for (back, front) in zip(rings, rings.dropFirst()) {
                for i in 0..<sides {
                    let j = (i + 1) % sides
                    faces += [([back[i], back[j], front[j]], color), ([back[i], front[j], front[i]], color)]
                }
            }
            smooth(faces)
        }

        mutating func cone(from base: SIMD3<Float>, to tip: SIMD3<Float>, radius: Float, color: SIMD3<UInt8>, sides: Int = 6) {
            let along = simd_normalize(tip - base), across = SIMD3<Float>(0, 1, 0), up = simd_cross(along, across)
            let ring = (0..<sides).map { side in
                let turn = Float(side) / Float(sides) * 2 * .pi
                return base + (across * cos(turn) + up * sin(turn) * 0.8) * radius
            }
            smooth((0..<sides).map { ([ring[$0], ring[($0 + 1) % sides], tip], color) })
        }
    }
}
#endif
