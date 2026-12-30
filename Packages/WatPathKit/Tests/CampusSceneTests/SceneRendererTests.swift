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

    /// One pixel of the very first frame, so whatever is missing from it would have been seen missing.
    private func color(at place: SIMD3<Double>, pitch: Double = 0, reveal: Double = 0, floors: [String: Double] = [:], city: Double = 1, land: Double = 1) throws -> [UInt8]? {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return nil }
        let projector = projector(distance: 500, heading: 265, pitch: pitch, over: SIMD2(place.x, place.y))
        var cutaway = Cutaway(scene)
        for (code, level) in floors { cutaway[try #require(cutaway.index(of: code))] = level }
        let frame = SceneRenderer.Frame(camera: SceneCamera(projector), reveal: reveal, cutaway: cutaway, city: city, land: land)
        let pixels = try SceneRenderer(scene: scene, device: device).image(of: frame, width: Self.width, height: Self.height)
        let point = try #require(projector.project(place))
        let start = 4 * (Int(point.y * Double(Self.height) / 844) * Self.width + Int(point.x * Double(Self.width) / 390))
        return Array(pixels[start..<start + 4])
    }

    /// 18 storeys across the road, on Lester Street.
    /// The Path Map draws the same buildings as the Street Map does, only darker.
    @Test func aRoofBelowTheFloorShowingLooksAsItDoesFromOutside() throws {
        // Grass on top of the lower part of the quantum center.
        let grass = SIMD3(15.4, -106.7, 6.4)
        guard let scene = try compiledScene(), let qnc = scene.buildings.first(where: { $0.code == "QNC" }),
              let above = qnc.floors.firstIndex(where: { $0.z > grass.z }), let below = qnc.floors.lastIndex(where: { $0.z < grass.z }),
              let day = try color(at: grass), let night = try color(at: grass, reveal: 1, floors: ["QNC": Double(above)]),
              let cut = try color(at: grass, reveal: 1, floors: ["QNC": Double(below)])
        else { return }
        // Blue, green, red.
        #expect(day[1] > day[2] && day[2] > day[0])
        #expect(night[1] > night[2] && night[2] > night[0] && night[1] < day[1])
        #expect(cut[1] < max(cut[0], cut[2]), "it's gone where the building is cut below it")
    }

    @Test func theCityAroundCampusStandsInFrontOfIt() throws {
        guard let roof = try color(at: SIMD3(927, -86, 64.8), pitch: 60) else { return }
        #expect(roof[3] == 255 && roof[0] > 200 && (roof[..<3].max() ?? 0) - (roof[..<3].min() ?? 0) < 8)
        #expect(try color(at: SIMD3(927, -86, 64.8), city: 0, land: 0)?[3] == 0)
    }

    @Test func theGroundAroundCampusIsAlwaysThere() throws {
        guard let scene = try compiledScene() else { return }
        // Beside campus, by the lake, and a kilometer and a half east.
        let places: [SIMD3<Double>] = [SIMD3(1006, -394, 0), SIMD3(-1200, 900, 0), SIMD3(2400, -300, 0)]
        for place in places {
            if let ground = try color(at: place) { #expect(ground[3] == 255) }
        }
        // It fades into Apple's map at its edge, and from far away.
        if let half = try color(at: SIMD3(scene.zone.z - 175, -300, 0)) { #expect((110...145).contains(half[3])) }
        if let far = try color(at: SIMD3(1006, -394, 0), city: 0, land: 0) { #expect(far[3] == 0) }
    }

    /// Close up, most of the city is out of the picture, and costs nothing.
    @Test func theCityOutOfThePictureIsLeftOut() throws {
        guard let scene = try compiledScene() else { return }
        for (blocks, mesh) in [(scene.city.land, scene.meshes.land), (scene.city.neighbors, scene.meshes.neighbors)] {
            #expect(blocks.reduce(0) { $0 + $1.count } == mesh.indexCount)
            let camera = SceneCamera(projector(distance: 500, heading: 265, pitch: 65, over: SIMD2(1000, 0)))
            let seen = blocks.filter { block in
                let b = block.box.map(Float.init)
                return camera.canSee(Box(around: [SIMD3(b[0], b[1], 0), SIMD3(b[2], b[3], b[4])], margin: 0))
            }
            let share = Double(seen.reduce(0) { $0 + $1.count }) / Double(mesh.indexCount)
            print("seen: \(seen.reduce(0) { $0 + $1.count } / 3) of \(mesh.indexCount / 3) triangles")
            #expect(share > 0 && share < 0.4)
        }
    }

    @Test func everyNameAroundCampusHasItsPicture() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let atlas = try #require(NameAtlas(scene.names, device: device))
        #expect(atlas.instances.count == scene.names.count)
        #expect(atlas.instances.allSatisfy { $0.picture.min() >= 0 && $0.picture.max() <= 1 && $0.size.x > $0.size.y && $0.size.x < 200 })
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

    @Test func geeseStandOnRoofsAndLawnsUntilThePathMapOpens() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device)
        let perch = scene.geese.perches[0].map(Float.init), lawn = scene.geese.lawns[0].map(Float.init)
        for (place, pose) in [(SIMD3(perch[0], perch[1], perch[2]), Goose.Pose.standing), (SIMD3(lawn[0], lawn[1], 0), .oneLegged)] {
            let goose = Goose(place: place, heading: 1, size: 3, pose: pose)
            let camera = SceneCamera(projector(distance: 120, over: SIMD2(Double(place.x), Double(place.y))))
            func image(_ geese: [Goose], reveal: Double) throws -> [UInt8] {
                try renderer.image(of: .init(camera: camera, reveal: reveal, geese: geese), width: Self.width, height: Self.height)
            }
            #expect(try image([], reveal: 0) != image([goose], reveal: 0))
            #expect(try image([], reveal: 1) == image([goose], reveal: 1))
        }
    }

    @Test func everyPoseOfAGooseHasItsOwnShape() {
        let shape = GooseShape.build()
        #expect(shape.runs.count == Goose.Pose.allCases.count && shape.runs.allSatisfy { !$0.isEmpty && $0.count % 3 == 0 })
        #expect(shape.vertices.count == SceneFile.vertexStride * (shape.runs.last?.upperBound ?? 0))
        // It loses a leg, and nothing else.
        #expect(shape.runs[Goose.Pose.oneLegged.rawValue].count < shape.runs[Goose.Pose.standing.rawValue].count)
        #expect(shape.runs[Goose.Pose.oneLegged.rawValue].count > shape.runs[Goose.Pose.resting.rawValue].count)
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
