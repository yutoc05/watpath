import CampusGeo
import Foundation

/// Everything that moves during navigation, as plain values. Drags and flicks go in,
/// and each frame a `Pose` comes out. The app turns that into a camera, and doesn't have
/// to know how any of it was worked out.
public struct NavigationRig: Sendable {
    public struct Pose: Sendable, Equatable {
        /// Meters along the route.
        public var distance: Double
        /// From 0 at the start to 1 at the end.
        public var progress: Double
        /// The exact spot on the route.
        public var walker: SIMD3<Double>
        /// What the camera looks at.
        public var aim: SIMD3<Double>
        /// Which floor to look at in each building along the route.
        public var floors: [FloorPosition]
        /// Where the walker is, in words.
        public var place: RoutePlace?
        /// Degrees clockwise from north.
        public var heading: Double
        /// Meters.
        public var cameraDistance: Double
        /// True on an outdoor stretch long enough to show the Street Map.
        public var isOutside: Bool
        public var distanceRemaining: Double
        public var secondsRemaining: Double
    }

    public let route: Route
    public let track: RouteTrack
    public let tuning: NavigationTuning
    public private(set) var motion: ScrubMotion
    private var heading: HeadingSpring
    /// How far the user has turned the camera from the way the route runs. The finger
    /// holds it, and once that lifts the spring brings it back to straight ahead.
    private var turned: HeadingSpring
    private var isTurning = false
    private var cameraDistance: Double

    public init(route: Route, plane: MapPlane, tuning: NavigationTuning = .standard) {
        self.route = route
        self.tuning = tuning
        track = RouteTrack(route: route, plane: plane, tuning: tuning)
        motion = ScrubMotion(length: track.length, tuning: tuning)
        heading = HeadingSpring(angle: track.facing(at: 0), stiffness: tuning.headingRate)
        turned = HeadingSpring(angle: 0, stiffness: tuning.turnReturnRate)
        cameraDistance = tuning.cameraDistance
    }

    public var isAtEnd: Bool { motion.isAtEnd }

    public var pose: Pose {
        let distance = motion.position
        return Pose(
            distance: distance,
            progress: track.length > 0 ? distance / track.length : 1,
            walker: track.point(at: distance),
            aim: track.aim(at: distance),
            floors: track.floors(at: distance),
            place: track.place(at: distance),
            heading: (heading.angle + turned.angle) * 180 / .pi,
            cameraDistance: cameraDistance,
            isOutside: track.isOutside(at: distance),
            distanceRemaining: track.length - distance,
            secondsRemaining: route.secondsRemaining(at: distance)
        )
    }

    public mutating func drag(by meters: Double) {
        motion.drag(by: meters)
    }

    public mutating func flick(metersPerSecond speed: Double) {
        motion.flick(metersPerSecond: speed)
    }

    public mutating func hold() {
        motion.hold()
    }

    /// Pinches the camera toward the walker, or away below 1. The walker stays put on
    /// screen: this only changes how far away the camera looks from.
    public mutating func zoom(by scale: Double) {
        guard scale > 0 else { return }
        cameraDistance = min(max(cameraDistance / scale, tuning.closestCameraDistance), tuning.farthestCameraDistance)
    }

    /// Turns the camera around the walker, without moving the walker, one to one with
    /// the finger until `releaseTurn`.
    public mutating func turn(byDegrees degrees: Double) {
        isTurning = true
        turned.move(by: degrees * .pi / 180)
    }

    /// The finger lifted, moving at `degreesPerSecond`. A flick coasts on and slows, as a
    /// walk does, then the camera swings back to straight ahead.
    public mutating func releaseTurn(degreesPerSecond rate: Double) {
        isTurning = false
        let top = tuning.turnFlickTopRate
        turned.release(rate: min(max(rate, -top), top) * .pi / 180)
    }

    /// Moves everything on by a frame.
    public mutating func advance(seconds: Double) {
        motion.advance(seconds: seconds)
        heading.advance(toward: track.facing(at: motion.position), seconds: seconds)
        if !isTurning { turned.advance(toward: 0, seconds: seconds) }
    }
}

/// The camera's trip from wherever it was to somewhere else, like the start of a route. The
/// destination can move while it flies, so the camera lands on the rig rather than on where
/// it used to be.
public struct CameraFlight: Sendable {
    public enum Curve: Sendable {
        /// Picks up speed, then loses it.
        case easeInOut
        /// Leaves at full speed, for a move that answers a tap.
        case easeOut
    }

    private let start: MapCameraState
    private let seconds: Double
    private let curve: Curve
    public private(set) var elapsed = 0.0

    public init(from start: MapCameraState, seconds: Double, curve: Curve = .easeInOut) {
        self.start = start
        self.seconds = seconds
        self.curve = curve
    }

    public var isFinished: Bool { elapsed >= seconds }

    public mutating func advance(seconds step: Double) {
        elapsed += step
    }

    /// The camera now, on its way to `target`.
    public func state(toward target: MapCameraState) -> MapCameraState {
        guard !isFinished, seconds > 0 else { return target }
        let linear = elapsed / seconds
        let eased = switch curve {
        case .easeInOut: linear * linear * (3 - 2 * linear)
        case .easeOut: 1 - pow(1 - linear, 3)
        }
        func mix(_ from: Double, _ to: Double) -> Double { from + (to - from) * eased }
        // Distance by ratio, which reads as a steady zoom. Heading the short way around.
        let turn = HeadingSpring.wrapped((target.heading - start.heading) * .pi / 180) * 180 / .pi
        return MapCameraState(
            center: GeoCoordinate(latitude: mix(start.center.latitude, target.center.latitude), longitude: mix(start.center.longitude, target.center.longitude)),
            distance: exp(mix(log(start.distance), log(target.distance))),
            heading: start.heading + turn * eased,
            pitch: mix(start.pitch, target.pitch)
        )
    }
}
