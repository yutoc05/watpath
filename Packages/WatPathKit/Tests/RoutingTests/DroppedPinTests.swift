import CampusGeo
import CampusModel
import Foundation
import Testing

@testable import Routing

struct DroppedPinTests {
    private let spot = GeoCoordinate(latitude: 43.47, longitude: -80.54)

    @Test func survivesBeingSaved() throws {
        for pin in [DroppedPin(spot), DroppedPin(spot, isIndoors: true), DroppedPin(spot, isIndoors: true, level: .init(building: "MC", floor: "3"))] {
            #expect(try JSONDecoder().decode(DroppedPin.self, from: JSONEncoder().encode(pin)) == pin)
        }
    }

    @Test func opensAPinSavedAsACoordinate() throws {
        #expect(try JSONDecoder().decode(DroppedPin.self, from: JSONEncoder().encode(spot)) == DroppedPin(spot))
    }

    /// Building A has a hall on each of two floors, one above the other, beside a walk outside.
    @Test func joinsTheGraphWhereItWasPlaced() throws {
        let plane = MapPlane(origin: spot)
        func node(_ x: Double, _ y: Double, floor: String? = nil) -> WalkGraph.Node {
            .init(plane.coordinate(fromPlanar: SIMD2(x, y)), height: floor == "2" ? 4 : 0, level: floor.map { .init(building: "A", floor: $0) })
        }
        let nodes = [node(0, 5, floor: "1"), node(20, 5, floor: "1"), node(0, 5, floor: "2"), node(20, 5, floor: "2"), node(0, -5), node(20, -5)]
        let edges: [WalkGraph.Edge] = [
            .init(a: 0, b: 1, kind: .corridor, length: 20), .init(a: 2, b: 3, kind: .corridor, length: 20), .init(a: 4, b: 5, kind: .outdoor, length: 20),
        ]
        let corners = [(-1.0, 1.0), (21, 1), (21, 9), (-1, 9), (-1, 1)].map { plane.coordinate(fromPlanar: SIMD2($0.0, $0.1)) }
        let outline = corners.map { "[\($0.longitude),\($0.latitude)]" }.joined(separator: ",")
        let campus = try CampusBundle.decode(Data("""
        {"schemaVersion":\(CampusBundle.supportedSchemaVersion),"origin":{"latitude":43.47,"longitude":-80.54},"attribution":"",
        "buildings":[{"code":"A","name":"A","aliases":[],"group":"core","priority":1,"levelsEstimated":false,"shown":"1",
        "floors":[{"name":"1","title":"Floor 1","height":0,"drawn":true},{"name":"2","title":"Floor 2","height":4,"drawn":true}],
        "parts":[{"osmId":"way/1","outline":[\(outline)],"holes":[]}]}],"corridors":[],"dividers":[],"doors":[],"connections":[],"popular":[]}
        """.utf8))
        let router = Router(graph: WalkGraph(nodes: nodes, edges: edges, buildings: ["A": .init(anchors: [0], hasLines: true)]), campus: campus)
        func joined(_ pin: DroppedPin) -> [Int]? { router.endpoint(pin: pin)?.attachments.map(\.node) }
        let hall = plane.coordinate(fromPlanar: SIMD2(8, 5)), between = plane.coordinate(fromPlanar: SIMD2(8, 0.5))
        #expect(joined(DroppedPin(hall, isIndoors: true, level: .init(building: "A", floor: "2"))) == [2, 3])
        #expect(joined(DroppedPin(hall)) == [0, 1])
        #expect(joined(DroppedPin(between)) == [4, 5])
        #expect(joined(DroppedPin(between, isIndoors: true)) == [0, 1])
    }
}
