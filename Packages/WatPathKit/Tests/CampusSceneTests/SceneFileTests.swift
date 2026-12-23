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
    private func file(version: UInt32 = 1, json: String, payload: Int = 0) -> Data {
        var data = Data("WPSC".utf8)
        for word in [version, UInt32(json.utf8.count), 0] { withUnsafeBytes(of: word.littleEndian) { data.append(contentsOf: $0) } }
        return data + Data(json.utf8) + Data(count: payload)
    }

    private func directory(treeBytes: Int) -> String {
        let empty = #"{"vertices":{"offset":0,"length":0},"indices":{"offset":0,"length":0},"vertexCount":0,"indexCount":0}"#
        return #"{"meshes":{"ground":\#(empty),"outside":\#(empty),"surroundings":\#(empty),"inside":\#(empty)},"looks":[],"#
            + #""buildings":[{"code":"MC","height":24.5}],"patch":[[0,0],[1,0],[1,1]],"trees":{"offset":0,"length":\#(treeBytes),"count":1}}"#
    }

    @Test func readsWhatItLists() throws {
        let scene = try SceneFile(file(json: directory(treeBytes: 16), payload: 16))
        #expect(scene.height(of: "MC") == 24.5 && scene.height(of: "nowhere") == 0)
        #expect(scene.treeBytes.count == 16 && scene.patch.count == 3)
    }

    @Test func refusesWhatItCannotRead() {
        #expect(throws: SceneFile.LoadError.notAScene) { try SceneFile(Data("not a scene, but long enough".utf8)) }
        #expect(throws: SceneFile.LoadError.unsupportedVersion(9)) { try SceneFile(file(version: 9, json: "{}")) }
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 16), payload: 8)) }
        #expect(throws: SceneFile.LoadError.truncated) { try SceneFile(file(json: directory(treeBytes: 0)).dropLast(20)) }
    }

    @Test func theCampusHasEveryBuilding() throws {
        guard let scene = try compiledScene() else { return }
        #expect(scene.buildings.count == 38)
        #expect(scene.buildings.allSatisfy { (3...60).contains($0.height) })
        for mesh in [scene.meshes.ground, scene.meshes.outside, scene.meshes.surroundings, scene.meshes.inside] {
            #expect(mesh.vertices.length == mesh.vertexCount * SceneFile.vertexStride && mesh.indices.length == mesh.indexCount * 4)
        }
    }
}
