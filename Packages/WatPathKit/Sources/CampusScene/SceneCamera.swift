import CampusGeo

/// `PinholeProjector` as a matrix, so what the GPU draws and what the app places over it
/// come from the same measured camera (ADR-001).
public struct SceneCamera: Sendable, Equatable {
    /// Columns of the matrix from the map plane to clip space, for depth from 0 to 1.
    public var columns: [SIMD4<Float>]
    public var eye: SIMD3<Float>
    /// How tall to draw the walls inside, against their modeled height. Seen from the side,
    /// a full wall hides the corridor behind it, so walls sink as the camera tilts.
    public var wallScale: Float

    public init(_ projector: PinholeProjector) {
        let pose = projector.pose, size = projector.viewportSize
        // Everything of interest is on or near the ground, so depth is spent between the
        // camera and well past the far side of campus.
        let near = max(pose.eye.z * 0.08, 0.5), far = pose.eye.z * 6 + 6_000
        let x = pose.right * (pose.focalLength / (size.x / 2))
        let y = pose.up * (pose.focalLength / (size.y / 2))
        let w = pose.forward
        let depth = far / (far - near)
        let rows = [
            SIMD4(x.x, x.y, x.z, -dot(x, pose.eye)),
            SIMD4(y.x, y.y, y.z, -dot(y, pose.eye)),
            SIMD4(w.x, w.y, w.z, -dot(w, pose.eye)) * depth - SIMD4(0, 0, 0, near * depth),
            SIMD4(w.x, w.y, w.z, -dot(w, pose.eye)),
        ]
        columns = (0..<4).map { c in SIMD4(Float(rows[0][c]), Float(rows[1][c]), Float(rows[2][c]), Float(rows[3][c])) }
        let down = -pose.forward.z
        wallScale = Float(0.55 + 0.75 * max(0, min(1, (down - 0.34) / 0.6)))
        eye = SIMD3(Float(pose.eye.x), Float(pose.eye.y), Float(pose.eye.z))
    }

    /// Where a point lands in clip space, as the shader works it out.
    public func clip(_ p: SIMD3<Double>) -> SIMD4<Float> {
        columns[0] * Float(p.x) + columns[1] * Float(p.y) + columns[2] * Float(p.z) + columns[3]
    }

    /// False only if all of the box is out of the picture.
    func canSee(_ box: Box) -> Bool {
        guard !box.isEmpty else { return false }
        let corners = (0..<8).map { i in
            clip(SIMD3(Double(i & 1 == 0 ? box.low.x : box.high.x), Double(i & 2 == 0 ? box.low.y : box.high.y), Double(i & 4 == 0 ? box.low.z : box.high.z)))
        }
        return !(corners.allSatisfy { $0.x < -$0.w } || corners.allSatisfy { $0.x > $0.w }
            || corners.allSatisfy { $0.y < -$0.w } || corners.allSatisfy { $0.y > $0.w } || corners.allSatisfy { $0.w <= 0 })
    }
}

private func dot(_ a: SIMD3<Double>, _ b: SIMD3<Double>) -> Double { (a * b).sum() }

/// A box lined up with the map plane.
struct Box: Equatable {
    var low = SIMD3<Float>(repeating: .infinity)
    var high = SIMD3<Float>(repeating: -.infinity)

    init() {}

    init(around points: [SIMD3<Float>], margin: Float) {
        points.forEach { include($0) }
        low -= margin
        high += margin
    }

    var isEmpty: Bool { low.x > high.x }

    mutating func include(_ point: SIMD3<Float>) {
        low = pointwiseMin(low, point)
        high = pointwiseMax(high, point)
    }

    func touches(_ other: Box) -> Bool {
        all(low .<= other.high) && all(other.low .<= high)
    }
}
