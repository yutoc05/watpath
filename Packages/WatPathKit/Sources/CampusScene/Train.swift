import Foundation

/// A train somewhere along one of the scene's tracks.
public struct Train: Sendable, Equatable {
    /// Index into the scene's tracks.
    public var track: Int
    /// Meters along it to the middle of the train.
    public var distance: Double
}

/// Runs the light rail that crosses campus: a train each way every few minutes, slowing down for
/// the station, waiting there, and going on. It keeps to no real timetable.
public struct TrainLine: Sendable {
    /// Meters per second between stops, and per second squared around them.
    static let speed = 14.0, braking = 1.1
    static let secondsAtStation = 9.0
    /// Seconds between two trains the same way. The other way's come halfway between.
    static let interval = 180.0
    /// The cars of a train, front to back, in meters. They meet on the track, so it bends with it.
    static let cars = [6.6, 6.2, 5.2, 6.2, 6.6]
    public static let length = cars.reduce(0, +)

    let tracks: [Track]

    public init(tracks: [SceneFile.Track]) {
        self.tracks = tracks.map(Track.init)
    }

    /// Every train on the map after this many seconds. One is just coming in at the start.
    public func trains(at seconds: Double) -> [Train] {
        tracks.indices.flatMap { index -> [Train] in
            let track = tracks[index], trip = track.tripSeconds
            var since = (seconds + Self.interval * Double(index) / Double(tracks.count)).truncatingRemainder(dividingBy: Self.interval)
            var found: [Train] = []
            while since <= trip {
                found.append(Train(track: index, distance: track.distance(after: since)))
                since += Self.interval
            }
            return found
        }
    }

    /// A train standing at the station, for when nothing should move.
    public var parked: [Train] {
        tracks.isEmpty ? [] : [Train(track: 0, distance: tracks[0].stop)]
    }

    /// Leaves out the trains nobody would see.
    public func visible(_ trains: [Train], from camera: SceneCamera) -> [Train] {
        trains.filter { train in
            let ends = cars(of: train).flatMap { car in [-0.5, 0.5].map { car.middle + car.forward * Float($0 * car.length) } }
            return camera.canSee(Box(around: ends.map { SIMD3($0, 2) }, margin: 4))
        }
    }

    /// One car, as it stands on the map.
    struct Car: Equatable {
        enum Kind: Float { case cab, middle, center }

        var kind: Kind
        var length: Double
        var middle: SIMD2<Float>
        /// A unit vector toward its front. The last car's cab faces back.
        var forward: SIMD2<Float>
        /// Meters along the track, and whether that grows toward its front.
        var distance: Double
        var isReversed: Bool
    }

    func cars(of train: Train) -> [Car] {
        let track = tracks[train.track]
        var front = train.distance + Self.length / 2
        return Self.cars.enumerated().map { place, length in
            let ahead = track.point(at: front), behind = track.point(at: front - length)
            let isLast = place == Self.cars.count - 1, isCab = place == 0 || isLast
            let along = ahead - behind, size = (along * along).sum().squareRoot()
            let forward = size > 0 ? along / size : SIMD2(1, 0)
            defer { front -= length }
            return Car(
                kind: isCab ? .cab : place == Self.cars.count / 2 ? .center : .middle, length: length,
                middle: SIMD2<Float>((ahead + behind) / 2), forward: SIMD2<Float>(isLast ? -forward : forward),
                distance: front - length / 2, isReversed: isLast
            )
        }
    }

    struct Track: Sendable {
        /// Where a train enters and leaves the map, and where the middle of it stops, in meters along.
        let enter, leave, stop: Double
        private let points: [SIMD2<Double>]
        /// How far along each point is.
        private let marks: [Double]

        init(_ track: SceneFile.Track) {
            (enter, leave, stop) = (track.enter, track.leave, track.stop)
            points = track.points.map { SIMD2($0[0], $0[1]) }
            marks = zip(points, points.dropFirst()).reduce(into: [0]) { marks, pair in
                let step = pair.1 - pair.0
                marks.append(marks[marks.count - 1] + (step * step).sum().squareRoot())
            }
        }

        private var brakingMeters: Double { TrainLine.speed * TrainLine.speed / (2 * TrainLine.braking) }
        private var brakingSeconds: Double { TrainLine.speed / TrainLine.braking }
        /// The whole train starts and ends off the map.
        private var start: Double { enter - TrainLine.length / 2 }
        private var arrival: Double { (stop - brakingMeters - start) / TrainLine.speed + brakingSeconds }
        private var departure: Double { arrival + TrainLine.secondsAtStation }

        var tripSeconds: Double {
            departure + brakingSeconds + (leave + TrainLine.length / 2 - stop - brakingMeters) / TrainLine.speed
        }

        /// How far along the middle of a train is this many seconds after it set off.
        func distance(after seconds: Double) -> Double {
            /// How far a train gets from standing still, or still has to go before it does.
            func fromRest(_ t: Double) -> Double {
                t < brakingSeconds ? TrainLine.braking * t * t / 2 : brakingMeters + TrainLine.speed * (t - brakingSeconds)
            }
            if seconds < arrival { return stop - fromRest(arrival - seconds) }
            return seconds < departure ? stop : stop + fromRest(seconds - departure)
        }

        func point(at distance: Double) -> SIMD2<Double> {
            let next = min(max(marks.firstIndex { $0 >= distance } ?? marks.count - 1, 1), marks.count - 1)
            let span = marks[next] - marks[next - 1]
            return points[next - 1] + (points[next] - points[next - 1]) * (span > 0 ? (distance - marks[next - 1]) / span : 0)
        }
    }
}
