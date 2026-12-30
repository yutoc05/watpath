import CampusGeo
import Testing

@testable import CampusScene

private let center = GeoCoordinate(latitude: 43.472, longitude: -80.544)

/// Looks at `spot`, in meters from the campus's middle.
func projector(distance: Double = 600, heading: Double = 0, pitch: Double = 0, anchor: SIMD2<Double> = .zero, over spot: SIMD2<Double> = .zero) -> PinholeProjector {
    PinholeProjector(
        state: MapCameraState(center: MapPlane(origin: center).coordinate(fromPlanar: spot), distance: distance, heading: heading, pitch: pitch),
        plane: MapPlane(origin: center),
        model: .measured,
        viewportSize: SIMD2(390, 844),
        anchor: anchor
    )
}

struct SceneCameraTests {
    /// What Metal draws has to land where the overlay puts its labels, to a fraction of a point.
    @Test(arguments: [(600.0, 0.0, 0.0), (130, 215, 70), (2_400, 40, 30)])
    func agreesWithThePinholeProjector(distance: Double, heading: Double, pitch: Double) throws {
        let projector = projector(distance: distance, heading: heading, pitch: pitch, anchor: SIMD2(0, -30)), camera = SceneCamera(projector)
        for point in [SIMD3(0.0, 0, 0), SIMD3(12, -8, 0), SIMD3(-15, 10, 20), SIMD3(5, 14, 6)] {
            let expected = try #require(projector.project(point)), clip = camera.clip(point)
            let x = (Double(clip.x / clip.w) + 1) / 2 * 390, y = (1 - Double(clip.y / clip.w)) / 2 * 844
            #expect(abs(x - expected.x) < 0.1 && abs(y - expected.y) < 0.1)
            #expect((0...1).contains(clip.z / clip.w))
        }
    }

    @Test func wallsSinkAsTheCameraTilts() {
        #expect(SceneCamera(projector(pitch: 70)).wallScale < SceneCamera(projector(pitch: 0)).wallScale)
    }

    /// Only what's sure to be out of the picture is left out of it.
    @Test func whatsOutOfThePictureIsntDrawn() {
        let camera = SceneCamera(projector(distance: 200, pitch: 60))
        func canSee(_ x: ClosedRange<Float>, _ y: ClosedRange<Float>) -> Bool {
            camera.canSee(Box(around: [SIMD3(x.lowerBound, y.lowerBound, 0), SIMD3(x.upperBound, y.upperBound, 20)], margin: 0))
        }
        #expect(canSee(-10...10, -10...10))
        #expect(canSee(-900...900, -900...900), "the camera is inside it, and so is no corner")
        #expect(canSee(-10...10, 200...220), "far off, but ahead")
        #expect(!canSee(400...420, -10...10))
        #expect(!canSee(-420...(-400), -10...10))
        #expect(!canSee(-10...10, -500...(-480)), "behind the camera")
        #expect(!camera.canSee(Box()))
    }
}

struct BuildingPickerTests {
    private static func square(_ x: Double, _ y: Double, _ size: Double) -> [[SIMD2<Double>]] {
        [[SIMD2(x, y), SIMD2(x + size, y), SIMD2(x + size, y + size), SIMD2(x, y + size), SIMD2(x, y)]]
    }
    private let picker = BuildingPicker(footprints: [
        .init(code: "tower", part: 1, rings: square(-10, -10, 20)),
        .init(code: "behind", rings: square(-10, 20, 20)),
    ])

    private let standing = { (footprint: BuildingPicker.Footprint) in footprint.code == "tower" ? 40.0 : 5 }

    @Test func aTapOnARoofPicksTheBuildingItBelongsTo() throws {
        let tilted = projector(pitch: 60), roof = try #require(tilted.project(SIMD3(0, 0, 40)))
        let hit = picker.building(at: roof, projector: tilted, height: standing)
        #expect(hit?.code == "tower" && hit?.part == 1)
    }

    @Test func cutOpenATapGoesByTheFloorShowing() throws {
        let tilted = projector(pitch: 60)
        let roof = try #require(tilted.project(SIMD3(0, 0, 40))), floor = try #require(tilted.project(SIMD3(0, 0, 0)))
        #expect(picker.building(at: roof, projector: tilted) { _ in 0 }?.code != "tower")
        #expect(picker.building(at: floor, projector: tilted) { _ in 0 }?.code == "tower")
        // A basement is below the ground, and can still be tapped.
        let basement = try #require(tilted.project(SIMD3(0, 0, -4)))
        #expect(picker.building(at: basement, projector: tilted) { $0.code == "tower" ? -4 : 5 }?.code == "tower")
    }

    @Test func aLowHallBesideATowerIsAsHighAsItIs() throws {
        let place = BuildingPicker(footprints: [
            .init(code: "V", part: 0, rings: Self.square(-10, -10, 20)),
            .init(code: "V", part: 1, rings: Self.square(-10, 20, 20)),
        ])
        // Past the low hall's roof, where only a hall as high as the tower would be in the way.
        let tilted = projector(pitch: 60), over = try #require(tilted.project(SIMD3(0, 0, 40)))
        #expect(place.building(at: over, projector: tilted) { $0.part == 1 ? 40 : 5 }?.part != 0)
        #expect(place.building(at: over, projector: tilted) { _ in 40 }?.part == 0)
    }

    @Test func aTapOnOpenGroundPicksNothing() throws {
        let flat = projector(), lawn = try #require(flat.project(SIMD3(60, 0, 0)))
        #expect(picker.building(at: lawn, projector: flat, height: standing) == nil)
    }

    @Test func aBuildingHidesWhatsBehindItAndNotItsOwnFront() {
        let south = SIMD3(0.0, -200, 150), overhead = SIMD3(0.0, 0, 300)
        let front = SIMD2(0.0, -10.5), back = SIMD2(0.0, 10.5)
        #expect(!picker.hides(front, from: south, height: standing))
        #expect(picker.hides(back, from: south, height: standing))
        #expect(!picker.hides(back, from: overhead, height: standing), "the wall it's in leans over it a little")
        // Cut open at the ground floor, the tower is low enough to look over.
        #expect(!picker.hides(back, from: south) { _ in 3 })
        #expect(!picker.hides(SIMD2(60, 0), from: south, height: standing), "out in the open")
    }

    @Test func aDoorOpensOntoTheNearestOpenGround() throws {
        let onTheWall = try #require(picker.openGround(by: SIMD2(0, -10)))
        #expect(abs(onTheWall.x) < 0.2 && onTheWall.y < -10.4)
        let underAnOverhang = try #require(picker.openGround(by: SIMD2(-7, 0)))
        #expect(underAnOverhang.x < -10)
        #expect(picker.openGround(by: SIMD2(0, 0)) != nil)
        #expect(BuildingPicker(footprints: [.init(code: "X", rings: Self.square(-50, -50, 100))]).openGround(by: .zero) == nil)
    }
}
