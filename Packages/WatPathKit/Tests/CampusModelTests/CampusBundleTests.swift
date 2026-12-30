import CampusGeo
import CampusModel
import Foundation
import Testing

struct CampusBundleTests {
    let json = """
    {"schemaVersion":14,"origin":{"latitude":43.472,"longitude":-80.544},"attribution":"© OpenStreetMap contributors",
     "buildings":[{"code":"MC","name":"Mathematics & Computer","aliases":["Math & Computer"],"group":"core","priority":1,
       "levelsEstimated":false,"shown":"3","label":[-80.5436,43.4723],"color":"#A2006E","facts":[{"text":"It wore a tie.","by":"A. Goose","source":"https://example.org/tie"}],
       "floors":[{"name":"B","title":"Basement","height":-9.0,"drawn":false},{"name":"1","title":"Floor 1","height":-4.8,"drawn":true},{"name":"2","title":"Floor 2","height":-0.6,"drawn":false},{"name":"3","title":"Floor 3","height":3.5,"drawn":true}],
       "parts":[{"osmId":"way/1","outline":[[-80.544,43.472],[-80.543,43.472],[-80.543,43.473],[-80.544,43.472]],"holes":[]}]}],
     "corridors":[{"building":"MC","floor":"3","points":[[-80.5436,43.4723],[-80.5435,43.4723],[-80.5435,43.4724]]},{"points":[[-80.5436,43.4723],[-80.5435,43.4723]]}],
     "dividers":[[[-80.544,43.472],[-80.544,43.473]]],
     "doors":[{"id":"MC-n1","building":"MC","name":"North main entrance","kind":"main","coordinate":[-80.5435,43.4729],
       "level":"1","floor":"2","accessible":true,"verified":false,"photos":[]},
      {"id":"MC-n2","building":"MC","name":"South exit","kind":"exit","coordinate":[-80.5436,43.4721],
       "level":null,"accessible":null,"verified":false,"photos":[
        {"path":"photos/MC-n2/a.jpg","by":"A. Goose","license":"CC BY 4.0","source":"https://example.org/a"}]}],
     "connections":[{"id":"conn-w1","buildings":["MC","QNC"],"kind":"bridge","name":"MC to QNC Walkway",
       "ends":[{"building":"MC","floors":["3"]},{"building":"QNC","floors":["2"]}],
       "verified":true,"closed":false,"paths":[{"points":[[-80.5440,43.4718],[-80.5441,43.4716]],"from":0,"to":1},
         {"points":[[-80.5440,43.4718],[-80.5442,43.4718]],"from":0,"to":null}]}],
     "popular":[{"kind":"building","id":"MC"},{"kind":"door","id":"MC-n1"}]}
    """

    @Test func decodesBuildingsWithLonLatRings() throws {
        let bundle = try CampusBundle.decode(Data(json.utf8))
        let mc = try #require(bundle.building(code: "MC"))
        #expect(mc.group == .core)
        #expect(mc.parts[0].outline[1] == .init(latitude: 43.472, longitude: -80.543))
        #expect(mc.label == .init(latitude: 43.4723, longitude: -80.5436))
        #expect(mc.color == "#A2006E")
        #expect(mc.facts == [.init(text: "It wore a tie.", by: "A. Goose", source: URL(string: "https://example.org/tie")!)])
    }

    @Test func decodesFloorsBottomToTop() throws {
        let mc = try #require(CampusBundle.decode(Data(json.utf8)).building(code: "MC"))
        #expect(mc.floors.map(\.name) == ["B", "1", "2", "3"])
        #expect(mc.floors.map(\.title) == ["Basement", "Floor 1", "Floor 2", "Floor 3"])
        #expect(mc.floorSummary == "Basement, 1–3")
        #expect(mc.shown == "3")
        #expect(mc.floor(named: "1")?.height == -4.8)
        #expect(mc.drawnFloors.map(\.name) == ["1", "3"])
    }

    @Test func decodesCorridorsAsLines() throws {
        let bundle = try CampusBundle.decode(Data(json.utf8))
        #expect(bundle.corridors.count == 2)
        #expect(bundle.corridors[0].building == "MC" && bundle.corridors[0].floor == "3")
        #expect(bundle.corridors[0].points.count == 3)
        #expect(bundle.corridors[0].points[0] == .init(latitude: 43.4723, longitude: -80.5436))
        #expect(bundle.corridors[1].building == nil, "lines that aren't on a known floor")
        #expect(bundle.dividers == [[.init(latitude: 43.472, longitude: -80.544), .init(latitude: 43.473, longitude: -80.544)]])
    }

    @Test func decodesDoorsAndLinksThemToBuildings() throws {
        let bundle = try CampusBundle.decode(Data(json.utf8))
        let mc = try #require(bundle.building(code: "MC"))
        #expect(bundle.doors(of: mc).map(\.id) == ["MC-n1", "MC-n2"])
        #expect(bundle.door(id: "MC-n1")?.floor == "2")
        let exit = try #require(bundle.door(id: "MC-n2"))
        #expect(exit.floor == nil)
        #expect(exit.kind == .exit)
        #expect(exit.level == nil && exit.accessible == nil)
        #expect(exit.coordinate == .init(latitude: 43.4721, longitude: -80.5436))
        #expect(exit.photos.map(\.path) == ["photos/MC-n2/a.jpg"])
        #expect(exit.photos.first?.license == "CC BY 4.0")
    }

    @Test func decodesConnections() throws {
        let bundle = try CampusBundle.decode(Data(json.utf8))
        let walkway = try #require(bundle.connections.first)
        #expect(walkway.buildings == ["MC", "QNC"])
        #expect(walkway.kind == .bridge)
        #expect(walkway.ends == [.init(building: "MC", floors: ["3"]), .init(building: "QNC", floors: ["2"])])
        #expect(walkway.paths[0].points == [.init(latitude: 43.4718, longitude: -80.5440), .init(latitude: 43.4716, longitude: -80.5441)])
        #expect(walkway.paths[0].from == 0 && walkway.paths[0].to == 1)
        #expect(walkway.paths[1].to == nil, "a junction belongs to no building")
    }

    @Test func decodesPopularPlaces() throws {
        let bundle = try CampusBundle.decode(Data(json.utf8))
        #expect(bundle.popular == [.building(code: "MC"), .door(id: "MC-n1")])
    }

    @Test func placeReferencesRoundTripThroughJSON() throws {
        let places: [PlaceReference] = [.building(code: "DC"), .door(id: "DC-n7")]
        let decoded = try JSONDecoder().decode([PlaceReference].self, from: JSONEncoder().encode(places))
        #expect(decoded == places)
    }

    @Test func rejectsOtherSchemaVersions() {
        let old = json.replacingOccurrences(of: "\"schemaVersion\":14", with: "\"schemaVersion\":9")
        #expect(throws: CampusBundle.LoadError.unsupportedSchema(9)) {
            try CampusBundle.decode(Data(old.utf8))
        }
    }

    @Test func compiledBundleInRepoLoads() throws {
        // build/CampusBundle exists after `make data`; skip quietly before that.
        let root = URL(filePath: #filePath).deletingLastPathComponent().appendingPathComponent("../../../../build/CampusBundle")
        guard FileManager.default.fileExists(atPath: root.appendingPathComponent("campus.json").path) else { return }
        let bundle = try CampusBundle.load(from: root)
        #expect(bundle.buildings.count == 64)
        #expect(bundle.buildings.allSatisfy { !$0.parts.isEmpty && $0.parts.allSatisfy { $0.outline.count >= 4 } })
        #expect(bundle.buildings.allSatisfy { !$0.floors.isEmpty })
        // Most have a story to tell, short enough for a card and with a page to read more on.
        #expect(bundle.buildings.count { !$0.facts.isEmpty } > 50)
        #expect(bundle.buildings.flatMap(\.facts).allSatisfy { !$0.by.isEmpty && $0.text.count < 260 && $0.source.scheme == "https" })
        // Basements are always "B".
        #expect(!bundle.buildings.contains { $0.floors.contains { $0.name == "0" } })
        #expect(bundle.doors.allSatisfy { bundle.building(code: $0.building) != nil })
        #expect(bundle.connections.allSatisfy { $0.buildings.allSatisfy { bundle.building(code: $0) != nil } })
        // Every building opens on a floor there's something to see on, and floors go up.
        #expect(bundle.buildings.allSatisfy { $0.floor(named: $0.shown)?.drawn == true })
        #expect(bundle.buildings.allSatisfy { building in zip(building.floors, building.floors.dropFirst()).allSatisfy { $0.height < $1.height } })
        #expect(bundle.doors.allSatisfy { door in door.floor.map { bundle.building(code: door.building)?.floor(named: $0) != nil } ?? true })
        // Every floor a connection meets exists, and is level with the one at its other end.
        for connection in bundle.connections {
            for end in connection.ends {
                #expect(end.floors.allSatisfy { name in bundle.building(code: end.building)?.floors.contains { $0.name == name } == true }, "\(connection.id)")
            }
            let heights = connection.ends.compactMap { end in end.floors.first.flatMap { bundle.building(code: end.building)?.floor(named: $0)?.height } }
            #expect((heights.max() ?? 0) - (heights.min() ?? 0) < 0.01, "\(connection.id)")
        }
        // Links are part of the white lines; a bridge or tunnel draws its own, unless
        // its route isn't known.
        #expect(bundle.corridors.allSatisfy { $0.points.count >= 2 })
        let drawn = bundle.connections.filter { $0.kind != .link }
        #expect(drawn.filter(\.paths.isEmpty).map(\.id) == ["conn-esc-eit-tunnel"])
        #expect(bundle.connections.filter { $0.kind == .link }.allSatisfy { $0.paths.isEmpty })
        // Every line joins the network: each end of a bridge or tunnel meets a corridor
        // or another bridge or tunnel, so none floats on its own.
        let plane = MapPlane(origin: bundle.origin)
        let lines = bundle.corridors.map(\.points) + drawn.flatMap { $0.paths.map(\.points) }
        func touchesAnotherLine(_ point: GeoCoordinate, excluding own: [GeoCoordinate]) -> Bool {
            lines.contains { line in
                line != own && zip(line, line.dropFirst()).contains { a, b in
                    PolygonGeometry.distanceToEdges([[plane.planar(a), plane.planar(b)]], plane.planar(point)) < 0.5
                }
            }
        }
        for connection in drawn {
            for path in connection.paths {
                for tip in [path.points[0], path.points[path.points.count - 1]] {
                    #expect(touchesAnotherLine(tip, excluding: path.points), "\(connection.id) at \(tip)")
                }
            }
        }
        // Buildings that touch get a hairline between them, but EV3 was built over part
        // of EV2, and that block has no line through it.
        #expect(!bundle.dividers.isEmpty)
        let rings = { (code: String) in bundle.building(code: code)?.parts.map { $0.outline.map(plane.planar) } ?? [] }
        let isInBoth = { (point: GeoCoordinate) in
            [rings("EV2"), rings("EV3")].allSatisfy { parts in parts.contains { PolygonGeometry.contains([$0], plane.planar(point)) } }
        }
        #expect(!bundle.dividers.contains { $0.contains(where: isInBoth) })
        // Every end of a drawn bridge or tunnel has a line ending there for its floor numbers.
        for connection in drawn where !connection.paths.isEmpty {
            for end in connection.ends.indices {
                #expect(connection.paths.contains { $0.from == end || $0.to == end }, "\(connection.id) end \(end)")
            }
        }
    }
}
