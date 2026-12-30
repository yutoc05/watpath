import CampusGeo
import Foundation
import Testing

@testable import CampusScene

let bundle = URL(filePath: #filePath).deletingLastPathComponent().appendingPathComponent("../../../../build/CampusBundle")

/// The compiled scene, or nil before the first `make data`, as CampusBundleTests has it.
func compiledScene() throws -> SceneFile? {
    guard FileManager.default.fileExists(atPath: bundle.appendingPathComponent("scene.bin").path) else { return nil }
    return try SceneFile.load(from: bundle)
}

struct SceneFileTests {
    private func file(version: UInt32 = SceneFile.supportedVersion, json: String, payload: Int = 0) -> Data {
        var data = Data("WPSC".utf8)
        for word in [version, UInt32(json.utf8.count), 0] { withUnsafeBytes(of: word.littleEndian) { data.append(contentsOf: $0) } }
        return data + Data(json.utf8) + Data(count: payload)
    }

    private func directory(treeBytes: Int, stairIndices: Int = 6, outsideIndices: Int = 9, track: String = "[[0,0],[0,100]]", perch: String = "[1,2,30.5,-1.5]") -> String {
        let empty = #"{"vertices":{"offset":0,"length":0},"indices":{"offset":0,"length":0},"vertexCount":0,"indexCount":0}"#
        let inside = #"{"vertices":{"offset":0,"length":0},"indices":{"offset":0,"length":0},"vertexCount":0,"indexCount":18}"#
        let outside = #"{"vertices":{"offset":0,"length":0},"indices":{"offset":0,"length":0},"vertexCount":0,"indexCount":9}"#
        let floors = #"[{"name":"2","z":-0.6,"own":{"start":0,"count":6}},{"name":"3","z":3.5,"own":{"start":6,"count":3}}]"#
        return #"{"meshes":{"ground":\#(empty),"outside":\#(outside),"surroundings":\#(empty),"inside":\#(inside),"land":\#(empty),"neighbors":\#(empty)},"looks":[],"#
            + #""buildings":[{"code":"MC","height":24.5,"roofs":[24.5,9],"shown":1,"outside":{"start":0,"count":\#(outsideIndices)},"floors":\#(floors),"stairs":[{"from":0,"start":12,"count":\#(stairIndices)}]}],"#
            + #""bridges":[{"id":"MC-QNC","z":3.5,"ends":[{"building":0,"floor":1}],"start":0,"count":3}],"patch":[[0,0],[1,0],[1,1]],"zone":[-9,-9,9,9],"names":[],"city":{"land":[],"neighbors":[]},"highest":80.4,"#
            + #""geese":{"perches":[\#(perch)],"lawns":[[5,6,8]],"ponds":[],"water":-1},"#
            + #""tracks":[{"name":"north","points":\#(track),"enter":10,"leave":90,"stop":50}],"trees":{"offset":0,"length":\#(treeBytes),"kinds":[0,\#(treeBytes / 16),0]}}"#
    }

    @Test func readsWhatItLists() throws {
        let scene = try SceneFile(file(json: directory(treeBytes: 16), payload: 16))
        #expect(scene.buildings[0].height == 24.5 && scene.buildings[0].roofs == [24.5, 9] && scene.highest == 80.4)
        #expect(scene.tracks.map(\.name) == ["north"] && scene.tracks[0].stop == 50)
        #expect(scene.geese.perches == [[1, 2, 30.5, -1.5]] && scene.geese.lawns == [[5, 6, 8]] && scene.geese.ponds.isEmpty)
        #expect(scene.treeBytes.count == 16 && scene.trees.count == 1 && scene.patch.count == 3)
        #expect(scene.buildings[0].floors.map(\.name) == ["2", "3"] && scene.buildings[0].floors[1].own == .init(start: 6, count: 3))
        #expect(scene.buildings[0].outside == .init(start: 0, count: 9))
        #expect(scene.buildings[0].stairs[0].run == .init(start: 12, count: 6))
        #expect(scene.bridges[0].ends == [.init(building: 0, floor: 1)])
    }

    @Test func refusesWhatItCannotRead() {
        #expect(throws: SceneFile.LoadError.notAScene) { try SceneFile(Data("not a scene, but long enough".utf8)) }
        #expect(throws: SceneFile.LoadError.unsupportedVersion(8)) { try SceneFile(file(version: 8, json: "{}")) }
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 16), payload: 8)) }
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0)).dropLast(20)) }
        // Trees that aren't all there.
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 20), payload: 20)) }
        // More of the inside than there is, or of the outside.
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0, stairIndices: 7))) }
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0, outsideIndices: 12))) }
        // A perch with no way to face.
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0, perch: "[1,2,30.5]"))) }
        // A track that goes nowhere.
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0, track: "[[0,0]]"))) }
    }

    @Test func theCampusHasEveryBuilding() throws {
        guard let scene = try compiledScene() else { return }
        #expect(scene.buildings.count == 64)
        #expect(scene.buildings.allSatisfy { (3...60).contains($0.height) && $0.roofs.max() ?? 0 <= $0.height })
        #expect(scene.names.count > 500 && scene.names.contains { $0.text == "UNIVERSITY AVE W" && $0.kind == .main })
        #expect(scene.patch.allSatisfy { $0.x > scene.zone.x + 600 && $0.x < scene.zone.z - 600 && $0.y > scene.zone.y + 600 && $0.y < scene.zone.w - 600 })
        #expect(scene.tracks.count == 2 && scene.highest >= scene.buildings.map(\.height).max() ?? 0)
        #expect(scene.buildings.allSatisfy { $0.floors.indices.contains($0.shown) && $0.floors[$0.shown].own.count > 0 && $0.outside.count > 0 })
        #expect(scene.buildings.allSatisfy { building in zip(building.floors, building.floors.dropFirst()).allSatisfy { $0.z < $1.z } })
        #expect(scene.geese.perches.count > 80 && scene.geese.lawns.count > 1_000 && scene.geese.ponds.count > 40)
        #expect(scene.trees.kinds.count == 3 && scene.trees.kinds.allSatisfy { $0 > 0 })
        for mesh in [scene.meshes.ground, scene.meshes.outside, scene.meshes.surroundings, scene.meshes.inside, scene.meshes.land, scene.meshes.neighbors] {
            #expect(mesh.vertices.length == mesh.vertexCount * SceneFile.vertexStride && mesh.indices.length == mesh.indexCount * 4)
        }
    }
}
