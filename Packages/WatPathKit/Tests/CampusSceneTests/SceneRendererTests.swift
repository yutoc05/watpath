#if canImport(Metal)
import CampusGeo
import Metal
import Testing

@testable import CampusScene

/// Draws the real campus, small. Skipped where there's no GPU or no compiled scene.
struct SceneRendererTests {
    private static let width = 98, height = 211

    private func alphas(_ frame: SceneRenderer.Frame) throws -> [UInt8]? {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return nil }
        let pixels = try SceneRenderer(scene: scene, device: device).image(of: frame, width: Self.width, height: Self.height)
        return stride(from: 3, to: pixels.count, by: 4).map { pixels[$0] }
    }

    @Test func theStreetMapShowsAroundTheCampusButNotThroughIt() throws {
        guard let alphas = try alphas(.init(camera: SceneCamera(projector(distance: 6_000)), reveal: 0)) else { return }
        #expect(alphas[0] == 0)
        #expect(alphas[Self.height / 2 * Self.width + Self.width / 2] == 255)
    }

    @Test func nothingShowsThroughThePathMap() throws {
        guard let alphas = try alphas(.init(camera: SceneCamera(projector(distance: 6_000)), reveal: 1)) else { return }
        #expect(alphas.allSatisfy { $0 == 255 })
    }

    @Test func everyKindOfTreeHasItsOwnShape() throws {
        let shape = TreeShape.build()
        #expect(shape.runs.allSatisfy { !$0.isEmpty && $0.count % 3 == 0 })
        #expect(zip(shape.runs, shape.runs.dropFirst()).allSatisfy { $0.upperBound == $1.lowerBound })
        #expect(shape.indices.count == 4 * (shape.runs.last?.upperBound ?? 0))
        if let scene = try compiledScene() { #expect(scene.trees.kinds.count == shape.runs.count) }
    }

    /// From straight above, walls are thinner than a pixel, and easy to draw at the wrong depth.
    @Test func wallsUnderARoofStayHidden() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device)
        // A bare stretch of the new mathematics building's roof, over walls set back underneath.
        let camera = SceneCamera(projector(distance: 200, over: SIMD2(45.7, 86.2)))
        let pixels = try renderer.image(of: .init(camera: camera, reveal: 0), width: Self.width, height: Self.height)
        let colors = (-6...6).flatMap { y in
            (-6...6).map { x in
                let start = 4 * ((Self.height / 2 + y) * Self.width + Self.width / 2 + x)
                return Array(pixels[start..<start + 4])
            }
        }
        #expect(Set(colors).count == 1)
    }

    /// A tower across the road stands whole in front of campus, and open ground is left to the map underneath.
    @Test func theCityAroundCampusStandsInFrontOfIt() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device)
        func color(at place: SIMD3<Double>, pitch: Double, city: Double = 1) throws -> [UInt8] {
            let projector = projector(distance: 500, heading: 265, pitch: pitch, over: SIMD2(place.x, place.y))
            let pixels = try renderer.image(of: .init(camera: SceneCamera(projector), reveal: 0, city: city), width: Self.width, height: Self.height)
            let point = try #require(projector.project(place))
            let start = 4 * (Int(point.y * Double(Self.height) / 844) * Self.width + Int(point.x * Double(Self.width) / 390))
            return Array(pixels[start..<start + 4])
        }
        // 18 storeys, on Lester Street.
        let roof = try color(at: SIMD3(927, -86, 64.8), pitch: 60)
        #expect(roof[3] == 255 && roof[0] > 200 && (roof[..<3].max() ?? 0) - (roof[..<3].min() ?? 0) < 8)
        #expect(try color(at: SIMD3(1006, -394, 0), pitch: 0)[3] == 0)
        #expect(try color(at: SIMD3(927, -86, 64.8), pitch: 0, city: 0)[3] == 0)
    }

    @Test func aTrainShowsAtTheStation() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), line = TrainLine(tracks: scene.tracks)
        let stop = line.tracks[0].point(at: line.tracks[0].stop), camera = SceneCamera(projector(distance: 200, over: stop))
        func image(_ trains: [Train], reveal: Double) throws -> [UInt8] {
            try renderer.image(of: .init(camera: camera, reveal: reveal, trains: trains), width: Self.width, height: Self.height)
        }
        for reveal in [0.0, 1] {
            #expect(try image([], reveal: reveal) != image(line.parked, reveal: reveal))
            // Not on the map yet.
            #expect(try image([], reveal: reveal) == image([Train(track: 0, distance: 0)], reveal: reveal))
        }
    }

    @Test func whatHidesTheWalkerDissolves() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), camera = SceneCamera(projector(distance: 130, pitch: 70))
        func image(_ walker: SIMD3<Double>?) throws -> [UInt8] {
            try renderer.image(of: .init(camera: camera, reveal: 0, walker: walker), width: Self.width, height: Self.height)
        }
        // MC's middle, with its towers standing in front.
        #expect(try image(nil) != image(SIMD3(5, 30, 0)))
    }

    @Test func theFloorTheWalkerIsOnStaysWhole() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice(),
              let building = scene.buildings.first(where: { $0.code == "MC" })
        else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), camera = SceneCamera(projector(distance: 60, pitch: 60))
        let floor = building.floors[building.shown].z
        func image(_ walker: SIMD3<Double>?) throws -> [UInt8] {
            try renderer.image(of: .init(camera: camera, reveal: 1, walker: walker), width: Self.width, height: Self.height)
        }
        #expect(try image(nil) == image(SIMD3(0, 0, floor)))
    }

    /// Pieces that might have holes are drawn another way, which mustn't show.
    @Test func theTwoWaysOfDrawingTheInsideMatch() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), camera = SceneCamera(projector(distance: 500, pitch: 45))
        func image(_ walker: SIMD3<Double>?) throws -> [UInt8] {
            try renderer.image(of: .init(camera: camera, reveal: 1, walker: walker), width: Self.width, height: Self.height)
        }
        // So high up that nothing is in the way, though every building near is checked.
        #expect(try image(nil) == image(SIMD3(0, 0, 60)))
    }

    @Test func aBuildingOpensAtTheFloorItsSetTo() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice(),
              let building = scene.buildings.firstIndex(where: { $0.code == "MC" }), scene.buildings[building].floors.count > 1
        else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), camera = SceneCamera(projector(distance: 500))
        func image(_ level: Double) throws -> [UInt8] {
            var cutaway = Cutaway(scene)
            cutaway[building] = level
            return try renderer.image(of: .init(camera: camera, reveal: 1, cutaway: cutaway), width: Self.width, height: Self.height)
        }
        let first = try image(0), second = try image(1)
        #expect(first != second)
        #expect(try image(0.5) != first && image(0.5) != second)
        #expect(try image(0) == first, "changing back leaves nothing behind")
    }
}
#endif
