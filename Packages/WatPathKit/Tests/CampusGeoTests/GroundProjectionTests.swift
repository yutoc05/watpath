import CampusGeo
import Testing

struct GroundProjectionTests {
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
        let ground = GroundProjection(projector)
        let points: [SIMD2<Double>] = [SIMD2(0, 0), SIMD2(120, -40), SIMD2(-300, 250)]
        let screen = try #require(ground.project(line: points).first)
        for (point, projected) in zip(points, screen) {
            let expected = try #require(projector.project(SIMD3(point.x, point.y, 0)))
            #expect(abs(projected.x - expected.x) < 1e-6 && abs(projected.y - expected.y) < 1e-6)
        }
    }

    /// A camera 100 m out at 75° has the ground behind it well within campus.
    private var tilted: PinholeProjector { projector(distance: 100, pitch: 75, heading: 0) }

    @Test func aLineStopsAtTheCameraAndResumesPastIt() {
        let ground = GroundProjection(tilted)
        let cut = ground.project(line: [SIMD2(0, 100), SIMD2(0, -2_000)])
        #expect(cut.count == 1 && cut[0].count == 2)
        let there = ground.project(line: [SIMD2(0, 100), SIMD2(0, -2_000), SIMD2(30, 100)])
        #expect(there.count == 2)
        #expect(ground.project(line: [SIMD2(0, -2_000), SIMD2(30, -2_000)]).isEmpty)
    }
}
