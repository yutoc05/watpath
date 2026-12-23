// Draws the compiled 3D campus to PNGs on the Mac, with the app's own renderer.
//
//   swift run --package-path tools/scene_preview scene-preview <out dir> [--over-map] name=lat,lon,distance,heading,pitch[,reveal[,building]] ...
//
// --over-map puts Apple Maps, seen by the same camera, behind it, as Street Map does.
import AppKit
import CampusGeo
import CampusScene
import MapKit
import Metal

let size = SIMD2(390.0, 844.0), scale = 2.0
var arguments = Array(CommandLine.arguments.dropFirst())
let overMap = arguments.contains("--over-map")
arguments.removeAll { $0 == "--over-map" }
guard arguments.count >= 2, let device = MTLCreateSystemDefaultDevice() else {
    print("usage: scene-preview <out dir> [--over-map] name=lat,lon,distance,heading,pitch[,reveal[,building]] ...")
    exit(2)
}
let output = URL(fileURLWithPath: arguments.removeFirst())
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let repository = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("../../../..").standardized
let scene = try SceneFile.load(from: repository.appendingPathComponent("build/CampusBundle"))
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

for argument in arguments {
    let pair = argument.split(separator: "=", maxSplits: 1), values = pair[1].split(separator: ",").map(String.init)
    let numbers = values.compactMap(Double.init)
    let state = MapCameraState(center: GeoCoordinate(latitude: numbers[0], longitude: numbers[1]), distance: numbers[2], heading: numbers[3], pitch: numbers[4])
    let projector = PinholeProjector(state: state, plane: plane, model: .measured, viewportSize: size, anchor: .zero)
    let selected = values.count > 6 ? scene.buildings.firstIndex { $0.code == values[6] } : nil
    let frame = SceneRenderer.Frame(camera: SceneCamera(projector), reveal: numbers.count > 5 ? numbers[5] : 0, selected: selected)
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
