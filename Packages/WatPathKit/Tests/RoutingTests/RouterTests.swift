import CampusGeo
import CampusModel
import Foundation
import Testing

@testable import Routing

/// Hand-built graphs with answers worked out by hand. Nodes sit on a grid of 0.001°
/// squares near the campus origin, but what matters is the lengths given to each edge.
struct RouterTests {
    private static let origin = GeoCoordinate(latitude: 43.47, longitude: -80.54)

    /// `floor` puts it in building A, 4 m up for each one.
    private static func node(_ x: Double, _ y: Double, floor: Int? = nil) -> WalkGraph.Node {
        .init(
            GeoCoordinate(latitude: origin.latitude + y * 0.001, longitude: origin.longitude + x * 0.001),
            height: Double(floor ?? 0) * 4, level: floor.map { .init(building: "A", floor: "\($0)") }
        )
    }

    /// A node on the map plane, in meters.
    private static func planar(_ x: Double, _ y: Double, height: Double = 0, level: WalkGraph.Level? = nil) -> WalkGraph.Node {
        .init(MapPlane(origin: origin).coordinate(fromPlanar: SIMD2(x, y)), height: height, level: level)
    }

    /// `buildings` as JSON.
    private static func campus(buildings: String = "") throws -> CampusBundle {
        try CampusBundle.decode(Data("""
        {"schemaVersion":\(CampusBundle.supportedSchemaVersion),"origin":{"latitude":43.47,"longitude":-80.54},"attribution":"",
        "buildings":[\(buildings)],"corridors":[],"dividers":[],"doors":[],"connections":[],"popular":[]}
        """.utf8))
    }

    private static func router(_ nodes: [WalkGraph.Node], _ edges: [WalkGraph.Edge], model: TimeModel = .standard) throws -> Router {
        try Router(graph: WalkGraph(nodes: nodes, edges: edges), campus: campus(), model: model)
    }

    private static func at(_ node: Int) -> Endpoint {
        Endpoint(place: .init(.init(latitude: 0, longitude: 0)), attachments: [.init(node: node, points: [], inside: 0, outside: 0, kind: .corridor)])
    }

    /// Two ways from 0 to 3: over the top (0-1-3), outside and short, or along the
    /// bottom (0-2-3), inside and long.
    private static func square(outside: Double, inside: Double) -> ([WalkGraph.Node], [WalkGraph.Edge]) {
        (
            [node(0, 0), node(1, 1), node(1, -1), node(2, 0)],
            [
                .init(a: 0, b: 1, kind: .outdoor, length: outside / 2),
                .init(a: 1, b: 3, kind: .outdoor, length: outside / 2),
                .init(a: 0, b: 2, kind: .corridor, length: inside / 2),
                .init(a: 2, b: 3, kind: .corridor, length: inside / 2),
            ]
        )
    }

    @Test func offersTheFastestAndTheMostIndoorRoutes() throws {
        let (nodes, edges) = Self.square(outside: 100, inside: 180)
        let routes = try Self.router(nodes, edges).routes(from: Self.at(0), to: Self.at(3))
        #expect(routes.map(\.label) == [.fastest, .mostIndoor])
        #expect(routes[0].outsideLength == 100 && routes[0].insideLength == 0)
        #expect(routes[1].outsideLength == 0 && routes[1].insideLength == 180)
        #expect(abs(routes[0].seconds - 100 / 1.3) < 1e-9)
        #expect(routes[1].insideFraction == 1)
        #expect(routes[0].insideFraction == 0)
    }

    @Test func oneRouteWhenNothingBeatsIt() throws {
        // The indoor way is shorter too, so nothing is traded for anything.
        let (nodes, edges) = Self.square(outside: 200, inside: 100)
        let routes = try Self.router(nodes, edges).routes(from: Self.at(0), to: Self.at(3))
        #expect(routes.map(\.label) == [.best])
        #expect(routes[0].outsideLength == 0)
    }

    @Test func aRouteBeatenOnBothCountsIsDropped() throws {
        // 0-1-3 is outside and slower than the indoor way, so even with outside time
        // free of weight it can't appear.
        let (nodes, edges) = Self.square(outside: 500, inside: 400)
        let routes = try Self.router(nodes, edges).routes(from: Self.at(0), to: Self.at(3))
        #expect(routes.count == 1 && routes[0].outsideLength == 0)
    }

    @Test func noRouteAcrossAGap() throws {
        let nodes = [Self.node(0, 0), Self.node(1, 0), Self.node(2, 0)]
        let router = try Self.router(nodes, [.init(a: 0, b: 1, kind: .outdoor, length: 10)])
        #expect(router.routes(from: Self.at(0), to: Self.at(2)).isEmpty)
    }

    @Test func aOneWayEdgeOnlyGoesOneWay() throws {
        let nodes = [Self.node(0, 0), Self.node(1, 0)]
        let router = try Self.router(nodes, [.init(a: 0, b: 1, kind: .door, length: 10, isOneWay: true)])
        #expect(router.routes(from: Self.at(0), to: Self.at(1)).count == 1)
        #expect(router.routes(from: Self.at(1), to: Self.at(0)).isEmpty)
    }

    @Test func passingThroughADoorTakesTime() throws {
        let nodes = [Self.node(0, 0), Self.node(1, 0)]
        let router = try Self.router(nodes, [.init(a: 0, b: 1, kind: .door, length: 13)])
        let route = try #require(router.routes(from: Self.at(0), to: Self.at(1)).first)
        #expect(abs(route.seconds - (10 + TimeModel.standard.doorSeconds)) < 1e-9)
    }

    // MARK: Floors

    /// In on floor 1, up `storeys` floors, and along to the end.
    private static func climb(_ storeys: Int) throws -> Router {
        var edges: [WalkGraph.Edge] = [.init(a: 0, b: 1, kind: .corridor, length: 10)]
        var nodes = [node(0, 0, floor: 1), node(1, 0, floor: 1)]
        for storey in 0..<storeys {
            nodes.append(node(1, 0, floor: storey + 2))
            edges.append(.init(a: storey + 1, b: storey + 2, kind: .stairs, length: 6, storeys: 1))
        }
        nodes.append(node(2, 0, floor: storeys + 1))
        edges.append(.init(a: storeys + 1, b: storeys + 2, kind: .corridor, length: 10))
        return try router(nodes, edges)
    }

    @Test func stairsAreTimedByTheStorey() throws {
        let level = try #require(Self.climb(0).routes(from: Self.at(0), to: Self.at(2)).first)
        let climbing = try #require(Self.climb(2).routes(from: Self.at(0), to: Self.at(4)).first)
        #expect(level.storeys == 0 && climbing.storeys == 2)
        #expect(abs(climbing.seconds - level.seconds - 2 * TimeModel.standard.storeySeconds) < 1e-9)
        #expect(climbing.distance == 32)
        // The same coming down.
        let back = try #require(Self.climb(2).routes(from: Self.at(4), to: Self.at(0)).first)
        #expect(back.storeys == 2 && back.seconds == climbing.seconds)
    }

    @Test func aRouteSaysWhichFloorEachStretchIsOn() throws {
        let route = try #require(Self.climb(2).routes(from: Self.at(4), to: Self.at(0)).first)
        let walked = route.spans.filter { $0.length > 0 }
        #expect(walked.map(\.kind) == [.corridor, .stairs, .stairs, .corridor])
        #expect(walked.map { $0.from?.floor } == ["3", "3", "2", "1"])
        #expect(walked.map { $0.to?.floor } == ["3", "2", "1", "1"])
        #expect(walked[1].points.map(\.height) == [12, 8])
        #expect(route.lastLevel == .init(building: "A", floor: "1"))
        #expect(route.mainFloors.keys.sorted() == ["A"])
    }

    @Test func theMainFloorIsTheOneWithTheMostWalking() throws {
        var route = try #require(Self.climb(1).routes(from: Self.at(0), to: Self.at(3)).first)
        for index in route.spans.indices where route.spans[index].from?.floor == "2" { route.spans[index].length *= 3 }
        #expect(route.mainFloors == ["A": "2"])
    }

    @Test func theStairsCanMakeAnotherRouteFaster() throws {
        // A short way that needs two storeys of stairs against a level way 30 m longer.
        let router = try Self.router(
            [Self.node(0, 0, floor: 3), Self.node(1, 0, floor: 1), Self.node(1, 1, floor: 3), Self.node(2, 0, floor: 3)],
            [
                .init(a: 0, b: 1, kind: .stairs, length: 10, storeys: 2),
                .init(a: 1, b: 3, kind: .stairs, length: 10, storeys: 2),
                .init(a: 0, b: 2, kind: .corridor, length: 25),
                .init(a: 2, b: 3, kind: .corridor, length: 25),
            ]
        )
        let route = try #require(router.routes(from: Self.at(0), to: Self.at(3)).first)
        #expect(route.storeys == 0)
        #expect(route.distance == 50)
    }

    /// Building A is 100 m square and has the same corridor on two floors, one of them drawn
    /// a little to the side.
    @Test func aPointInABuildingIsOnTheFloorThatShows() throws {
        let plane = MapPlane(origin: Self.origin)
        let corners = [SIMD2(-10.0, -50), SIMD2(110, -50), SIMD2(110, 50), SIMD2(-10, 50), SIMD2(-10, -50)].map(plane.coordinate(fromPlanar:))
        let outline = corners.map { "[\($0.longitude),\($0.latitude)]" }.joined(separator: ",")
        let campus = try Self.campus(buildings: """
        {"code":"A","name":"A","aliases":[],"group":"core","priority":1,"levelsEstimated":false,"shown":"2",
        "floors":[{"name":"1","title":"Floor 1","height":0,"drawn":true},{"name":"2","title":"Floor 2","height":4,"drawn":true}],
        "parts":[{"osmId":"way/1","outline":[\(outline)],"holes":[]}]}
        """)
        let one = WalkGraph.Level(building: "A", floor: "1"), two = WalkGraph.Level(building: "A", floor: "2")
        let router = Router(graph: WalkGraph(
            nodes: [
                Self.planar(0, 0, level: one), Self.planar(100, 0, level: one),
                Self.planar(0, 5, height: 4, level: two), Self.planar(100, 5, height: 4, level: two),
            ],
            edges: [
                .init(a: 0, b: 1, kind: .corridor, length: 100), .init(a: 2, b: 3, kind: .corridor, length: 100),
                .init(a: 1, b: 3, kind: .stairs, length: 5, storeys: 1),
            ],
            buildings: ["A": .init(anchors: [0], hasLines: true)]
        ), campus: campus)
        let pin = plane.coordinate(fromPlanar: SIMD2(30, 0))
        let usual = try #require(router.endpoint(at: pin, surface: .indoors))
        #expect(usual.place.height == 4 && usual.attachments.allSatisfy { $0.level == two })
        let picked = try #require(router.endpoint(at: pin, floors: ["A": "1"], surface: .indoors))
        #expect(picked.place.height == 0 && picked.attachments.allSatisfy { $0.level == one })
        // A floor with no lines of its own falls back on the building's usual one.
        #expect(try #require(router.endpoint(at: pin, floors: ["A": "9"], surface: .indoors)).place.height == 4)
    }

    // MARK: Lists

    @Test func routesThatShareMostOfTheirLengthAreOneRoute() throws {
        // A long shared corridor, then a choice of two ends that differ by a few meters outside.
        let router = try Self.router(
            [Self.node(0, 0), Self.node(1, 0), Self.node(2, 1), Self.node(2, -1), Self.node(3, 0)],
            [
                .init(a: 0, b: 1, kind: .corridor, length: 500),
                .init(a: 1, b: 2, kind: .outdoor, length: 10),
                .init(a: 2, b: 4, kind: .corridor, length: 10),
                .init(a: 1, b: 3, kind: .corridor, length: 15),
                .init(a: 3, b: 4, kind: .corridor, length: 15),
            ]
        )
        let routes = router.routes(from: Self.at(0), to: Self.at(4))
        #expect(routes.count == 1)
    }

    @Test func aRouteThatSparesRealTimeOutsideSurvivesTheOverlapRule() throws {
        let router = try Self.router(
            [Self.node(0, 0), Self.node(1, 0), Self.node(2, 1), Self.node(2, -1), Self.node(3, 0)],
            [
                .init(a: 0, b: 1, kind: .corridor, length: 500),
                .init(a: 1, b: 2, kind: .outdoor, length: 40),
                .init(a: 2, b: 4, kind: .corridor, length: 10),
                .init(a: 1, b: 3, kind: .corridor, length: 40),
                .init(a: 3, b: 4, kind: .corridor, length: 40),
            ]
        )
        let routes = router.routes(from: Self.at(0), to: Self.at(4))
        #expect(routes.map(\.label) == [.fastest, .mostIndoor])
    }

    @Test func labelsNameTheEndsAndTheMiddle() {
        #expect(Router.labels(1) == [.best])
        #expect(Router.labels(2) == [.fastest, .mostIndoor])
        #expect(Router.labels(3) == [.fastest, .balanced, .mostIndoor])
        #expect(Router.labels(4) == [.fastest, .balanced, .lessOutside, .mostIndoor])
    }

    // MARK: Points on edges

    private static func line() throws -> Router {
        // 0 and 1 are 100 plane-meters apart along the x axis.
        return try router(
            [planar(0, 0), planar(100, 0)],
            [.init(a: 0, b: 1, kind: .outdoor, length: 100)]
        )
    }

    @Test func aPointJoinsTheNearestEdgeAndKeepsItsStub() throws {
        let router = try Self.line()
        let plane = MapPlane(origin: Self.origin)
        let start = try #require(router.endpoint(at: plane.coordinate(fromPlanar: SIMD2(30, 4)), surface: .outdoors))
        let route = try #require(router.routes(from: start, to: Self.at(1)).first)
        #expect(abs(route.distance - 74) < 1e-6)  // 4 m to the path, then 70 m along it
        #expect(route.outsideLength == route.distance)
        #expect(route.points.first == start.place)
    }

    @Test func theOnlyRouteIsListedOnce() throws {
        // Most of the walk is the stretch from the pin to the graph, which no edge counts.
        let plane = MapPlane(origin: Self.origin)
        let router = try Self.router(
            [Self.planar(0, 0), Self.planar(100, 0), Self.planar(110, 0)],
            [.init(a: 0, b: 1, kind: .corridor, length: 100), .init(a: 1, b: 2, kind: .corridor, length: 10)]
        )
        let start = try #require(router.endpoint(at: plane.coordinate(fromPlanar: SIMD2(5, 0)), surface: .indoors))
        #expect(router.routes(from: start, to: Self.at(2)).map(\.label) == [.best])
    }

    @Test func twoPointsOnOneEdgeWalkStraightBetweenThem() throws {
        let router = try Self.line()
        let plane = MapPlane(origin: Self.origin)
        let start = try #require(router.endpoint(at: plane.coordinate(fromPlanar: SIMD2(30, 0)), surface: .outdoors))
        let end = try #require(router.endpoint(at: plane.coordinate(fromPlanar: SIMD2(50, 0)), surface: .outdoors))
        let route = try #require(router.routes(from: start, to: end).first)
        #expect(abs(route.distance - 20) < 1e-6)
        let back = try #require(router.routes(from: end, to: start).first)
        #expect(abs(back.distance - 20) < 1e-6)
    }

    @Test func aPointTooFarAwayIsNotOnTheMap() throws {
        let router = try Self.line()
        let plane = MapPlane(origin: Self.origin)
        #expect(router.endpoint(at: plane.coordinate(fromPlanar: SIMD2(0, 5_000)), surface: .outdoors) == nil)
    }
}
