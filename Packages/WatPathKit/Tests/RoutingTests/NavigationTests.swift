import CampusGeo
import CampusModel
import Foundation
import Testing

@testable import Routing

private let origin = GeoCoordinate(latitude: 43.47, longitude: -80.54)
private let plane = MapPlane(origin: origin)

private func distance(_ a: SIMD2<Double>, _ b: SIMD2<Double>) -> Double {
    ((b - a) * (b - a)).sum().squareRoot()
}

/// Two corridors in A, joined by a stair from floor 1 to 2 that turns back on itself: 6 m
/// north and up, across, then 6 m south and up again.
private let upstairs: Route = {
    func span(_ kind: WalkGraph.Edge.Kind, _ points: [SIMD3<Double>], _ from: String, _ to: String) -> Route.Span {
        let length = zip(points, points.dropFirst()).reduce(0) { $0 + MeasuredLine.distance($1.0, $1.1) }
        return Route.Span(
            kind: kind, points: points.map { RoutePoint(plane.coordinate(fromPlanar: SIMD2($0.x, $0.y)), height: $0.z) },
            from: .init(building: "A", floor: from), to: .init(building: "A", floor: to), length: length, seconds: length
        )
    }
    let spans = [
        span(.corridor, [[0, 0, 0], [0, 50, 0]], "1", "1"),
        span(.stairs, [[0, 50, 0], [0, 56, 2], [2, 56, 2], [2, 50, 4]], "1", "2"),
        span(.corridor, [[2, 50, 4], [52, 50, 4]], "2", "2"),
    ]
    let total = spans.reduce(0) { $0 + $1.length }
    return Route(spans: spans, distance: total, insideLength: total, outsideLength: 0, seconds: total, storeys: 1, buildings: ["A"], edges: [])
}()

/// A route through plane points, with each stretch its own kind.
private func route(_ stretches: [(WalkGraph.Edge.Kind, [SIMD2<Double>])]) -> Route {
    let spans = stretches.map { kind, points -> Route.Span in
        let length = zip(points, points.dropFirst()).reduce(0) { $0 + distance($1.0, $1.1) }
        return Route.Span(kind: kind, points: points.map { RoutePoint(plane.coordinate(fromPlanar: $0)) }, length: length, seconds: length / 1.3)
    }
    let total = spans.reduce(0) { $0 + $1.length }
    let outside = spans.filter { $0.kind == .outdoor }.reduce(0) { $0 + $1.length }
    return Route(spans: spans, distance: total, insideLength: total - outside, outsideLength: outside, seconds: total / 1.3, storeys: 0, buildings: [], edges: [])
}

/// 100 m north, then 100 m east: a square corner at (0, 100).
private let corner = route([(.corridor, [[0, 0], [0, 100], [100, 100]])])

struct RouteTimeTests {
    @Test func timeLeftRunsDownEvenlyOnAPlainWalk() {
        let walk = route([(.corridor, [[0, 0], [0, 130]])])
        #expect(abs(walk.secondsRemaining(at: 0) - 100) < 1e-6)
        #expect(abs(walk.secondsRemaining(at: 65) - 50) < 1e-6)
        #expect(walk.secondsRemaining(at: 130) == 0)
        #expect(walk.secondsRemaining(at: 500) == 0)
    }

    @Test func stairsComeOffAtTheStretchThatHasThem() {
        var walk = route([(.corridor, [[0, 0], [0, 13]]), (.bridge, [[0, 13], [0, 26]]), (.corridor, [[0, 26], [0, 39]])])
        walk.spans[1].seconds += 30  // two storeys, on the bridge
        walk.seconds += 30
        #expect(abs(walk.secondsRemaining(at: 13) - 50) < 1e-6)
        #expect(abs(walk.secondsRemaining(at: 26) - 10) < 1e-6)
    }

    @Test func aZeroLengthSpanStillCounts() {
        var walk = route([(.corridor, [[0, 0], [0, 13]]), (.corridor, [[0, 13], [0, 26]])])
        walk.spans.insert(.init(kind: .link, points: [], length: 0, seconds: 15), at: 1)
        walk.seconds += 15
        #expect(abs(walk.secondsRemaining(at: 6.5) - 30) < 1e-6)
        #expect(abs(walk.secondsRemaining(at: 19.5) - 5) < 1e-6)
    }
}

/// Where each stretch of a route is said to be. Every `stretch` is 10 m unless it says otherwise.
struct RoutePlaceTests {
    private func stretch(_ kind: WalkGraph.Edge.Kind, _ from: String? = nil, _ to: String? = nil, length: Double = 10) -> Route.Span {
        func level(_ text: String?) -> WalkGraph.Level? {
            text.map { WalkGraph.Level(building: String($0.dropLast()), floor: String($0.suffix(1))) }
        }
        return Route.Span(kind: kind, points: [], from: level(from), to: level(to ?? from), length: length, seconds: length)
    }

    private func places(_ spans: [Route.Span]) -> [RoutePlace] {
        let total = spans.reduce(0) { $0 + $1.length }
        let route = Route(spans: spans, distance: total, insideLength: total, outsideLength: 0, seconds: total, storeys: 0, buildings: [], edges: [])
        let places = RoutePlace.along(route, shortest: 4)
        #expect(places.last?.end == total)
        return places.map(\.place)
    }

    @Test func aWalkAcrossCampusSaysWhereItGoes() {
        #expect(places([stretch(.outdoor), stretch(.door, "MC2", length: 0), stretch(.corridor, "MC2"), stretch(.bridge, "MC2", "QNC1"), stretch(.corridor, "QNC1"), stretch(.tunnel, "QNC1", "B11")])
            == [.outside, .floor(.init(building: "MC", floor: "2")), .bridge(from: "MC", to: "QNC"), .floor(.init(building: "QNC", floor: "1")), .tunnel(from: "QNC", to: "B1")])
    }

    @Test func flightsInARowAreOneClimbLandingsAndAll() {
        #expect(places([stretch(.stairs, "MC1", "MC2"), stretch(.corridor, "MC2", length: 2), stretch(.stairs, "MC2", "MC3"), stretch(.stairs, "MC3", "MC4")]) == [.stairs(building: "MC", from: "1", to: "4")])
    }

    @Test func aStepOutsideBetweenDoorsIsntWorthSaying() {
        #expect(places([stretch(.corridor, "MC1"), stretch(.outdoor, length: 2), stretch(.corridor, "MC1")]) == [.floor(.init(building: "MC", floor: "1"))])
    }

    @Test func aBridgeWithinABuildingIsStillThatFloor() {
        #expect(places([stretch(.corridor, "DC2"), stretch(.bridge, "DC2"), stretch(.corridor, "DC2")]) == [.floor(.init(building: "DC", floor: "2"))])
    }

    @Test func whereItStartsAndEndsIsAlwaysSaid() {
        #expect(places([stretch(.corridor, "MC1", length: 1), stretch(.stairs, "MC1", "MC2"), stretch(.corridor, "MC2", length: 1)])
            == [.floor(.init(building: "MC", floor: "1")), .stairs(building: "MC", from: "1", to: "2"), .floor(.init(building: "MC", floor: "2"))])
    }

    @Test func aRouteThatEndsOnTheStairsArrivesOnAFloor() {
        var climb = upstairs
        climb.spans = [climb.spans[1]]
        climb.distance = climb.spans[0].length
        let track = RouteTrack(route: climb, plane: plane)
        #expect(track.place(at: 0) == .floor(.init(building: "A", floor: "1")))
        #expect(track.place(at: climb.distance / 2) == .stairs(building: "A", from: "1", to: "2"))
        #expect(track.place(at: climb.distance) == .floor(.init(building: "A", floor: "2")))
    }

    @Test func aVeryShortWalkStillSaysWhereItIs() {
        #expect(places([stretch(.corridor, "MC1", length: 1)]) == [.floor(.init(building: "MC", floor: "1"))])
    }
}

struct RouteTrackTests {
    private let track = RouteTrack(route: corner, plane: plane)

    @Test func measuresTheWholeRoute() {
        #expect(abs(track.length - 200) < 1e-6)
    }

    @Test func pointsFollowTheRouteExactly() {
        #expect(length(track.point(at: 0) - [0, 0, 0]) < 1e-6)
        #expect(length(track.point(at: 50) - [0, 50, 0]) < 1e-6)
        #expect(length(track.point(at: 100) - [0, 100, 0]) < 1e-6)
        #expect(length(track.point(at: 150) - [50, 100, 0]) < 1e-6)
        #expect(length(track.point(at: 200) - [100, 100, 0]) < 1e-6)
    }

    @Test func distancesOffTheRouteStayOnIt() {
        #expect(length(track.point(at: -10) - [0, 0, 0]) < 1e-6)
        #expect(length(track.point(at: 1_000) - [100, 100, 0]) < 1e-6)
    }

    @Test func theCameraStaysCloseToTheRouteAndRoundsTheCorner() {
        // On the straights, it's the route itself.
        #expect(length(track.aim(at: 50) - track.point(at: 50)) < 0.5)
        #expect(length(track.aim(at: 150) - track.point(at: 150)) < 0.5)
        // At the corner it cuts inside by a little, and never swings outside.
        let atCorner = track.aim(at: 100)
        #expect(length(atCorner - [0, 100, 0]) > 0.05)
        #expect(length(atCorner - [0, 100, 0]) < 6)
        #expect(atCorner.x >= -0.5 && atCorner.y <= 100.5)
    }

    /// Cutting corners makes the camera's path shorter than the route. If that added up
    /// along the way, the walker would slide around the screen.
    @Test func theCameraNeverFallsBehindTheWalker() {
        let zigzag = (0...20).map { step -> SIMD2<Double> in
            SIMD2(Double(step) * 30, step.isMultiple(of: 2) ? 0 : 30)
        }
        let walk = RouteTrack(route: route([(.corridor, zigzag)]), plane: plane)
        for distance in stride(from: 0, through: walk.length, by: 2) {
            #expect(length(walk.aim(at: distance) - walk.point(at: distance)) < NavigationTuning.standard.splineSpacing)
        }
    }

    @Test func theCamerasPathHasNoSharpTurns() {
        var previous = track.aim(at: 0)
        var previousDirection: SIMD3<Double>?
        for step in 1...200 {
            let next = track.aim(at: Double(step))
            let direction = next - previous
            if let previousDirection, length(direction) > 1e-6, length(previousDirection) > 1e-6 {
                let cosine = (direction * previousDirection).sum() / (length(direction) * length(previousDirection))
                #expect(cosine > 0.8, "at \(step) m")  // under about 37° per meter
            }
            previous = next
            previousDirection = direction
        }
    }

    @Test func facingFollowsTheRouteAndTurnsBeforeTheCorner() {
        #expect(abs(track.facing(at: 50)) < 0.01)  // north
        #expect(abs(track.facing(at: 150) - .pi / 2) < 0.01)  // east
        let early = track.facing(at: 96)
        #expect(early > 0.05 && early < .pi / 2)
    }

    @Test func facingWorksAtBothEnds() {
        #expect(abs(track.facing(at: 0)) < 0.01)
        #expect(abs(track.facing(at: 200) - .pi / 2) < 0.01)
    }

    @Test func aRouteTooShortForASplineStillWorks() {
        let tiny = RouteTrack(route: route([(.corridor, [[0, 0], [0, 3]])]), plane: plane)
        #expect(length(tiny.aim(at: 1.5) - [0, 1.5, 0]) < 1e-6)
        #expect(abs(tiny.facing(at: 1.5)) < 1e-6)
    }

    @Test func aRouteWithNoLengthDoesntBreak() {
        let empty = RouteTrack(route: route([(.corridor, [[5, 5]])]), plane: plane)
        #expect(empty.length == 0)
        #expect(length(empty.point(at: 0) - [5, 5, 0]) < 1e-6)
        #expect(empty.dots(every: 3).isEmpty)
    }

    @Test func knowsWhenItsOutside() {
        let walk = RouteTrack(
            route: route([(.corridor, [[0, 0], [0, 50]]), (.outdoor, [[0, 50], [0, 100]]), (.corridor, [[0, 100], [0, 150]])]),
            plane: plane
        )
        #expect(!walk.isOutside(at: 25))
        #expect(walk.isOutside(at: 75))
        #expect(!walk.isOutside(at: 125))
    }

    @Test func knowsWhenAnOutdoorStretchIsNear() {
        let walk = RouteTrack(
            route: route([(.corridor, [[0, 0], [0, 100]]), (.outdoor, [[0, 100], [0, 200]]), (.corridor, [[0, 200], [0, 300]])]),
            plane: plane
        )
        #expect(!walk.isNearOutside(at: 30, within: 60))
        #expect(walk.isNearOutside(at: 50, within: 60))
        #expect(walk.isNearOutside(at: 150, within: 60))
        #expect(walk.isNearOutside(at: 250, within: 60))
        #expect(!walk.isNearOutside(at: 270, within: 60))
    }

    @Test func aRouteThatStaysInsideIsNeverNearOutside() {
        #expect(!RouteTrack(route: corner, plane: plane).isNearOutside(at: 100, within: 500))
    }

    @Test func aShortStepOutsideStaysOnThePathMap() {
        let walk = RouteTrack(
            route: route([(.corridor, [[0, 0], [0, 50]]), (.outdoor, [[0, 50], [0, 55]]), (.corridor, [[0, 55], [0, 100]])]),
            plane: plane
        )
        #expect(!walk.isOutside(at: 52))
    }

    @Test func outdoorSpansThatTouchCountAsOneStretch() {
        let walk = RouteTrack(
            route: route([(.outdoor, [[0, 0], [0, 8]]), (.outdoor, [[0, 8], [0, 16]]), (.corridor, [[0, 16], [0, 50]])]),
            plane: plane
        )
        #expect(walk.isOutside(at: 4))
    }

    @Test func dotsAreEvenlySpacedAlongTheRoute() {
        let dots = track.dots(every: 25)
        #expect(dots.count == 9)
        #expect(length(dots[4].point - [0, 100, 0]) < 1e-6)
        #expect(dots[8].distance == 200)
    }

    // MARK: Floors

    private let climb = RouteTrack(route: upstairs, plane: plane)

    @Test func stairsClimbAsTheyreWalked() {
        #expect(climb.length == 114)
        #expect(climb.point(at: 25).z == 0)
        #expect(abs(climb.point(at: 53).z - 1) < 0.01)
        #expect(abs(climb.point(at: 57).z - 2) < 0.01, "level on the landing")
        #expect(abs(climb.point(at: 90).z - 4) < 1e-6)
    }

    @Test func theBuildingOpensAtTheFloorBeingWalked() throws {
        func floor(_ distance: Double) throws -> FloorPosition { try #require(climb.floors(at: distance).first) }
        #expect(climb.floors(at: 10).count == 1)
        #expect(try floor(10) == .init(building: "A", from: "1", to: "1"))
        #expect(try floor(100) == .init(building: "A", from: "2", to: "2"))
        // Halfway up from the first step of the landing to the last.
        for distance in [56.5, 57.5] {
            let landing = try floor(distance)
            #expect(landing.from == "1" && landing.to == "2" && abs(landing.share - 0.5) < 0.01)
        }
    }

    @Test func knowsTheBuildingAndFloorAllTheWay() {
        let track = RouteTrack(route: upstairs, plane: plane)
        #expect(track.place(at: 0) == .floor(.init(building: "A", floor: "1")))
        #expect(track.place(at: 55) == .stairs(building: "A", from: "1", to: "2"))
        #expect(track.place(at: 65) == .floor(.init(building: "A", floor: "2")))
        #expect(track.place(at: track.length) == .floor(.init(building: "A", floor: "2")))
    }

    @Test func aBuildingAheadShowsTheFloorItsEnteredOn() throws {
        var spans = upstairs.spans
        spans.insert(.init(kind: .outdoor, points: [], length: 40, seconds: 40), at: 0)
        for index in 1..<spans.count { spans[index].from?.building = "B"; spans[index].to?.building = "B" }
        let walk = RouteTrack(route: Route(
            spans: spans + [.init(kind: .outdoor, points: [], length: 40, seconds: 40)],
            distance: 194, insideLength: 114, outsideLength: 80, seconds: 194, storeys: 1, buildings: ["B"], edges: []
        ), plane: plane)
        #expect(walk.floors(at: 0) == [.init(building: "B", from: "1", to: "1")])
        #expect(walk.floors(at: 190) == [.init(building: "B", from: "2", to: "2")])
    }

    @Test func dotsKnowTheirFloor() throws {
        let dots = climb.dots(every: 1)
        #expect(dots[10].from?.floor == "1" && dots[10].to?.floor == "1")
        #expect(dots[53].from?.floor == "1" && dots[53].to?.floor == "2")
        #expect(dots[100].from?.floor == "2" && dots[100].point.z == 4)
        #expect(track.dots(every: 10).allSatisfy { $0.from == nil && $0.to == nil })
    }

    /// The stair runs north, then south. The camera goes from facing north to facing east,
    /// where the route leaves it, and never looks back.
    @Test func aStairThatTurnsBackDoesntSpinTheCamera() {
        var previous = climb.facing(at: 0)
        for step in 0...228 {
            let facing = climb.facing(at: Double(step) / 2)
            #expect(facing > -0.35 && facing < .pi / 2 + 0.35, "\(facing) at \(Double(step) / 2) m")
            #expect(abs(facing - previous) < 0.5)
            previous = facing
        }
    }

    private func length(_ v: SIMD3<Double>) -> Double {
        (v * v).sum().squareRoot()
    }
}

struct ScrubMotionTests {
    @Test func aDragMovesExactlyThatFar() {
        var motion = ScrubMotion(length: 100)
        motion.drag(by: 30)
        #expect(motion.position == 30)
        motion.drag(by: -10)
        #expect(motion.position == 20)
    }

    @Test func itStaysOnTheRoute() {
        var motion = ScrubMotion(length: 100)
        motion.drag(by: -5)
        #expect(motion.position == 0)
        motion.drag(by: 500)
        #expect(motion.position == 100)
        #expect(motion.isAtEnd)
    }

    @Test func aFlickCoastsAndSlowsToAStop() {
        var motion = ScrubMotion(length: 10_000)
        motion.flick(metersPerSecond: 50)
        var last = 0.0
        for _ in 0..<600 {
            motion.advance(seconds: 1.0 / 60)
            #expect(motion.position >= last)
            last = motion.position
        }
        #expect(motion.velocity == 0)
        // v / -ln(r) at r per millisecond: about half a second's worth of the first speed.
        #expect(abs(motion.position - 50 * 0.4995) < 0.5)
    }

    @Test func aFlickGoesTheSameDistanceAtAnyFrameRate() {
        func distance(frames: Int) -> Double {
            var motion = ScrubMotion(length: 10_000)
            motion.flick(metersPerSecond: 40)
            for _ in 0..<frames { motion.advance(seconds: 5.0 / Double(frames)) }
            return motion.position
        }
        #expect(abs(distance(frames: 300) - distance(frames: 40)) < 0.2)
    }

    @Test func aFlickBackwardsGoesBackwards() {
        var motion = ScrubMotion(length: 1_000)
        motion.drag(by: 500)
        motion.flick(metersPerSecond: -40)
        motion.advance(seconds: 0.1)
        #expect(motion.position < 500)
    }

    @Test func aFlickStopsDeadAtEitherEnd() {
        var motion = ScrubMotion(length: 10)
        motion.flick(metersPerSecond: 100)
        motion.advance(seconds: 1)
        #expect(motion.position == 10 && motion.velocity == 0)
        motion.flick(metersPerSecond: -100)
        motion.advance(seconds: 1)
        #expect(motion.position == 0 && motion.velocity == 0)
    }

    @Test func aHugeFlickIsCapped() {
        var motion = ScrubMotion(length: 10_000)
        motion.flick(metersPerSecond: 9_000)
        #expect(motion.velocity == NavigationTuning.standard.flickTopSpeed)
    }

    @Test func aTinyFlickIsNoFlick() {
        var motion = ScrubMotion(length: 100)
        motion.flick(metersPerSecond: 0.1)
        #expect(motion.velocity == 0)
    }

    @Test func aFingerCatchesAFlick() {
        var motion = ScrubMotion(length: 1_000)
        motion.flick(metersPerSecond: 50)
        motion.advance(seconds: 0.1)
        motion.hold()
        let caught = motion.position
        motion.advance(seconds: 1)
        #expect(motion.position == caught)
    }

    @Test func draggingEndsAFlick() {
        var motion = ScrubMotion(length: 1_000)
        motion.flick(metersPerSecond: 50)
        motion.drag(by: 1)
        #expect(motion.velocity == 0)
    }
}

struct HeadingSpringTests {
    private func settle(_ spring: inout HeadingSpring, toward target: Double, seconds: Double = 3) {
        for _ in 0..<Int(seconds * 60) { spring.advance(toward: target, seconds: 1.0 / 60) }
    }

    @Test func settlesOnTheTarget() {
        var spring = HeadingSpring(angle: 0, stiffness: 6)
        settle(&spring, toward: 1.2)
        #expect(abs(spring.angle - 1.2) < 1e-3)
    }

    @Test func neverOvershoots() {
        var spring = HeadingSpring(angle: 0, stiffness: 6)
        for _ in 0..<300 {
            spring.advance(toward: 1, seconds: 1.0 / 60)
            #expect(spring.angle <= 1 + 1e-9)
        }
    }

    @Test func turnsTheShortWayAround() {
        var spring = HeadingSpring(angle: 170 * .pi / 180, stiffness: 6)
        spring.advance(toward: -170 * .pi / 180, seconds: 1.0 / 60)
        // Through 180°, so it wraps to negative, or is still just short of it.
        #expect(spring.angle > 170 * .pi / 180 || spring.angle < -170 * .pi / 180)
        settle(&spring, toward: -170 * .pi / 180)
        #expect(abs(spring.angle + 170 * .pi / 180) < 1e-3)
    }

    @Test func aLongFrameDoesntBlowUp() {
        var spring = HeadingSpring(angle: 0, stiffness: 6)
        spring.advance(toward: 1, seconds: 10)
        #expect(abs(spring.angle - 1) < 1e-3)
    }

    @Test func nothingMovesAtTheTarget() {
        var spring = HeadingSpring(angle: 0.5, stiffness: 6)
        spring.advance(toward: 0.5, seconds: 1)
        #expect(abs(spring.angle - 0.5) < 1e-12)
    }
}

struct NavigationRigTests {
    @Test func startsAtTheStartFacingTheRoute() {
        let rig = NavigationRig(route: corner, plane: plane)
        #expect(rig.pose.distance == 0)
        #expect(rig.pose.progress == 0)
        #expect(abs(rig.pose.heading) < 0.5)
        #expect(!rig.isAtEnd)
    }

    @Test func aDragMovesTheWalkerAlongTheRoute() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 150)
        rig.advance(seconds: 1.0 / 60)
        #expect(rig.pose.progress == 0.75)
        #expect(abs(rig.pose.walker.x - 50) < 1e-6 && abs(rig.pose.walker.y - 100) < 1e-6)
        #expect(abs(rig.pose.distanceRemaining - 50) < 1e-6)
        #expect(abs(rig.pose.secondsRemaining - 50 / 1.3) < 1e-6)
    }

    @Test func theCameraSwingsGraduallyThroughACorner() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 96)
        var last = rig.pose.heading
        var biggest = 0.0
        for _ in 0..<30 {
            rig.drag(by: 1)
            rig.advance(seconds: 1.0 / 60)
            biggest = max(biggest, abs(rig.pose.heading - last))
            last = rig.pose.heading
        }
        #expect(biggest < 8)  // degrees per frame, with the walker at 60 m/s
        for _ in 0..<180 { rig.advance(seconds: 1.0 / 60) }
        #expect(abs(rig.pose.heading - 90) < 1)
    }

    @Test func pinchingChangesTheCameraDistanceAndNothingElse() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 50)
        let before = rig.pose
        rig.zoom(by: 2)
        #expect(rig.pose.cameraDistance == before.cameraDistance / 2 || rig.pose.cameraDistance == NavigationTuning.standard.closestCameraDistance)
        #expect(rig.pose.distance == before.distance)
        #expect(rig.pose.walker == before.walker && rig.pose.aim == before.aim)
        #expect(rig.pose.heading == before.heading)
    }

    @Test func pinchingStopsAtTheClosestAndFarthestDistances() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.zoom(by: 1_000)
        #expect(rig.pose.cameraDistance == NavigationTuning.standard.closestCameraDistance)
        rig.zoom(by: 0.001)
        #expect(rig.pose.cameraDistance == NavigationTuning.standard.farthestCameraDistance)
        rig.zoom(by: 0)
        #expect(rig.pose.cameraDistance == NavigationTuning.standard.farthestCameraDistance)
    }

    @Test func turningMovesTheCameraAndNotTheWalker() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 50)
        let before = rig.pose
        rig.turn(byDegrees: 30)
        #expect(abs(rig.pose.heading - before.heading - 30) < 1e-9)
        #expect(rig.pose.distance == before.distance)
        #expect(rig.pose.walker == before.walker)
    }

    /// Steps `rig` a frame at a time, returning its heading after each.
    private func headings(_ rig: inout NavigationRig, frames: Int) -> [Double] {
        (0..<frames).map { _ in
            rig.advance(seconds: 1.0 / 60)
            return rig.pose.heading
        }
    }

    @Test func aHeldTurnStaysWhileTheRouteTurnsUnderneath() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.turn(byDegrees: 30)
        rig.drag(by: 150)
        _ = headings(&rig, frames: 240)
        #expect(abs(rig.pose.heading - 120) < 1)  // the route runs east now, plus the turn
    }

    @Test func liftingTheFingerStraightensTheCameraWithoutWalking() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 50)
        let walked = rig.pose.distance
        rig.turn(byDegrees: 60)
        rig.releaseTurn(degreesPerSecond: 0)
        _ = headings(&rig, frames: 240)
        #expect(abs(rig.pose.heading) < 0.1)
        #expect(rig.pose.distance == walked)
    }

    /// Eases out from a standstill, gathers pace, then slows into place, with no snap.
    @Test func straighteningSpeedsUpAndSlowsDownSmoothly() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.turn(byDegrees: 90)
        rig.releaseTurn(degreesPerSecond: 0)
        let angles = [90.0] + headings(&rig, frames: 180)
        let speeds = zip(angles, angles.dropFirst()).map { $0 - $1 }
        let fastest = speeds.firstIndex(of: speeds.max() ?? 0) ?? 0
        #expect(fastest > 3 && fastest < 60)
        #expect(speeds[0] < speeds[fastest] / 2)
        for (a, b) in zip(speeds[..<fastest], speeds[1...fastest]) { #expect(a <= b + 1e-9) }
        for (a, b) in zip(speeds[fastest...], speeds[(fastest + 1)...]) { #expect(a >= b - 1e-9) }
        #expect(angles.allSatisfy { $0 >= -1e-6 })  // and it doesn't swing past straight
    }

    @Test func aFlickedTurnCoastsOnBeforeComingBack() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.turn(byDegrees: 10)
        rig.releaseTurn(degreesPerSecond: 200)
        let angles = headings(&rig, frames: 240)
        #expect((angles.max() ?? 0) > 25)  // from the 10° the finger let go at
        #expect(abs(rig.pose.heading) < 1)
    }

    @Test func aHardFlickIsCapped() {
        func furthest(_ rate: Double) -> Double {
            var rig = NavigationRig(route: corner, plane: plane)
            rig.turn(byDegrees: 1)
            rig.releaseTurn(degreesPerSecond: rate)
            return headings(&rig, frames: 120).max() ?? 0
        }
        #expect(furthest(50_000) == furthest(NavigationTuning.standard.turnFlickTopRate))
    }

    @Test func aFingerTakesBackAReturningTurn() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.turn(byDegrees: 60)
        rig.releaseTurn(degreesPerSecond: 0)
        _ = headings(&rig, frames: 30)
        let partway = rig.pose.heading
        #expect(partway < 60 && partway > 0)
        rig.turn(byDegrees: 5)
        _ = headings(&rig, frames: 60)
        #expect(abs(rig.pose.heading - partway - 5) < 1e-6)  // held, however long it waits
    }

    @Test func aTurnPastHalfwayComesBackTheShortWay() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.turn(byDegrees: 300)
        rig.releaseTurn(degreesPerSecond: 0)
        _ = headings(&rig, frames: 240)
        #expect(abs(rig.pose.heading) < 0.2)
    }

    @Test func reachingTheEndIsArrival() {
        var rig = NavigationRig(route: corner, plane: plane)
        rig.drag(by: 500)
        #expect(rig.isAtEnd)
        #expect(rig.pose.progress == 1)
        #expect(rig.pose.distanceRemaining == 0)
        #expect(rig.pose.secondsRemaining == 0)
    }

    @Test func aRouteWithNoLengthIsAlreadyThere() {
        let rig = NavigationRig(route: route([(.corridor, [[5, 5]])]), plane: plane)
        #expect(rig.isAtEnd)
        #expect(rig.pose.progress == 1)
    }
}

struct CameraFlightTests {
    private let start = MapCameraState(center: .init(latitude: 43.47, longitude: -80.54), distance: 2_400, heading: 350, pitch: 0)
    private let target = MapCameraState(center: .init(latitude: 43.48, longitude: -80.53), distance: 130, heading: 10, pitch: 50)

    @Test func startsWhereTheCameraWasAndLandsOnTarget() {
        var flight = CameraFlight(from: start, seconds: 1)
        let first = flight.state(toward: target)
        #expect(first.center == start.center && first.pitch == start.pitch && first.heading == start.heading)
        #expect(abs(first.distance - start.distance) < 1e-6)
        flight.advance(seconds: 2)
        #expect(flight.isFinished)
        #expect(flight.state(toward: target) == target)
    }

    @Test func turnsTheShortWayAround() {
        var flight = CameraFlight(from: start, seconds: 1)
        flight.advance(seconds: 0.5)
        #expect(abs(flight.state(toward: target).heading - 360) < 1e-6)  // 350° through north to 10°
    }

    @Test func zoomsAtASteadyRatio() {
        var flight = CameraFlight(from: start, seconds: 1)
        flight.advance(seconds: 0.5)
        #expect(abs(flight.state(toward: target).distance - (2_400.0 * 130).squareRoot()) < 1e-6)
    }

    @Test func easingOutIsMostOfTheWayThereByHalfTime() {
        var flight = CameraFlight(from: start, seconds: 1, curve: .easeOut)
        #expect(flight.state(toward: target).pitch == start.pitch)
        flight.advance(seconds: 0.5)
        #expect(abs(flight.state(toward: target).pitch - 50 * 0.875) < 1e-6)
        flight.advance(seconds: 0.5)
        #expect(flight.state(toward: target) == target)
    }

    @Test func aFlightWithNoTimeJustArrives() {
        #expect(CameraFlight(from: start, seconds: 0).state(toward: target) == target)
    }
}
