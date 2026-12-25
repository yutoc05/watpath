import CampusModel
import Foundation
import Testing

struct LandTests {
    private let bundle = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../../../build/CampusBundle").standardized

    @Test func readsWhatTheCompilerWrites() throws {
        let json = """
        {"zoom":14,"unit":16384,"west":4525,"north":5990,"east":4527,"south":5991,"land":"#F2EFE6",
         "areas":[{"color":"#C6E8A4","polygons":[[[0,0,10,0,10,10],[2,1,4,1,4,3]]]}],
         "streets":[[{"width":8.0,"color":"#FBFBFB","edge":"#E2DFD8","lines":[[0,0,5,5]]}],[]]}
        """
        let land = try JSONDecoder().decode(Land.self, from: Data(json.utf8))
        #expect(land.areas[0].polygons[0].count == 2 && land.streets[0][0].lines == [[0, 0, 5, 5]] && land.streets[1].isEmpty)
    }

    @Test func theCompiledGroundIsWhole() throws {
        guard FileManager.default.fileExists(atPath: bundle.appending(path: "land.json").path) else { return }
        let land = try Land.load(from: bundle)
        #expect(land.areas.allSatisfy { !$0.polygons.isEmpty } && land.streets.count == 2 && land.streets.allSatisfy { !$0.isEmpty })
        #expect(land.areas.flatMap(\.polygons).joined().allSatisfy { $0.count >= 6 && $0.count.isMultiple(of: 2) })
        #expect(land.streets.joined().flatMap(\.lines).allSatisfy { $0.count >= 4 && $0.count.isMultiple(of: 2) })
    }
}
