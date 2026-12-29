#if canImport(Metal)
import Foundation
import simd

/// The geese's meshes, one for each pose, a meter from feet to crown, x forward and y to the left.
/// Round and simple, with a Canada goose's markings: a black neck that ends in a clean line above a
/// pale breast, a white strap under the chin, dark eyes, and pale edges on the wings' feathers.
enum GooseShape {
    private static let brown = SIMD3<UInt8>(152, 125, 97), belly = SIMD3<UInt8>(205, 187, 162), breast = SIMD3<UInt8>(226, 212, 191)
    private static let wing = SIMD3<UInt8>(124, 100, 77), edge = SIMD3<UInt8>(171, 147, 119), quill = SIMD3<UInt8>(66, 55, 47)
    private static let white = SIMD3<UInt8>(252, 250, 246), black = SIMD3<UInt8>(47, 44, 44), beak = SIMD3<UInt8>(30, 28, 28), eye = SIMD3<UInt8>(8, 7, 8)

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

        // An egg, fullest at the breast, that narrows and turns up toward the tail.
        mesh.blob(detail: 3, color: brown, patches: [([-0.86, 0, -0.51], 0.62, white), ([0.90, 0, -0.10], 0.55, breast), ([0.10, 0, -0.995], 0.42, belly)]) { d in
            let behind = max(-d.x, 0), slim = 1 - 0.50 * behind * behind
            return placed([-0.03 + (d.x > 0 ? 0.285 : 0.350) * d.x, 0.212 * d.y * slim, 0.365 + 0.212 * d.z * slim + 0.095 * behind * behind])
        }
        // The tail, a short fan.
        let raised = simd_quatf(angle: 0.30, axis: [0, 1, 0])
        mesh.blob(detail: 1, color: black) { d in
            placed([-0.385, 0, 0.462] + raised.act(SIMD3(0.120 * d.x, 0.078 * d.y * (1 - 0.35 * d.x), 0.026 * d.z)))
        }
        // Folded wings, whose rows of feathers have pale edges, and whose tips meet over the tail.
        let back = simd_normalize(SIMD3<Float>(-1, 0, 0.35))
        let feathers: [(SIMD3<Float>, Float, SIMD3<UInt8>)] = [(back, 0.72, quill), (back, 0.65, edge), (back, 0.20, wing), (back, 0.13, edge)]
        for side: Float in [-1, 1] {
            let folded = simd_quatf(angle: 0.10, axis: [0, 1, 0]) * simd_quatf(angle: side * 0.17, axis: [0, 0, 1]) * simd_quatf(angle: side * -0.22, axis: [1, 0, 0])
            mesh.blob(detail: 2, color: wing, patches: feathers) { d in
                let behind = max(-d.x, 0), slim = 1 - 0.72 * behind * behind
                return placed([-0.115, side * 0.134, 0.418] + folded.act([0.285 * d.x, 0.068 * d.y * slim, 0.142 * d.z * slim + 0.030 * behind]))
            }
        }

        // The neck widens into the breast, and is black from the second point up.
        let neck: [(SIMD3<Float>, Float)], head: SIMD3<Float>, nod: Float
        switch pose {
        case .grazing:
            neck = [([0.13, 0, 0.385], 0.155), ([0.255, 0, 0.430], 0.110), ([0.360, 0, 0.405], 0.076), ([0.430, 0, 0.310], 0.064), ([0.462, 0, 0.200], 0.062), ([0.480, 0, 0.120], 0.064)]
            (head, nod) = ([0.497, 0, 0.108], 0.95)
        case .resting:
            neck = [([0.13, 0, 0.400], 0.155), ([0.205, 0, 0.505], 0.110), ([0.218, 0, 0.590], 0.078), ([0.208, 0, 0.670], 0.066), ([0.222, 0, 0.750], 0.066)]
            (head, nod) = ([0.248, 0, 0.785], 0.04)
        case .standing, .oneLegged:
            neck = [([0.13, 0, 0.400], 0.155), ([0.210, 0, 0.520], 0.110), ([0.226, 0, 0.625], 0.076), ([0.212, 0, 0.745], 0.063), ([0.224, 0, 0.850], 0.064)]
            (head, nod) = ([0.250, 0, 0.898], 0)
        }
        mesh.tube(Self.smoothed(neck.map { (placed($0), $1) }), color: black, base: (breast, 4), sides: 12)
        let tilt = simd_quatf(angle: nod, axis: [0, 1, 0])
        func onHead(_ p: SIMD3<Float>) -> SIMD3<Float> { placed(head + tilt.act(p)) }
        let strap: [(SIMD3<Float>, Float, SIMD3<UInt8>)] = [-1, 1].map { (simd_normalize([-0.30, $0 * 0.80, -0.42]), 0.70, white) } + [(simd_normalize([-0.12, 0, -1]), 0.72, white)]
        mesh.blob(detail: 2, color: black, patches: strap) { d in
            // Longer toward the beak, which grows out of it.
            let ahead = max(d.x, 0)
            return onHead([(d.x > 0 ? 0.122 : 0.098) * d.x, 0.086 * d.y * (1 - 0.22 * ahead * ahead), 0.092 * d.z * (1 - 0.20 * ahead * ahead) - 0.010 * ahead])
        }
        mesh.blob(detail: 1, color: beak) { d in
            let out = (d.x + 1) / 2
            return onHead([0.080 + 0.140 * out, 0.047 * d.y * (1 - 0.35 * out), 0.040 * d.z * (1 - 0.40 * out) - 0.016 - 0.014 * out])
        }
        for side: Float in [-1, 1] {
            mesh.blob(detail: 1, color: eye) { d in onHead([0.058, side * 0.0675, 0.022] + d * SIMD3(0.019, 0.0095, 0.021)) }
        }

        let legs: [Float] = switch pose {
        case .resting: []
        case .oneLegged: [0.045]
        case .standing, .grazing: [-0.085, 0.085]
        }
        for y in legs {
            mesh.tube([([0, y, 0.20], 0.034), ([0, y, 0.11], 0.024), ([0, y, 0.015], 0.021)], color: beak)
            // A webbed foot.
            let heel = SIMD3<Float>(-0.035, y, 0), toes = [SIMD3<Float>(0.115, y - 0.065, 0), [0.150, y, 0], [0.115, y + 0.065, 0]], instep = SIMD3<Float>(0, y, 0.045)
            for (a, b) in zip([heel] + toes, toes + [heel]) { mesh.triangle([a, b, instep], color: beak) }
        }
    }

    /// A line through the same points, three more between each two, that bends instead of turning corners.
    private static func smoothed(_ path: [(SIMD3<Float>, Float)]) -> [(SIMD3<Float>, Float)] {
        let points = path.map { SIMD4($0.0, $0.1) }
        let between = (1..<points.count).flatMap { i -> [SIMD4<Float>] in
            let (a, b) = (points[i - 1], points[i]), before = points[max(i - 2, 0)], after = points[min(i + 1, points.count - 1)]
            return (0..<4).map { step in
                let t = Float(step) / 4
                return 0.5 * (2 * a + (b - before) * t + (2 * before - 5 * a + 4 * b - after) * t * t + (3 * a - before - 3 * b + after) * t * t * t)
            }
        }
        return (between + points.suffix(1)).map { (SIMD3($0.x, $0.y, $0.z), $0.w) }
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

        /// A round tube through some points, each with its radius, with another color as far as one of
        /// them if there's a `base`. Its ends are open: they're inside something.
        mutating func tube(_ path: [(SIMD3<Float>, Float)], color: SIMD3<UInt8>, base: (color: SIMD3<UInt8>, points: Int)? = nil, sides: Int = 8) {
            let rings = path.indices.map { i in
                let along = simd_normalize(path[min(i + 1, path.count - 1)].0 - path[max(i - 1, 0)].0)
                let across = SIMD3<Float>(0, 1, 0), up = simd_cross(along, across)
                return (0..<sides).map { side in
                    let turn = Float(side) / Float(sides) * 2 * .pi
                    return path[i].0 + (across * cos(turn) + up * sin(turn)) * path[i].1
                }
            }
            var faces: [([SIMD3<Float>], SIMD3<UInt8>)] = []
            for (row, (back, front)) in zip(rings, rings.dropFirst()).enumerated() {
                let color = base.map { row < $0.points ? $0.color : color } ?? color
                for i in 0..<sides {
                    let j = (i + 1) % sides
                    faces += [([back[i], back[j], front[j]], color), ([back[i], front[j], front[i]], color)]
                }
            }
            smooth(faces)
        }
    }
}
#endif
