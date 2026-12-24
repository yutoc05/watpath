import CampusGeo
import Foundation
import Testing

@testable import CampusScene

struct TrainTests {
    /// A track each way, 1,000 m from edge to edge with 45 m more at both ends. The first turns a corner.
    private let line = TrainLine(tracks: [
        .init(name: "north", points: [[0, 0], [0, 400], [690, 400]], enter: 45, leave: 1_045, stop: 500),
        .init(name: "south", points: [[5, 1_090], [5, 0]], enter: 45, leave: 1_045, stop: 590),
    ])

    private func distances(track: Int, every step: Double, for seconds: Double) -> [Double] {
        stride(from: 0, to: seconds, by: step).compactMap { t in line.trains(at: t).first { $0.track == track }?.distance }
    }

    @Test func aTrainComesInStopsAndGoesOn() {
        let trip = line.tracks[0].tripSeconds, path = distances(track: 0, every: 0.1, for: trip)
        #expect(abs(path[0] - (45 - TrainLine.length / 2)) < 1e-6, "all of it is still off the map")
        #expect(abs((path.last ?? 0) - (1_045 + TrainLine.length / 2)) < 2)
        let steps = zip(path, path.dropFirst()).map { $1 - $0 }
        #expect(steps.allSatisfy { (0...TrainLine.speed * 0.1 + 1e-6).contains($0) })
        // It neither jerks to a stop nor off again.
        #expect(zip(steps, steps.dropFirst()).allSatisfy { abs($1 - $0) <= TrainLine.braking * 0.01 + 1e-6 })
        let waiting = path.count { abs($0 - 500) < 1e-6 }
        #expect(abs(Double(waiting) * 0.1 - TrainLine.secondsAtStation) < 0.3)
    }

    @Test func trainsComeEveryFewMinutesEachWay() {
        for t in stride(from: 0.0, to: 200, by: 7) {
            #expect(line.trains(at: t) == line.trains(at: t + TrainLine.interval))
        }
        // Sometimes they pass each other, and sometimes there's only one on the map.
        let running = Set((0..<Int(TrainLine.interval)).map { line.trains(at: Double($0)).map(\.track) })
        #expect(running == [[0], [1], [0, 1]])
        #expect(line.parked == [Train(track: 0, distance: 500)])
        #expect(TrainLine(tracks: []).trains(at: 5).isEmpty && TrainLine(tracks: []).parked.isEmpty)
    }

    @Test func itsCarsMeetAndBendWithTheTrack() {
        let cars = line.cars(of: Train(track: 0, distance: 400))
        #expect(cars.map(\.kind) == [.cab, .middle, .center, .middle, .cab])
        #expect(cars.map(\.isReversed) == [false, false, false, false, true])
        // The front is around the corner, and the back isn't yet. The last cab faces back.
        #expect(cars[0].forward == SIMD2(1, 0) && cars[4].forward == SIMD2(0, -1))
        for (ahead, behind) in zip(cars, cars.dropFirst()) {
            #expect(abs(ahead.distance - behind.distance - (ahead.length + behind.length) / 2) < 1e-9)
        }
    }

    @Test func onlyTrainsInViewAreKept() {
        let train = Train(track: 0, distance: 200)
        #expect(line.visible([train], from: SceneCamera(projector(distance: 300, over: SIMD2(0, 200)))) == [train])
        #expect(line.visible([train], from: SceneCamera(projector(distance: 300, over: SIMD2(600, 900)))).isEmpty)
    }
}
