// Draws the compiled 3D campus to PNGs on the Mac, with the app's own renderer.
//
//   swift run --package-path tools/scene_preview scene-preview <out dir> [--over-map] [--size WxH] [--points file] name=lat,lon,distance,heading,pitch[,reveal[,building]][,CODE:floor][,train:seconds][,geese:seed][,perch:index] ...
//
// CODE:floor shows another floor of a building, and "3+0.5" the change from 3 to the one above.
// train:seconds shows the trains that long after the first one comes in.
// geese:seed scatters the geese, the same way for the same number, and perch:index puts only the one
// on that corner of a roof.
// --size is the picture's size in points, a phone's if there's none. It's drawn at twice that.
// --points takes a JSON list of [longitude, latitude, height], and writes where each one is in
// every picture, in points, to name.json beside it.
// --over-map puts Apple Maps, seen by the same camera, behind it, as Street Map does.
import AppKit
import CampusGeo
import CampusScene
import MapKit
import Metal

var arguments = Array(CommandLine.arguments.dropFirst())
let scale = 2.0
let overMap = arguments.contains("--over-map")
arguments.removeAll { $0 == "--over-map" }
@MainActor func option(_ name: String) -> String? {
    guard let index = arguments.firstIndex(of: name), index + 1 < arguments.count else { return nil }
    defer { arguments.removeSubrange(index...index + 1) }
    return arguments[index + 1]
}
let sides = option("--size")?.split(separator: "x").compactMap { Double($0) } ?? [390, 844]
let size = SIMD2(sides[0], sides[1])
let points = try option("--points").map { try JSONDecoder().decode([[Double]].self, from: Data(contentsOf: URL(fileURLWithPath: $0))) }
guard arguments.count >= 2, let device = MTLCreateSystemDefaultDevice() else {
    print("usage: scene-preview <out dir> [--over-map] [--size WxH] [--points file] name=lat,lon,distance,heading,pitch[,reveal[,building]][,CODE:floor][,train:seconds][,geese:seed][,perch:index] ...")
    exit(2)
}
let output = URL(fileURLWithPath: arguments.removeFirst())
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let repository = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("../../../..").standardized
let scene = try SceneFile.load(from: repository.appendingPathComponent("build/CampusBundle"))
/// SplitMix64, so geese can be put back where they were.
struct Seeded: RandomNumberGenerator {
    var state: UInt64
    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}
let started = Date()
let renderer = try SceneRenderer(scene: scene, device: device)
print(String(format: "renderer ready in %.0f ms", Date().timeIntervalSince(started) * 1000))
let plane = MapPlane(origin: GeoCoordinate(latitude: 43.4720, longitude: -80.5440))
let width = Int(size.x * scale), height = Int(size.y * scale)

func mapBehind(_ state: MapCameraState) async -> CGImage? {
    let options = MKMapSnapshotter.Options()
    options.size = CGSize(width: size.x, height: size.y)
    options.preferredConfiguration = MKStandardMapConfiguration(elevationStyle: .flat)
    options.appearance = NSAppearance(named: .aqua)
    options.camera = MKMapCamera(
        lookingAtCenter: CLLocationCoordinate2D(latitude: state.center.latitude, longitude: state.center.longitude),
        fromDistance: state.distance, pitch: state.pitch, heading: state.heading)
    do {
        return try await MKMapSnapshotter(options: options).start().image.cgImage(forProposedRect: nil, context: nil, hints: nil)
    } catch {
        print("no map: \(error.localizedDescription)")
        return nil
    }
}

/// Prints where a goose is, to point a camera at.
@MainActor func tell(_ goose: Goose) {
    let at = plane.coordinate(fromPlanar: SIMD2(Double(goose.place.x), Double(goose.place.y)))
    print("goose", goose.pose, String(format: "%.6f,%.6f z=%.1f heading=%.0f", at.latitude, at.longitude, goose.place.z, goose.heading * 180 / .pi))
}

for argument in arguments {
    let pair = argument.split(separator: "=", maxSplits: 1), all = pair[1].split(separator: ",").map(String.init)
    let values = all.filter { !$0.contains(":") }
    var cutaway = Cutaway(scene)
    var trains: [Train] = [], geese: [Goose] = []
    for choice in all.filter({ $0.contains(":") }) {
        if choice.hasPrefix("train:"), let seconds = Double(choice.dropFirst(6)) {
            trains = TrainLine(tracks: scene.tracks).trains(at: seconds)
            continue
        }
        if choice.hasPrefix("geese:"), let seed = UInt64(choice.dropFirst(6)) {
            var generator = Seeded(state: seed)
            geese = Geese.scattered(over: scene.geese, using: &generator)
            geese.forEach(tell)
            continue
        }
        if choice.hasPrefix("perch:"), let index = Int(choice.dropFirst(6)) {
            var habitat = scene.geese, generator = Seeded(state: 0)
            habitat.perches = [habitat.perches[index]]
            geese = Geese.scattered(over: habitat, using: &generator).suffix(1)
            geese.forEach(tell)
            continue
        }
        let parts = choice.split(separator: ":"), level = parts[1].split(separator: "+")
        guard let building = scene.buildings.firstIndex(where: { $0.code == parts[0] }),
              let floor = scene.buildings[building].floors.firstIndex(where: { $0.name == level[0] }) else { fatalError("no \(choice)") }
        cutaway[building] = Double(floor) + (level.count > 1 ? Double(level[1])! : 0)
    }
    let numbers = values.compactMap(Double.init)
    let state = MapCameraState(center: GeoCoordinate(latitude: numbers[0], longitude: numbers[1]), distance: numbers[2], heading: numbers[3], pitch: numbers[4])
    let projector = PinholeProjector(state: state, plane: plane, model: .measured, viewportSize: size, anchor: .zero)
    if let points {
        let places = points.map { point -> [Double]? in
            projector.project(plane.point(GeoCoordinate(latitude: point[1], longitude: point[0]), height: point[2])).map { [$0.x, $0.y] }
        }
        try JSONEncoder().encode(places).write(to: output.appendingPathComponent("\(pair[0]).json"))
    }
    let selected = values.count > 6 ? scene.buildings.firstIndex { $0.code == values[6] } : nil
    let frame = SceneRenderer.Frame(camera: SceneCamera(projector), reveal: numbers.count > 5 ? numbers[5] : 0, selected: selected, cutaway: cutaway, trains: trains, geese: geese)
    let bytes = try renderer.image(of: frame, width: width, height: height)
    let space = CGColorSpace(name: CGColorSpace.sRGB)!
    let info = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
    let drawn = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: width * 4, space: space, bitmapInfo: CGBitmapInfo(rawValue: info),
                        provider: CGDataProvider(data: Data(bytes) as CFData)!, decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let bounds = CGRect(x: 0, y: 0, width: width, height: height)
    canvas.setFillColor(CGColor(red: 0.95, green: 0.94, blue: 0.91, alpha: 1))
    canvas.fill(bounds)
    if overMap, let map = await mapBehind(state) { canvas.draw(map, in: bounds) }
    canvas.draw(drawn, in: bounds)
    let file = output.appendingPathComponent("\(pair[0]).png")
    try NSBitmapImageRep(cgImage: canvas.makeImage()!).representation(using: .png, properties: [:])!.write(to: file)
    print(file.path)
}
