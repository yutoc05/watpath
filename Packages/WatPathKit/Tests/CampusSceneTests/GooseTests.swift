import Foundation
import Testing

@testable import CampusScene

/// SplitMix64, so what's random is the same every time.
private struct Seeded: RandomNumberGenerator {
    var state: UInt64

    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}

struct GooseTests {
    private let habitat: SceneFile.Habitat = {
        let perches: [[Double]] = (0..<4).map { [Double($0) * 100, 50, 20, Double($0)] }
        var lawns: [[Double]] = [], ponds: [[Double]] = []
        // Lawns 40 m apart, with a pond at the end of every row.
        for y in stride(from: 0.0, to: 800, by: 40) {
            for x in stride(from: 0.0, to: 1_200, by: 40) { lawns.append([x, y, x < 400 ? 2.4 : 8]) }
            ponds.append([1_240, y, 8])
        }
        return SceneFile.Habitat(perches: perches, lawns: lawns, ponds: ponds, water: -1)
    }()

    private func scattered(_ seed: UInt64) -> [Goose] {
        var generator = Seeded(state: seed)
        return Geese.scattered(over: habitat, using: &generator)
    }

    private func distance(_ a: Goose, _ b: Goose) -> Float {
        let apart = a.place - b.place
        return (apart.x * apart.x + apart.y * apart.y).squareRoot()
    }

    /// The geese on the ground, by which are near each other.
    private func flocks(_ geese: [Goose]) -> [[Goose]] {
        geese.filter { $0.place.z <= 0 }.reduce(into: []) { flocks, goose in
            if let i = flocks.firstIndex(where: { $0.contains { distance($0, goose) < 20 } }) { flocks[i].append(goose) } else { flocks.append([goose]) }
        }
    }

    @Test func oneLooksOutFromTheCornerOfARoof() {
        for seed in 0..<50 {
            let high = scattered(UInt64(seed)).filter { $0.place.z > 0 }
            #expect(high.count == 1 && high[0].pose == .standing)
            #expect(habitat.perches.contains { Float($0[0]) == high[0].place.x && Float($0[3]) == high[0].heading })
        }
    }

    @Test func oneOnTheGroundHasOneLeg() {
        for seed in 0..<50 {
            let unlucky = scattered(UInt64(seed)).filter { $0.pose == .oneLegged }
            #expect(unlucky.count == 1 && unlucky[0].place.z == 0)
        }
    }

    @Test func flocksAreCommonButFarApart() {
        var sizes: [Int] = []
        for seed in 0..<50 {
            let geese = scattered(UInt64(seed)), flocks = flocks(geese)
            #expect(flocks.count == Geese.flocks)
            #expect(flocks.filter { $0[0].place.z < 0 }.count <= Geese.flocksAfloat)
            for (i, a) in geese.enumerated() {
                #expect(geese[(i + 1)...].allSatisfy { a.place.z > 0 || $0.place.z > 0 || distance(a, $0) >= Geese.elbowRoom })
            }
            sizes += flocks.map(\.count)
        }
        #expect(sizes.contains(1) && (6...8).contains(sizes.max() ?? 0))
        #expect(Double(sizes.filter { $0 > 1 }.count) / Double(sizes.count) > 0.6)
    }

    @Test func geeseOnTheWaterFloat() {
        let afloat = (0..<50).flatMap { scattered(UInt64($0)) }.filter { $0.place.z < 0 }
        #expect(!afloat.isEmpty && afloat.allSatisfy { $0.place.z == -1 && $0.pose == .resting })
    }

    @Test func theyMoveEveryTime() {
        #expect(scattered(1) == scattered(1))
        #expect(scattered(1) != scattered(2))
        #expect(Set((0..<50).compactMap { scattered(UInt64($0)).last?.place.x }).count == 4, "every perch gets its turn")
    }

    @Test func nowhereToBeMeansNoGeese() {
        var generator = Seeded(state: 1)
        #expect(Geese.scattered(over: .init(perches: [], lawns: [], ponds: [], water: 0), using: &generator).isEmpty)
    }

    @Test func onCampusEveryGooseIsWhereItCanBe() throws {
        guard let scene = try compiledScene() else { return }
        for seed in 0..<20 {
            var generator = Seeded(state: UInt64(seed))
            let geese = Geese.scattered(over: scene.geese, using: &generator)
            #expect(geese.count > Geese.flocks && geese.count < 60)
            for goose in geese where goose.place.z <= 0 {
                let spots = goose.place.z == 0 ? scene.geese.lawns : scene.geese.ponds
                #expect(spots.contains { spot in
                    let x = Double(goose.place.x) - spot[0], y = Double(goose.place.y) - spot[1]
                    return (x * x + y * y).squareRoot() <= spot[2] - 0.9
                })
            }
        }
    }
}
