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

    @Test func whatHidesTheWalkerDissolves() throws {
        guard let scene = try compiledScene(), let device = MTLCreateSystemDefaultDevice() else { return }
        let renderer = try SceneRenderer(scene: scene, device: device), camera = SceneCamera(projector(distance: 130, pitch: 70))
        func image(_ walker: SIMD2<Double>?) throws -> [UInt8] {
            try renderer.image(of: .init(camera: camera, reveal: 0, walker: walker), width: Self.width, height: Self.height)
        }
        // MC's middle, with its towers standing in front.
        #expect(try image(nil) != image(SIMD2(5, 30)))
    }
}
#endif
