import CampusGeo
import Testing

struct LineProjectionTests {
    private let plane = MapPlane(origin: GeoCoordinate(latitude: 43.472, longitude: -80.544))

    private func projector(distance: Double = 500, pitch: Double = 0, heading: Double = 30) -> PinholeProjector {
        PinholeProjector(
            state: MapCameraState(center: GeoCoordinate(latitude: 43.472, longitude: -80.544), distance: distance, heading: heading, pitch: pitch),
            plane: plane,
            model: .measured,
            viewportSize: SIMD2(390, 844),
            anchor: SIMD2(0, 20)
        )
    }

    @Test func agreesWithThePinholeProjector() throws {
        let projector = projector(pitch: 60)
        let lines = LineProjection(projector)
        let points: [SIMD3<Double>] = [SIMD3(0, 0, 0), SIMD3(120, -40, 8), SIMD3(-300, 250, -4)]
        let screen = try #require(lines.project(line: points).first)
        for (point, projected) in zip(points, screen) {
            let expected = try #require(projector.project(point))
            #expect(abs(projected.x - expected.x) < 1e-6 && abs(projected.y - expected.y) < 1e-6)
        }
    }

    /// A camera 100 m out at 75° has the ground behind it well within campus.
    private var tilted: PinholeProjector { projector(distance: 100, pitch: 75, heading: 0) }

    @Test func aLineStopsAtTheCameraAndResumesPastIt() {
        let lines = LineProjection(tilted)
        let cut = lines.project(line: [SIMD3(0, 100, 0), SIMD3(0, -2_000, 0)])
        #expect(cut.count == 1 && cut[0].count == 2)
        let there = lines.project(line: [SIMD3(0, 100, 0), SIMD3(0, -2_000, 0), SIMD3(30, 100, 0)])
        #expect(there.count == 2)
        #expect(lines.project(line: [SIMD3(0, -2_000, 0), SIMD3(30, -2_000, 0)]).isEmpty)
    }
}
