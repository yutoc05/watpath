#if canImport(Metal)
import CampusGeo
import Foundation
import Metal
import simd

/// Draws the 3D campus with Metal, from the outside or cut open. Cut open, a building is the same
/// one as from outside, dimmed, as far up as the floor that's showing. Only the floors showing
/// are drawn, and shadows only when that changes.
///
/// Not tied to an actor: `load` builds one away from the main thread, since compiling its
/// shaders would hold up launch, and hands it over.
public final class SceneRenderer {
    public struct Frame: Sendable, Equatable {
        public var camera: SceneCamera
        /// 0 is the outside, 1 the inside. In between, buildings are cut lower and lower.
        public var reveal: Double
        /// Index into the scene's buildings.
        public var selected: Int?
        /// Someone to keep in view, and how high they are: what stands in front of them dissolves.
        public var walker: SIMD3<Double>?
        /// Which floors show inside. Nil shows every building's usual one.
        public var cutaway: Cutaway?
        /// The trains on their way through.
        public var trains: [Train]
        public var geese: [Goose]
        /// How much of their height the buildings around campus have, and how solid the ground
        /// they're on is, both from 0 to 1.
        public var city: Double
        public var land: Double
        /// Pixels to a point, for text.
        public var scale: Double

        public init(camera: SceneCamera, reveal: Double, selected: Int? = nil, walker: SIMD3<Double>? = nil, cutaway: Cutaway? = nil, trains: [Train] = [], geese: [Goose] = [], city: Double = 1, land: Double = 1, scale: Double = 3) {
            self.camera = camera
            self.reveal = reveal
            self.selected = selected
            self.walker = walker
            self.cutaway = cutaway
            self.trains = trains
            self.geese = geese
            self.city = city
            self.land = land
            self.scale = scale
        }
    }

    public enum SetupError: Error {
        case unavailable(String)
    }

    private struct Uniforms {
        var view = matrix_identity_float4x4
        var sunOutside = matrix_identity_float4x4
        var sunInside = matrix_identity_float4x4
        var sun = SIMD4<Float>()
        var eye = SIMD4<Float>()
        var options = SIMD4<Float>()
        var walker = SIMD4<Float>()
    }

    /// How a stretch of the inside is drawn, or of a building's outside. `Slice` in Campus.msl.
    private struct Slice: Equatable {
        /// The height of its floor. Walls rise from there. For the outside, where it begins.
        var base: Float = 0
        /// How tall to draw the walls, against their modeled height.
        var rise: Float = 1
        /// The outside ends here, and stairs a little higher.
        var cut: Float = .greatestFiniteMagnitude
        /// Less than 1 while it's appearing.
        var presence: Float = 1
    }

    /// Part of the inside to draw, or of the outside.
    private struct Piece {
        var run: SceneFile.Run
        var slice: Slice
        /// Holds all of the building or bridge it's part of.
        var box: Box
    }

    /// Two ways to draw the same thing. A GPU skips whatever ends up hidden, but only if
    /// nothing drawn can have holes in it, so holes are kept to where there might be some.
    private struct Pair {
        let solid, holed: any MTLRenderPipelineState
    }

    /// How many of a run's indices are what. The rest, in the middle, are solid.
    private struct Layers {
        /// First: invisible, and hides stairs under the ground (scene_inside.py's `add_cover`).
        var covers = 0
        /// Last: the soft shade along the foot of a wall, blended over the floor.
        var shade = 0
    }

    private enum Layer { case cover, solid, shade }

    /// The city around campus. `Around` in Campus.msl.
    private struct Around {
        var edge: SIMD4<Float>
        /// Meters over which it fades into whatever is behind, at the edge.
        var fade: Float = 350
        var opacity: Float
    }

    /// One car of a train. `Car` in Campus.msl.
    private struct CarInstance {
        var place, forward: SIMD2<Float>
        var kind, distance, along, enter, leave: Float
        var padding: Float = 0
    }

    /// `Goose` in Campus.msl.
    private struct GooseInstance {
        var x, y, z, heading, size, pose: Float
    }

    private struct LookUniform {
        var wall, trim, glass, shape: SIMD4<Float>
    }

    private struct GPUMesh {
        let vertices: any MTLBuffer
        let indices: any MTLBuffer
        let count: Int
    }

    public static let sampleCount = 4
    /// Shadow maps are as long and narrow as the campus is, seen from the sun. The inside has
    /// less to show, and softer.
    private static let outsideShadowSize = (width: 8192, height: 4096), insideShadowSize = (width: 6144, height: 3072)
    /// Steps of a few centimeters, across a campus.
    private static let shadowFormat = MTLPixelFormat.depth16Unorm
    /// How far below a floor its building is cut off, in meters: scene_inside.py's `UNDER_FLOOR`.
    private static let underFloor: Float = 0.05
    /// Meters cleared around the walker, narrowing toward the camera.
    private static let clearing: Float = 7
    /// From the south-west and high, so the sides facing a north-up map are lit.
    private static let sun = simd_normalize(SIMD3<Float>(-0.52, -0.48, 0.92))
    /// The tallest thing the cut starts above, in meters.
    private let tallest: Float

    public let device: any MTLDevice
    private let queue: any MTLCommandQueue
    private let pixelFormat: MTLPixelFormat
    private let ground, outside, surroundings, inside, land, neighbors, treeShape, trainShape, gooseShape: GPUMesh
    private let zone: SIMD4<Float>
    private let landBlocks, neighborBlocks: [(run: Range<Int>, box: Box)]
    private let names: (atlas: NameAtlas, buffer: any MTLBuffer)?
    private let trees: any MTLBuffer
    /// The trees of each kind, one kind after another.
    private let treeRuns: [(shape: Range<Int>, trees: Range<Int>)]
    /// The goose's indices in each pose.
    private let gooseRuns: [Range<Int>]
    /// How many of the train's indices, the first ones, are the shade under it.
    private let trainShadeCount: Int
    private let trainLine: TrainLine
    private let looks: any MTLBuffer
    private let groundPipeline, landPipeline, fadePipeline, namePipeline, surroundingsPipeline, coverPipeline, shadePipeline, trainPipeline, trainShadePipeline, gooseShadePipeline: any MTLRenderPipelineState
    private let outsidePipeline, cutPipeline, insidePipeline, treePipeline, neighborPipeline, goosePipeline: Pair
    private let solidDepth, groundDepth, shadeDepth: any MTLDepthStencilState
    private let outsideShadow, insideShadow: any MTLTexture
    private let sunOutside, sunInside: simd_float4x4
    private let usual: Cutaway
    private let buildings: [SceneFile.Building]
    /// What each building and bridge stays within, inside, and each building from outside.
    private let buildingBoxes, bridgeBoxes, outsideBoxes: [Box]
    /// What's in the outside mesh other than buildings: bridges, and what else is overhead.
    private let overhead: [SceneFile.Run]
    /// The order each floor's own run is in, by where it starts.
    private let layers: [Int: Layers]
    private let bridges: [SceneFile.Bridge]
    private let campusCaster, cutCaster: any MTLRenderPipelineState
    /// What the inside's shadows were last drawn for.
    private var shadowed: Cutaway?
    private var targets: (color: any MTLTexture, depth: any MTLTexture)?

    /// Reads the scene and gets it ready to draw, off the main thread.
    @concurrent
    public static func load(from directory: URL) async throws -> sending (renderer: SceneRenderer, scene: SceneFile) {
        guard let device = MTLCreateSystemDefaultDevice() else { throw SetupError.unavailable("Metal") }
        let scene = try SceneFile.load(from: directory)
        return (try SceneRenderer(scene: scene, device: device), scene)
    }

    public init(scene: SceneFile, device: any MTLDevice, pixelFormat: MTLPixelFormat = .bgra8Unorm_srgb) throws {
        guard let queue = device.makeCommandQueue() else { throw SetupError.unavailable("command queue") }
        self.device = device
        self.queue = queue
        self.pixelFormat = pixelFormat

        func buffer(_ data: Data) throws -> any MTLBuffer {
            let made = data.withUnsafeBytes { $0.baseAddress.flatMap { device.makeBuffer(bytes: $0, length: data.count) } }
            guard let made else { throw SetupError.unavailable("buffer") }
            return made
        }
        func mesh(_ mesh: SceneFile.Mesh) throws -> GPUMesh {
            GPUMesh(vertices: try buffer(scene.bytes(mesh.vertices)), indices: try buffer(scene.bytes(mesh.indices)), count: mesh.indexCount)
        }
        ground = try mesh(scene.meshes.ground)
        outside = try mesh(scene.meshes.outside)
        surroundings = try mesh(scene.meshes.surroundings)
        land = try mesh(scene.meshes.land)
        neighbors = try mesh(scene.meshes.neighbors)
        zone = SIMD4(scene.zone)
        func blocks(_ blocks: [SceneFile.Block]) -> [(run: Range<Int>, box: Box)] {
            blocks.map { block in
                let b = block.box.map(Float.init)
                return (block.start..<block.start + block.count, Box(around: [SIMD3(b[0], b[1], 0), SIMD3(b[2], b[3], b[4])], margin: 0))
            }
        }
        landBlocks = blocks(scene.city.land)
        neighborBlocks = blocks(scene.city.neighbors)
        names = try NameAtlas(scene.names, device: device).map { ($0, try buffer($0.instances.withUnsafeBytes { Data($0) })) }
        let (indices, layers) = Self.layered(scene)
        inside = GPUMesh(vertices: try buffer(scene.bytes(scene.meshes.inside.vertices)), indices: try buffer(indices), count: scene.meshes.inside.indexCount)
        self.layers = layers
        (buildingBoxes, bridgeBoxes, outsideBoxes) = Self.boxes(scene)
        var overhead: [SceneFile.Run] = [], end = 0
        for run in scene.buildings.map(\.outside).sorted(by: { $0.start < $1.start }) + [SceneFile.Run(start: scene.meshes.outside.indexCount, count: 0)] {
            if run.start > end { overhead.append(SceneFile.Run(start: end, count: run.start - end)) }
            end = run.start + run.count
        }
        self.overhead = overhead
        let tree = TreeShape.build()
        treeShape = GPUMesh(vertices: try buffer(tree.vertices), indices: try buffer(tree.indices), count: tree.runs.last?.upperBound ?? 0)
        trees = try buffer(scene.treeBytes)
        var planted = 0
        treeRuns = zip(tree.runs, scene.trees.kinds).map { run, count in
            defer { planted += count }
            return (run, planted..<planted + count)
        }
        let goose = GooseShape.build()
        gooseShape = GPUMesh(vertices: try buffer(goose.vertices), indices: try buffer(goose.indices), count: goose.runs.last?.upperBound ?? 0)
        gooseRuns = goose.runs
        let train = TrainShape.build()
        trainShape = GPUMesh(vertices: try buffer(train.vertices), indices: try buffer(train.indices), count: train.count)
        trainShadeCount = train.shadeCount
        trainLine = TrainLine(tracks: scene.tracks)
        looks = try buffer(scene.looks.map { look in
            LookUniform(wall: Self.linear(look.wall), trim: Self.linear(look.trim), glass: Self.linear(look.glass), shape: SIMD4(look.window[0], look.window[1], Float(look.style), 0))
        }.withUnsafeBytes { Data($0) })
        usual = Cutaway(scene)
        buildings = scene.buildings
        bridges = scene.bridges
        tallest = Float(scene.buildings.map(\.height).max() ?? 40) + 4

        // Compiled on the device at launch, which needs no separate Metal toolchain to build.
        guard let url = Bundle.module.url(forResource: "Campus", withExtension: "msl", subdirectory: "Shaders") else { throw SetupError.unavailable("shaders") }
        let library = try device.makeLibrary(source: String(contentsOf: url, encoding: .utf8), options: nil)
        func pipeline(_ vertex: String, _ fragment: String?, blends: Bool = false, fades: Bool = false, holes: Bool = false, into depth: MTLPixelFormat = .depth32Float) throws -> any MTLRenderPipelineState {
            let descriptor = MTLRenderPipelineDescriptor()
            let constants = MTLFunctionConstantValues()
            withUnsafeBytes(of: holes) { constants.setConstantValue($0.baseAddress!, type: .bool, index: 0) }
            descriptor.vertexFunction = library.makeFunction(name: vertex)
            descriptor.fragmentFunction = try fragment.map { try library.makeFunction(name: $0, constantValues: constants) }
            descriptor.depthAttachmentPixelFormat = depth
            if depth == .depth32Float {
                descriptor.rasterSampleCount = Self.sampleCount
                descriptor.colorAttachments[0].pixelFormat = pixelFormat
                if fragment == nil { descriptor.colorAttachments[0].writeMask = [] }
                if blends || fades, let color = descriptor.colorAttachments[0] {
                    // Premultiplied. Fading only thins out what's there already.
                    color.isBlendingEnabled = true
                    color.sourceRGBBlendFactor = fades ? .zero : .one
                    color.sourceAlphaBlendFactor = fades ? .zero : .one
                    color.destinationRGBBlendFactor = fades ? .sourceColor : .oneMinusSourceAlpha
                    color.destinationAlphaBlendFactor = fades ? .sourceAlpha : .oneMinusSourceAlpha
                }
            }
            return try device.makeRenderPipelineState(descriptor: descriptor)
        }
        func pair(_ vertex: String, _ fragment: String) throws -> Pair {
            Pair(solid: try pipeline(vertex, fragment), holed: try pipeline(vertex, fragment, holes: true))
        }
        groundPipeline = try pipeline("campusVertex", "groundFragment", blends: true)
        landPipeline = try pipeline("campusVertex", "landFragment")
        fadePipeline = try pipeline("fadeVertex", "fadeFragment", fades: true)
        namePipeline = try pipeline("nameVertex", "nameFragment", blends: true)
        surroundingsPipeline = try pipeline("campusVertex", "surroundingsFragment")
        coverPipeline = try pipeline("campusVertex", nil)
        shadePipeline = try pipeline("campusVertex", "insideFragment", blends: true, holes: true)
        outsidePipeline = try pair("campusVertex", "outsideFragment")
        cutPipeline = try pair("outsideVertex", "outsideFragment")
        insidePipeline = try pair("campusVertex", "insideFragment")
        treePipeline = try pair("treeVertex", "treeFragment")
        neighborPipeline = try pair("campusVertex", "neighborFragment")
        goosePipeline = try pair("gooseVertex", "treeFragment")
        gooseShadePipeline = try pipeline("gooseShadeVertex", "gooseShadeFragment", blends: true)
        trainPipeline = try pipeline("trainVertex", "trainFragment")
        trainShadePipeline = try pipeline("trainVertex", "trainShadeFragment", blends: true)

        func depthState(_ compare: MTLCompareFunction, writes: Bool) throws -> any MTLDepthStencilState {
            let descriptor = MTLDepthStencilDescriptor()
            descriptor.depthCompareFunction = compare
            descriptor.isDepthWriteEnabled = writes
            guard let state = device.makeDepthStencilState(descriptor: descriptor) else { throw SetupError.unavailable("depth state") }
            return state
        }
        solidDepth = try depthState(.lessEqual, writes: true)
        // The ground is painted flat, layer over layer, before anything stands on it.
        groundDepth = try depthState(.always, writes: false)
        shadeDepth = try depthState(.lessEqual, writes: false)

        // Shadows: the scene and the sun never move, so one map each, drawn now.
        let sunView = Self.sunMatrix(around: scene.patch.map { SIMD2<Float>($0) }, height: Float(scene.highest))
        sunOutside = sunView
        sunInside = Self.sunMatrix(around: (buildingBoxes + bridgeBoxes + outsideBoxes).filter { !$0.isEmpty }.flatMap { box in
            [box.low, box.high].flatMap { a in [box.low, box.high].map { SIMD2(a.x, $0.y) } }
        }, height: tallest)
        func shadowMap(_ size: (width: Int, height: Int)) throws -> any MTLTexture {
            let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: Self.shadowFormat, width: size.width, height: size.height, mipmapped: false)
            descriptor.usage = [.renderTarget, .shaderRead]
            descriptor.storageMode = .private
            guard let texture = device.makeTexture(descriptor: descriptor) else { throw SetupError.unavailable("shadow map") }
            return texture
        }
        outsideShadow = try shadowMap(Self.outsideShadowSize)
        insideShadow = try shadowMap(Self.insideShadowSize)
        campusCaster = try pipeline("campusVertex", nil, into: Self.shadowFormat)
        cutCaster = try pipeline("outsideVertex", nil, into: Self.shadowFormat)
        let treeCaster = try pipeline("treeVertex", nil, into: Self.shadowFormat)
        guard let commands = queue.makeCommandBuffer() else { throw SetupError.unavailable("command buffer") }
        if let encoder = shadowEncoder(into: outsideShadow, sunView: sunView, commands) {
            encoder.setRenderPipelineState(campusCaster)
            Self.draw(outside, with: encoder)
            Self.draw(surroundings, with: encoder)
            encoder.setRenderPipelineState(treeCaster)
            drawTrees(rise: 1, with: encoder)
            encoder.endEncoding()
        }
        commands.commit()
    }

    private func shadowEncoder(into map: any MTLTexture, sunView: simd_float4x4, _ commands: any MTLCommandBuffer) -> (any MTLRenderCommandEncoder)? {
        let pass = MTLRenderPassDescriptor()
        pass.depthAttachment.texture = map
        pass.depthAttachment.loadAction = .clear
        pass.depthAttachment.storeAction = .store
        pass.depthAttachment.clearDepth = 1
        guard let encoder = commands.makeRenderCommandEncoder(descriptor: pass) else { return nil }
        encoder.setDepthStencilState(solidDepth)
        encoder.setDepthBias(1.5, slopeScale: 2, clamp: 0.01)
        var uniforms = Uniforms(view: sunView)
        encoder.setVertexBytes(&uniforms, length: MemoryLayout<Uniforms>.stride, index: 1)
        return encoder
    }

    /// What of the inside to draw: the floor each building shows, and the bridges that aren't over it.
    private func pieces(_ cutaway: Cutaway, rise: Float) -> [Piece] {
        var pieces: [Piece] = []
        for (index, building) in buildings.enumerated() where !building.floors.isEmpty {
            func add(_ run: SceneFile.Run, _ slice: Slice) {
                pieces.append(Piece(run: run, slice: slice, box: buildingBoxes[index]))
            }
            let (floor, change) = cutaway.position(index)
            let own = building.floors[floor]
            /// How far through the part of the change from `start` to `end` it is.
            func share(_ start: Double, _ end: Double) -> Float { Float(min(max((change - start) / (end - start), 0), 1)) }
            // Halfway up, the next floor closes over, its own walls rise, and this floor's go.
            let whole = Slice(base: Float(own.z), rise: rise, cut: Float(cutaway.top(index, rise: Double(rise))))
            var leaving = whole
            leaving.presence = 1 - share(0.8, 0.95)
            add(own.own, leaving)
            for stairs in building.stairs where stairs.from == floor || stairs.from == floor - 1 {
                add(stairs.run, stairs.from == floor ? whole : leaving)
            }
            if change > 0 {
                let next = building.floors[floor + 1]
                let arriving = Slice(base: Float(next.z), rise: rise * max(share(0.5, 1), 0.02), cut: whole.cut, presence: Self.arrival(change))
                add(next.own, arriving)
                for stairs in building.stairs where stairs.from == floor + 1 {
                    add(stairs.run, arriving)
                }
            }
        }
        for (bridge, box) in zip(bridges, bridgeBoxes) {
            let slice = Slice(base: Float(bridge.z), rise: rise, presence: Float(cutaway.presence(joining: bridge.ends)))
            pieces.append(Piece(run: bridge.run, slice: slice, box: box))
        }
        return pieces.filter { $0.run.count > 0 && $0.slice.presence > 0 }
    }

    /// How much there is of the next floor up, that far through the change to it. The storey under
    /// it comes with it: walls have no inside, and so never show without a floor over them.
    private static func arrival(_ change: Double) -> Float {
        Float(min(max((change - 0.45) / 0.35, 0), 1))
    }

    /// What there is of the outside while nothing stands above `cut`, but whole up to the floors showing.
    private func shells(_ cutaway: Cutaway, cut: Float) -> [Piece] {
        var pieces: [Piece] = []
        for (index, building) in buildings.enumerated() where !building.floors.isEmpty {
            func add(from low: Float, to high: Float, presence: Float = 1) {
                guard high > max(low, 0) else { return }
                var box = outsideBoxes[index]
                box.high.z = min(box.high.z, high)
                pieces.append(Piece(run: building.outside, slice: Slice(base: low, cut: high, presence: presence), box: box))
            }
            let (floor, change) = cutaway.position(index)
            let ends = building.floors[floor...].prefix(2).map { Float($0.z) - Self.underFloor }
            let whole = max(ends[0], cut)
            add(from: -.greatestFiniteMagnitude, to: whole)
            if change > 0, ends[1] > whole, Self.arrival(change) > 0 { add(from: whole, to: ends[1], presence: Self.arrival(change)) }
        }
        if cut > 0 {
            pieces += overhead.map { Piece(run: $0, slice: Slice(base: -.greatestFiniteMagnitude, cut: cut), box: Box()) }
        }
        return pieces
    }

    private func drawOutside(_ pieces: [Piece], with encoder: any MTLRenderCommandEncoder) {
        encoder.setVertexBuffer(outside.vertices, offset: 0, index: 0)
        for piece in pieces {
            var slice = piece.slice
            encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
            encoder.setFragmentBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
            encoder.drawIndexedPrimitives(type: .triangle, indexCount: piece.run.count, indexType: .uint32, indexBuffer: outside.indices, indexBufferOffset: 4 * piece.run.start)
        }
    }

    private func drawInside(_ layer: Layer, of pieces: [Piece], with encoder: any MTLRenderCommandEncoder) {
        encoder.setVertexBuffer(inside.vertices, offset: 0, index: 0)
        for piece in pieces {
            let run = piece.run, layers = layers[run.start] ?? Layers()
            let (start, count) = switch layer {
            case .cover: (run.start, layers.covers)
            case .solid: (run.start + layers.covers, run.count - layers.covers - layers.shade)
            case .shade: (run.start + run.count - layers.shade, layers.shade)
            }
            guard count > 0 else { continue }
            var slice = piece.slice
            encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
            encoder.setFragmentBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
            encoder.drawIndexedPrimitives(type: .triangle, indexCount: count, indexType: .uint32, indexBuffer: inside.indices, indexBufferOffset: 4 * start)
        }
    }

    /// Draws a frame into `texture`. Where there's no campus it stays clear, so whatever is
    /// behind shows through, until the reveal darkens it. Returns the work, already submitted.
    @discardableResult
    public func draw(_ frame: Frame, into texture: any MTLTexture) -> (any MTLCommandBuffer)? {
        guard let targets = targets(for: texture), let commands = queue.makeCommandBuffer() else { return nil }
        let reveal = Float(min(max(frame.reveal, 0), 1))
        let cutaway = frame.cutaway ?? usual
        if reveal > 0, shadowed != cutaway, let encoder = shadowEncoder(into: insideShadow, sunView: sunInside, commands) {
            encoder.setRenderPipelineState(campusCaster)
            drawInside(.solid, of: pieces(cutaway, rise: 1), with: encoder)
            encoder.setRenderPipelineState(cutCaster)
            drawOutside(shells(cutaway, cut: 0), with: encoder)
            encoder.endEncoding()
            shadowed = cutaway
        }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = targets.color
        pass.colorAttachments[0].resolveTexture = texture
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .multisampleResolve
        let night = Double(reveal)
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0.0105 * night, green: 0.0110 * night, blue: 0.0190 * night, alpha: night)
        pass.depthAttachment.texture = targets.depth
        pass.depthAttachment.loadAction = .clear
        pass.depthAttachment.storeAction = .dontCare
        pass.depthAttachment.clearDepth = 1
        var uniforms = Uniforms(
            view: simd_float4x4(frame.camera.columns[0], frame.camera.columns[1], frame.camera.columns[2], frame.camera.columns[3]),
            sunOutside: sunOutside,
            sunInside: sunInside,
            sun: SIMD4(Self.sun, 0),
            eye: SIMD4(frame.camera.eye, 1),
            options: SIMD4(reveal, tallest * pow(1 - reveal, 1.6), Float(frame.selected ?? -1), 0),
            // Aimed at the middle of the goose rather than at its feet.
            walker: frame.walker.map { SIMD4(Float($0.x), Float($0.y), Float($0.z) + 3, Self.clearing) } ?? .zero
        )
        guard let encoder = commands.makeRenderCommandEncoder(descriptor: pass) else { return nil }
        encoder.setVertexBytes(&uniforms, length: MemoryLayout<Uniforms>.stride, index: 1)
        encoder.setFragmentBytes(&uniforms, length: MemoryLayout<Uniforms>.stride, index: 1)
        encoder.setFragmentBuffer(looks, offset: 0, index: 3)
        encoder.setFragmentTexture(outsideShadow, index: 0)
        encoder.setFragmentTexture(insideShadow, index: 1)
        encoder.setCullMode(.back)
        encoder.setFrontFacing(.counterClockwise)

        encoder.setDepthStencilState(groundDepth)
        if reveal < 1, frame.land > 0 {
            encoder.setRenderPipelineState(landPipeline)
            Self.draw(land, only: landBlocks, seenBy: frame.camera, with: encoder)
            // All of it at once, since it's in layers. The map behind comes through at the edge.
            var around = Around(edge: zone, opacity: Float(min(frame.land, 1)))
            encoder.setVertexBytes(&around, length: MemoryLayout<Around>.stride, index: 5)
            encoder.setFragmentBytes(&around, length: MemoryLayout<Around>.stride, index: 5)
            encoder.setRenderPipelineState(fadePipeline)
            encoder.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4)
        }
        encoder.setRenderPipelineState(groundPipeline)
        Self.draw(ground, with: encoder)

        encoder.setDepthStencilState(solidDepth)
        // What stands between the camera and the walker dissolves, as does a floor arriving.
        let sight = frame.walker.map { Box(around: [frame.camera.eye, SIMD3<Float>($0)], margin: Self.clearing) }
        func hasHoles(_ piece: Piece) -> Bool { piece.slice.presence < 1 || sight?.touches(piece.box) == true }
        if reveal > 0 {
            let seen = pieces(cutaway, rise: frame.camera.wallScale).filter { frame.camera.canSee($0.box) }
            // The two sides of an outer wall are in the same place: the outside wins. (Pulling the
            // outside forward instead would bring walls seen edge-on through the roofs over them.)
            encoder.setDepthBias(2, slopeScale: 1, clamp: 0)
            encoder.setRenderPipelineState(coverPipeline)
            drawInside(.cover, of: seen, with: encoder)
            encoder.setRenderPipelineState(insidePipeline.solid)
            drawInside(.solid, of: seen.filter { !hasHoles($0) }, with: encoder)
            encoder.setRenderPipelineState(insidePipeline.holed)
            drawInside(.solid, of: seen.filter(hasHoles), with: encoder)
            encoder.setRenderPipelineState(shadePipeline)
            drawInside(.shade, of: seen, with: encoder)
            encoder.setDepthBias(0, slopeScale: 0, clamp: 0)
            let shells = shells(cutaway, cut: uniforms.options.y).filter { $0.box.isEmpty || frame.camera.canSee($0.box) }
            encoder.setRenderPipelineState(cutPipeline.solid)
            drawOutside(shells.filter { !hasHoles($0) }, with: encoder)
            encoder.setRenderPipelineState(cutPipeline.holed)
            drawOutside(shells.filter(hasHoles), with: encoder)
        }
        if reveal < 1 {
            if reveal == 0 {
                encoder.setRenderPipelineState(frame.walker != nil ? outsidePipeline.holed : outsidePipeline.solid)
                drawOutside([Piece(run: SceneFile.Run(start: 0, count: outside.count), slice: Slice(), box: Box())], with: encoder)
            }
            encoder.setRenderPipelineState(frame.walker != nil ? treePipeline.holed : treePipeline.solid)
            drawTrees(rise: 1 - reveal, with: encoder)
            drawGeese(frame.geese, slice: Slice(rise: 1 - reveal, cut: uniforms.options.y), pipeline: frame.walker != nil ? goosePipeline.holed : goosePipeline.solid, seenBy: frame.camera, with: encoder)
            if frame.city > 0 {
                encoder.setRenderPipelineState(frame.walker != nil ? neighborPipeline.holed : neighborPipeline.solid)
                Self.draw(neighbors, only: neighborBlocks, seenBy: frame.camera, rise: (1 - reveal) * Float(frame.city), with: encoder)
            }
        }
        encoder.setRenderPipelineState(surroundingsPipeline)
        Self.draw(surroundings, rise: max(1 - reveal, 0.06), with: encoder)
        drawTrains(frame.trains, with: encoder)
        if reveal < 0.5, frame.land > 0, let names {
            var screen = SIMD4(Float(texture.width), Float(texture.height), Float(frame.scale), Float(min(frame.land, 1)) * (1 - 2 * reveal))
            encoder.setDepthStencilState(shadeDepth)
            encoder.setCullMode(.none)
            encoder.setRenderPipelineState(namePipeline)
            encoder.setVertexBuffer(names.buffer, offset: 0, index: 0)
            encoder.setVertexBytes(&screen, length: MemoryLayout<SIMD4<Float>>.stride, index: 5)
            encoder.setFragmentTexture(names.atlas.texture, index: 2)
            encoder.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4, instanceCount: names.atlas.instances.count)
        }
        encoder.endEncoding()
        commands.commit()
        return commands
    }

    private func drawTrains(_ trains: [Train], with encoder: any MTLRenderCommandEncoder) {
        let cars = trains.flatMap { train in
            let track = trainLine.tracks[train.track]
            return trainLine.cars(of: train).map { car in
                CarInstance(
                    place: car.middle, forward: car.forward, kind: car.kind.rawValue,
                    distance: Float(car.distance), along: car.isReversed ? -1 : 1, enter: Float(track.enter), leave: Float(track.leave)
                )
            }
        }
        guard !cars.isEmpty else { return }
        encoder.setVertexBuffer(trainShape.vertices, offset: 0, index: 0)
        encoder.setVertexBytes(cars, length: cars.count * MemoryLayout<CarInstance>.stride, index: 4)
        for (pipeline, depth, run) in [(trainShadePipeline, shadeDepth, 0..<trainShadeCount), (trainPipeline, solidDepth, trainShadeCount..<trainShape.count)] {
            encoder.setRenderPipelineState(pipeline)
            encoder.setDepthStencilState(depth)
            encoder.drawIndexedPrimitives(type: .triangle, indexCount: run.count, indexType: .uint32, indexBuffer: trainShape.indices, indexBufferOffset: 4 * run.lowerBound, instanceCount: cars.count)
        }
    }

    /// Draws a frame off screen and waits for it, for previews and tests.
    public func image(of frame: Frame, width: Int, height: Int) throws -> [UInt8] {
        let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: pixelFormat, width: width, height: height, mipmapped: false)
        descriptor.usage = [.renderTarget, .shaderRead]
        descriptor.storageMode = .shared
        guard let texture = device.makeTexture(descriptor: descriptor) else { throw SetupError.unavailable("texture") }
        let submitted = draw(frame, into: texture)
        submitted?.waitUntilCompleted()
        if let error = submitted?.error { throw error }
        var bytes = [UInt8](repeating: 0, count: width * height * 4)
        texture.getBytes(&bytes, bytesPerRow: width * 4, from: MTLRegionMake2D(0, 0, width, height), mipmapLevel: 0)
        return bytes
    }

    private static func draw(_ mesh: GPUMesh, only blocks: [(run: Range<Int>, box: Box)], seenBy camera: SceneCamera, rise: Float = 1, with encoder: any MTLRenderCommandEncoder) {
        var slice = Slice(rise: rise)
        encoder.setVertexBuffer(mesh.vertices, offset: 0, index: 0)
        encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
        for block in blocks where camera.canSee(block.box) {
            encoder.drawIndexedPrimitives(type: .triangle, indexCount: block.run.count, indexType: .uint32, indexBuffer: mesh.indices, indexBufferOffset: 4 * block.run.lowerBound)
        }
    }

    private static func draw(_ mesh: GPUMesh, rise: Float = 1, with encoder: any MTLRenderCommandEncoder) {
        var slice = Slice(rise: rise)
        encoder.setVertexBuffer(mesh.vertices, offset: 0, index: 0)
        encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
        encoder.drawIndexedPrimitives(type: .triangle, indexCount: mesh.count, indexType: .uint32, indexBuffer: mesh.indices, indexBufferOffset: 0)
    }

    private func drawTrees(rise: Float, with encoder: any MTLRenderCommandEncoder) {
        var slice = Slice(rise: rise)
        encoder.setVertexBuffer(treeShape.vertices, offset: 0, index: 0)
        encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
        for run in treeRuns where !run.trees.isEmpty {
            encoder.setVertexBuffer(trees, offset: run.trees.lowerBound * SceneFile.Trees.stride, index: 4)
            encoder.drawIndexedPrimitives(
                type: .triangle, indexCount: run.shape.count, indexType: .uint32, indexBuffer: treeShape.indices,
                indexBufferOffset: 4 * run.shape.lowerBound, instanceCount: run.trees.count
            )
        }
    }

    /// The slice shrinks them, and takes the one on a roof down with the cut.
    private func drawGeese(_ geese: [Goose], slice: Slice, pipeline: any MTLRenderPipelineState, seenBy camera: SceneCamera, with encoder: any MTLRenderCommandEncoder) {
        let seen = geese.filter { camera.canSee(Box(around: [$0.place], margin: $0.size * 1.5)) }
        guard !seen.isEmpty else { return }
        func instances(_ geese: [Goose]) -> [GooseInstance] {
            geese.map { GooseInstance(x: $0.place.x, y: $0.place.y, z: $0.place.z, heading: $0.heading, size: $0.size, pose: Float($0.pose.rawValue)) }
        }
        var slice = slice
        encoder.setVertexBytes(&slice, length: MemoryLayout<Slice>.stride, index: 2)
        // The outside's shadow map is too coarse for them. The one on a roof stands at its very
        // edge, with nowhere for a shadow to fall.
        let shades = instances(seen.filter { $0.place.z <= 0 })
        if !shades.isEmpty {
            encoder.setRenderPipelineState(gooseShadePipeline)
            encoder.setDepthStencilState(shadeDepth)
            encoder.setVertexBytes(shades, length: shades.count * MemoryLayout<GooseInstance>.stride, index: 4)
            encoder.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4, instanceCount: shades.count)
            encoder.setDepthStencilState(solidDepth)
        }
        encoder.setRenderPipelineState(pipeline)
        encoder.setVertexBuffer(gooseShape.vertices, offset: 0, index: 0)
        for (pose, run) in zip(Goose.Pose.allCases, gooseRuns) {
            let posed = instances(seen.filter { $0.pose == pose })
            guard !posed.isEmpty else { continue }
            encoder.setVertexBytes(posed, length: posed.count * MemoryLayout<GooseInstance>.stride, index: 4)
            encoder.drawIndexedPrimitives(type: .triangle, indexCount: run.count, indexType: .uint32, indexBuffer: gooseShape.indices, indexBufferOffset: 4 * run.lowerBound, instanceCount: posed.count)
        }
    }

    private func targets(for texture: any MTLTexture) -> (color: any MTLTexture, depth: any MTLTexture)? {
        if let targets, targets.color.width == texture.width, targets.color.height == texture.height { return targets }
        func make(_ format: MTLPixelFormat) -> (any MTLTexture)? {
            let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: format, width: texture.width, height: texture.height, mipmapped: false)
            descriptor.textureType = .type2DMultisample
            descriptor.sampleCount = Self.sampleCount
            descriptor.usage = .renderTarget
            // Apple GPUs resolve in tile memory, so these never need real memory.
            descriptor.storageMode = device.supportsFamily(.apple1) ? .memoryless : .private
            return device.makeTexture(descriptor: descriptor)
        }
        guard let color = make(pixelFormat), let depth = make(.depth32Float) else { return nil }
        targets = (color, depth)
        return targets
    }

    /// The inside's indices, with each floor's sorted into layers. Everything else inside is solid.
    private static func layered(_ scene: SceneFile) -> (indices: Data, layers: [Int: Layers]) {
        var indices = Data(scene.bytes(scene.meshes.inside.indices)), layers: [Int: Layers] = [:]
        scene.bytes(scene.meshes.inside.vertices).withUnsafeBytes { vertices in
            indices.withUnsafeMutableBytes { bytes in
                let indices = bytes.bindMemory(to: UInt32.self)
                func layer(_ triangle: Int) -> Layer {
                    let corners = (0..<3).map { Int(indices[triangle + $0]) * SceneFile.vertexStride }
                    if vertices[corners[0] + SceneFile.kindOffset] == SceneFile.cover { return .cover }
                    return corners.allSatisfy { vertices[$0 + SceneFile.alphaOffset] == 255 } ? .solid : .shade
                }
                for run in scene.buildings.flatMap({ $0.floors.map(\.own) }) {
                    var sorted: [Layer: [UInt32]] = [:]
                    for triangle in stride(from: run.start, to: run.start + run.count, by: 3) {
                        sorted[layer(triangle), default: []] += indices[triangle..<triangle + 3]
                    }
                    let covers = sorted[.cover] ?? [], shade = sorted[.shade] ?? []
                    for (offset, index) in (covers + (sorted[.solid] ?? []) + shade).enumerated() { indices[run.start + offset] = index }
                    layers[run.start] = Layers(covers: covers.count, shade: shade.count)
                }
            }
        }
        return (indices, layers)
    }

    private static func boxes(_ scene: SceneFile) -> (buildings: [Box], bridges: [Box], outsides: [Box]) {
        func boxes(_ mesh: SceneFile.Mesh, _ parts: [[SceneFile.Run]]) -> [Box] {
            scene.bytes(mesh.vertices).withUnsafeBytes { vertices in
                scene.bytes(mesh.indices).withUnsafeBytes { indices in
                    parts.map { runs in
                        var box = Box()
                        for place in runs.flatMap({ $0.start..<$0.start + $0.count }) {
                            let vertex = Int(indices.loadUnaligned(fromByteOffset: 4 * place, as: UInt32.self)) * SceneFile.vertexStride
                            func value(_ axis: Int) -> Float { vertices.loadUnaligned(fromByteOffset: vertex + 4 * axis, as: Float.self) }
                            box.include(SIMD3(value(0), value(1), value(2)))
                        }
                        return box
                    }
                }
            }
        }
        /// Walls can be drawn taller than they're modeled.
        func grown(_ box: Box) -> Box {
            var box = box
            box.high.z += Float(Cutaway.wall)
            return box
        }
        return (
            boxes(scene.meshes.inside, scene.buildings.map { $0.floors.map(\.own) + $0.stairs.map(\.run) }).map(grown),
            boxes(scene.meshes.inside, scene.bridges.map { [$0.run] }).map(grown),
            boxes(scene.meshes.outside, scene.buildings.map { [$0.outside] })
        )
    }

    private static func linear(_ color: [Float]) -> SIMD4<Float> {
        SIMD4(powf(color[0] / 255, 2.2), powf(color[1] / 255, 2.2), powf(color[2] / 255, 2.2), 1)
    }

    /// An orthographic view from the sun that just holds everything over some points on the ground,
    /// turned so that they take up as little room as they can, with the long side across.
    private static func sunMatrix(around points: [SIMD2<Float>], height: Float) -> simd_float4x4 {
        let across = simd_normalize(simd_cross(SIMD3(0, 0, 1), sun)), along = simd_cross(sun, across)
        let corners = points.flatMap { [SIMD3($0, 0), SIMD3($0, height)] }
        func fit(_ degrees: Float) -> (low: SIMD3<Float>, high: SIMD3<Float>, axes: [SIMD3<Float>]) {
            let turn = degrees * .pi / 180
            let axes = [across * cos(turn) + along * sin(turn), along * cos(turn) - across * sin(turn), sun]
            let places = corners.map { p in SIMD3(simd_dot(p, axes[0]), simd_dot(p, axes[1]), simd_dot(p, axes[2])) }
            return (places.reduce(SIMD3(repeating: .infinity), simd_min), places.reduce(SIMD3(repeating: -.infinity), simd_max), axes)
        }
        let fits = stride(from: Float(0), to: 180, by: 3).map(fit).filter { $0.high.x - $0.low.x >= $0.high.y - $0.low.y }
        let best = fits.min { a, b in
            (a.high.x - a.low.x) * (a.high.y - a.low.y) < (b.high.x - b.low.x) * (b.high.y - b.low.y)
        } ?? fit(0)
        let size = best.high - best.low, middle = (best.high + best.low) / 2
        let rows = [
            SIMD4(best.axes[0] * (2 / size.x), -middle.x * 2 / size.x),
            SIMD4(best.axes[1] * (2 / size.y), -middle.y * 2 / size.y),
            // Nearest the sun is 0.
            SIMD4(-sun / size.z, best.high.z / size.z),
            SIMD4<Float>(0, 0, 0, 1),
        ]
        return simd_float4x4(rows: rows)
    }
}

/// Every kind of tree, one after another in one mesh: a lumpy round one, a conifer, and a bush.
enum TreeShape {
    /// `runs` are the indices of each kind.
    static func build() -> (vertices: Data, indices: Data, runs: [Range<Int>]) {
        var vertices = Data(), indices: [UInt32] = [], count: UInt32 = 0
        func triangle(_ corners: [SIMD3<Float>], center: SIMD3<Float>?, color: SIMD3<UInt8>, leaf: Bool) {
            let face = simd_normalize(simd_cross(corners[1] - corners[0], corners[2] - corners[0]))
            for corner in corners {
                // Halfway between faceted and round.
                let normal = center.map { simd_normalize(face * 0.7 + simd_normalize(corner - $0)) } ?? face
                withUnsafeBytes(of: (corner.x, corner.y, corner.z)) { vertices.append(contentsOf: $0) }
                vertices.append(contentsOf: [normal.x, normal.y, normal.z].map { UInt8(bitPattern: Int8($0 * 127)) } + [0])
                vertices.append(contentsOf: [color.x, color.y, color.z, 255])
                withUnsafeBytes(of: (Float(0), Float(0))) { vertices.append(contentsOf: $0) }
                vertices.append(contentsOf: [0, 255, leaf ? 255 : 0, 0])
                indices.append(count)
                count += 1
            }
        }
        func cone(radius: Float, bottom: Float, top: Float, topRadius: Float = 0, sides: Int, color: SIMD3<UInt8>, leaf: Bool) {
            for i in 0..<sides {
                let a = Float(i) / Float(sides) * 2 * .pi, b = Float(i + 1) / Float(sides) * 2 * .pi
                let p = SIMD3(cos(a) * radius, sin(a) * radius, bottom), q = SIMD3(cos(b) * radius, sin(b) * radius, bottom)
                let r = SIMD3(cos(a) * topRadius, sin(a) * topRadius, top), s = SIMD3(cos(b) * topRadius, sin(b) * topRadius, top)
                triangle([p, q, r], center: nil, color: color, leaf: leaf)
                if topRadius > 0 { triangle([q, s, r], center: nil, color: color, leaf: leaf) }
            }
        }
        let bark = SIMD3<UInt8>(134, 104, 82), leaves = SIMD3<UInt8>(124, 178, 88), needles = SIMD3<UInt8>(84, 140, 96)
        cone(radius: 0.38, bottom: 0, top: 2.6, topRadius: 0.24, sides: 5, color: bark, leaf: false)
        for (center, radius) in [(SIMD3<Float>(0, 0, 5.0), Float(2.9)), (SIMD3(1.5, 0.5, 3.9), 1.9), (SIMD3(-1.3, -1.0, 4.2), 2.0)] {
            for face in icosphere() {
                let corners = face.map { p in center + p * radius * SIMD3(1, 1, 0.92) * (0.94 + 0.10 * sin(p.x * 5 + p.y * 3 + center.x)) }
                triangle(corners, center: center, color: leaves, leaf: true)
            }
        }
        let round = indices.count
        cone(radius: 0.32, bottom: 0, top: 1.6, topRadius: 0.28, sides: 5, color: bark, leaf: false)
        for (radius, bottom, top) in [(Float(2.4), Float(1.2), Float(5.0)), (1.9, 3.2, 6.8), (1.3, 5.2, 8.8)] {
            cone(radius: radius, bottom: bottom, top: top, sides: 8, color: needles, leaf: true)
        }
        let pointed = indices.count
        // Low and close to the ground, so only the tops of its lumps show.
        for (center, radius) in [(SIMD3<Float>(0, 0, 0.5), Float(1.25)), (SIMD3(1.15, 0.35, 0.3), 0.9), (SIMD3(-0.7, -0.85, 0.3), 0.95)] {
            for face in icosphere() where face.contains(where: { $0.z > -0.2 }) {
                let corners = face.map { p in center + p * radius * SIMD3(1, 1, 0.85) * (0.92 + 0.12 * sin(p.x * 6 + p.y * 4 + center.x * 3)) }
                triangle(corners, center: center, color: leaves, leaf: true)
            }
        }
        return (vertices, indices.withUnsafeBytes { Data($0) }, [0..<round, round..<pointed, pointed..<indices.count])
    }

    /// An icosahedron with every face split in four, `detail` times over.
    static func icosphere(detail: Int = 1) -> [[SIMD3<Float>]] {
        let t = Float((1 + 5.0.squareRoot()) / 2)
        let v: [SIMD3<Float>] = [
            [-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t], [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1],
        ].map { simd_normalize($0) }
        let faces = [
            [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
            [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
        ]
        return (0..<detail).reduce(faces.map { $0.map { v[$0] } }) { faces, _ in
            faces.flatMap { f -> [[SIMD3<Float>]] in
                let ab = simd_normalize(f[0] + f[1]), bc = simd_normalize(f[1] + f[2]), ca = simd_normalize(f[2] + f[0])
                return [[f[0], ab, ca], [f[1], bc, ab], [f[2], ca, bc], [ab, bc, ca]]
            }
        }
    }
}
/// One mesh with all three kinds of car in it, x forward and y to the left. The vertex shader keeps
/// whichever each car is, and the fragment shader paints it.
enum TrainShape {
    /// What a triangle belongs to, as the shader numbers it.
    private enum Part: UInt8 { case shell, under, rooftop, shade }

    /// Half of the shell seen from the front, from the bottom edge up to the middle of the roof.
    private static let section: [SIMD2<Float>] = [[1.16, 0.34], [1.33, 0.62], [1.33, 2.70], [1.24, 3.18], [0.98, 3.44], [0, 3.52]]
    /// Between the ends of two cars, where the bellows show.
    private static let gap: Float = 0.24

    static func build() -> (vertices: Data, indices: Data, count: Int, shadeCount: Int) {
        var vertices = Data(), solid: [UInt32] = [], shade: [UInt32] = [], count: UInt32 = 0
        func triangle(_ corners: [SIMD3<Float>], kind: UInt8, part: Part) {
            let normal = simd_normalize(simd_cross(corners[1] - corners[0], corners[2] - corners[0]))
            for corner in corners {
                withUnsafeBytes(of: (corner.x, corner.y, corner.z)) { vertices.append(contentsOf: $0) }
                vertices.append(contentsOf: [normal.x, normal.y, normal.z].map { UInt8(bitPattern: Int8($0 * 127)) } + [0])
                vertices.append(contentsOf: [255, 255, 255, 255])
                withUnsafeBytes(of: (Float(0), Float(0))) { vertices.append(contentsOf: $0) }
                vertices.append(contentsOf: [kind, 255, 255, part.rawValue])
                if part == .shade { shade.append(count) } else { solid.append(count) }
                count += 1
            }
        }
        func quad(_ p: [SIMD3<Float>], kind: UInt8, part: Part) {
            triangle([p[0], p[1], p[2]], kind: kind, part: part)
            triangle([p[0], p[2], p[3]], kind: kind, part: part)
        }
        /// A tube through rings of points, each going counterclockwise seen from the front, and
        /// closed at both ends.
        func tube(_ rings: [[SIMD3<Float>]], kind: UInt8, part: Part) {
            for (back, front) in zip(rings, rings.dropFirst()) {
                for i in back.indices {
                    let j = (i + 1) % back.count
                    quad([back[i], front[i], front[j], back[j]].reversed(), kind: kind, part: part)
                }
            }
            for (ring, isFront) in [(rings[0], false), (rings[rings.count - 1], true)] {
                let middle = ring.reduce(SIMD3<Float>.zero, +) / Float(ring.count)
                for i in ring.indices {
                    let corners = [middle, ring[i], ring[(i + 1) % ring.count]]
                    triangle(isFront ? corners : corners.reversed(), kind: kind, part: part)
                }
            }
        }
        /// The shell's outline at `x`, drawn in toward the middle and lowered by some of its height.
        func ring(at x: Float, width: Float = 1, height: Float = 1, lean: Float = 0) -> [SIMD3<Float>] {
            let left = section.map { SIMD3(x - lean * max($0.y - 1.2, 0), $0.x * width, 0.34 + ($0.y - 0.34) * height) }
            return left + left.dropLast().reversed().map { SIMD3($0.x, -$0.y, $0.z) }
        }
        func box(_ x: ClosedRange<Float>, _ half: Float, _ z: ClosedRange<Float>, kind: UInt8, part: Part) {
            tube([x.lowerBound, x.upperBound].map { x in
                [SIMD3(x, -half, z.lowerBound), SIMD3(x, half, z.lowerBound), SIMD3(x, half, z.upperBound), SIMD3(x, -half, z.upperBound)]
            }, kind: kind, part: part)
        }
        for (kind, length) in [(UInt8(0), Float(TrainLine.cars[0])), (1, Float(TrainLine.cars[1])), (2, Float(TrainLine.cars[2]))] {
            let half = length / 2, end = half - gap / 2
            // The bellows and the wheels' housing run on under the gap to the next car.
            box(-half...(kind == 0 ? half - 1.2 : half), 1.10, 0.10...3.15, kind: kind, part: .under)
            if kind == 0 {
                // A rounded nose, leaning back.
                tube([ring(at: -end), ring(at: 1.7), ring(at: 2.45, width: 0.97, height: 0.985, lean: 0.10), ring(at: 2.95, width: 0.86, height: 0.95, lean: 0.24), ring(at: half, width: 0.62, height: 0.88, lean: 0.40)], kind: kind, part: .shell)
            } else {
                tube([ring(at: -end), ring(at: end)], kind: kind, part: .shell)
            }
            switch kind {
            case 0: box(-2.4...0.6, 0.72, 3.45...3.78, kind: kind, part: .rooftop)
            case 1: box(-2.2...2.2, 0.78, 3.45...3.74, kind: kind, part: .rooftop)
            default:
                box(-1.9...(-0.5), 0.72, 3.45...3.82, kind: kind, part: .rooftop)
                // The pantograph, folded into a shallow bow.
                for y: Float in [-0.32, 0.32] {
                    quad([SIMD3(0.1, y - 0.05, 3.5), SIMD3(0.1, y + 0.05, 3.5), SIMD3(1.5, y + 0.05, 4.4), SIMD3(1.5, y - 0.05, 4.4)], kind: kind, part: .under)
                    quad([SIMD3(1.5, y - 0.05, 4.4), SIMD3(1.5, y + 0.05, 4.4), SIMD3(0.1, y + 0.05, 3.5), SIMD3(0.1, y - 0.05, 3.5)], kind: kind, part: .under)
                }
                box(1.4...1.62, 0.82, 4.38...4.48, kind: kind, part: .under)
            }
            // Room for its shade, which the fragment shader shapes.
            let front = kind == 0 ? half + 0.8 : half, z: Float = 0.06
            quad([SIMD3(-half, -2.7, z), SIMD3(front, -2.7, z), SIMD3(front, 2.7, z), SIMD3(-half, 2.7, z)], kind: kind, part: .shade)
        }
        return (vertices, (shade + solid).withUnsafeBytes { Data($0) }, shade.count + solid.count, shade.count)
    }
}
#endif
