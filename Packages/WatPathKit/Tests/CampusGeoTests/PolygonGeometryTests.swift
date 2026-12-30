import CampusGeo
import Testing

struct PolygonGeometryTests {
    let square: [[SIMD2<Double>]] = [[[0, 0], [10, 0], [10, 10], [0, 10]]]
    /// An L: a 30×10 bar along the bottom and a 10×30 bar up the left side.
    let lShape: [[SIMD2<Double>]] = [[[0, 0], [30, 0], [30, 10], [10, 10], [10, 30], [0, 30]]]
    /// A 20×20 square with a 10×10 courtyard in the middle.
    let courtyard: [[SIMD2<Double>]] = [[[0, 0], [20, 0], [20, 20], [0, 20]], [[5, 5], [15, 5], [15, 15], [5, 15]]]

    @Test func nearestPointOnLinesDoesntCloseThem() {
        // A U: as a ring its open top would be an edge, and (5, 11) would land on it.
        let lines: [[SIMD2<Double>]] = [[[0, 10], [0, 0], [10, 0], [10, 10]]]
        #expect(PolygonGeometry.nearestPoint(onLines: lines, to: [5, 11]) == [0, 10])
        #expect(PolygonGeometry.nearestPoint(onLines: lines, to: [5, 1]) == [5, 0])
        #expect(PolygonGeometry.nearestPoint(onLines: [[[0, 0], [10, 0]], [[0, 5], [10, 5]]], to: [3, 4]) == [3, 5])
        #expect(PolygonGeometry.nearestPoint(onLines: [], to: [0, 0]) == nil)
    }

    @Test func aLineMeetsAShapeItEndsInOrGoesThrough() {
        #expect(PolygonGeometry.meets(square, from: [-5, 5], to: [15, 5]))
        #expect(PolygonGeometry.meets(square, from: [5, 5], to: [50, 50]) && PolygonGeometry.meets(square, from: [4, 5], to: [6, 5]))
        #expect(!PolygonGeometry.meets(square, from: [-5, 5], to: [-1, 5]) && !PolygonGeometry.meets(square, from: [-5, 8], to: [5, 18]))
        // Inside the courtyard, and out of it.
        #expect(!PolygonGeometry.meets(courtyard, from: [6, 10], to: [14, 10]) && PolygonGeometry.meets(courtyard, from: [10, 10], to: [10, 30]))
    }

    @Test func containmentHandlesHoles() {
        #expect(PolygonGeometry.contains(courtyard, [2, 2]))
        #expect(!PolygonGeometry.contains(courtyard, [10, 10]))
        #expect(!PolygonGeometry.contains(courtyard, [25, 10]))
    }

    @Test func pointsInsideStayPut() {
        #expect(PolygonGeometry.nearestPointInside(square, [3, 4], inset: 2) == [3, 4])
    }

    @Test func outsidePointsSnapInsideThePolygon() {
        let snapped = PolygonGeometry.nearestPointInside(square, [5, -7], inset: 2)
        #expect(abs(snapped.x - 5) < 1e-9 && abs(snapped.y - 2) < 1e-9)
        #expect(PolygonGeometry.contains(lShape, PolygonGeometry.nearestPointInside(lShape, [25, 25], inset: 1)))
    }

    @Test func pointsInACourtyardSnapIntoTheBuilding() {
        let snapped = PolygonGeometry.nearestPointInside(courtyard, [10, 8], inset: 1)
        #expect(PolygonGeometry.contains(courtyard, snapped))
        #expect(abs(snapped.y - 4) < 1e-9)  // out through the courtyard's south wall
    }

    @Test func labelPointIsTheMiddleOfASquare() {
        let point = PolygonGeometry.labelPoint(square)
        #expect(abs(point.x - 5) < 0.2 && abs(point.y - 5) < 0.2)
    }

    @Test func labelPointStaysInsideConcaveShapes() {
        for shape in [lShape, courtyard] {
            let point = PolygonGeometry.labelPoint(shape)
            #expect(PolygonGeometry.contains(shape, point))
            #expect(PolygonGeometry.distanceToEdges(shape, point) >= 2.4, "label too close to a wall: \(point)")
        }
    }

    @Test func windingPutsOutlinesAndHolesOppositeWays() {
        let clockwise: [SIMD2<Double>] = [SIMD2(0, 0), SIMD2(0, 10), SIMD2(10, 10), SIMD2(10, 0)]
        let counterClockwise = Array(clockwise.reversed())
        func isCounterClockwise(_ ring: [SIMD2<Double>]) -> Bool {
            var twiceArea = 0.0
            for (a, b) in zip(ring, ring.dropFirst() + ring.prefix(1)) {
                twiceArea += a.x * b.y - b.x * a.y
            }
            return twiceArea > 0
        }
        let wound = PolygonGeometry.wound(outline: clockwise, holes: [counterClockwise])
        #expect(isCounterClockwise(wound[0]) && !isCounterClockwise(wound[1]))
        let same = PolygonGeometry.wound(outline: counterClockwise, holes: [clockwise])
        #expect(same[0] == counterClockwise && same[1] == clockwise)
    }
}
