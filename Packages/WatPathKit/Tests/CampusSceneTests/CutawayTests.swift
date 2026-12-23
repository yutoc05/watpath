import Testing

@testable import CampusScene

struct CutawayTests {
    /// Three floors 4 m apart, open at the middle one, and a building with a single floor.
    private var cutaway: Cutaway {
        Cutaway(codes: ["A", "B"], floors: [[-4, 0, 4], [1]], names: [["B", "1", "2"], ["1"]], shown: [1, 0])
    }

    @Test func opensAtTheUsualFloor() {
        #expect(cutaway.levels == [1, 0])
        #expect(cutaway.ground(0) == 0 && cutaway.ground(1) == 1)
        #expect(cutaway.top(0) == Cutaway.wall)
        #expect(cutaway.top(0, rise: 0.5) == Cutaway.wall / 2)
    }

    @Test func movesSmoothlyBetweenFloorsAndNoFurther() {
        var cutaway = cutaway
        cutaway[0] = 1.25
        #expect(cutaway.position(0) == (1, 0.25))
        #expect(cutaway.ground(0) == 1)
        cutaway[0] = 9
        #expect(cutaway[0] == 2 && cutaway.ground(0) == 4)
        cutaway[0] = -1
        #expect(cutaway[0] == 0 && cutaway.ground(0) == -4)
    }

    @Test func findsFloorsByName() {
        #expect(cutaway.index(of: "B") == 1 && cutaway.index(of: "C") == nil)
        #expect(cutaway.level(of: "2", in: 0) == 2 && cutaway.level(of: "7", in: 0) == nil)
        #expect(cutaway.place(in: "A", from: "1", to: "7") == nil)
        #expect(cutaway.place(in: "C", from: "1", to: "1") == nil)
    }

    @Test func showsItsOwnFloorAndTheStairsAtEitherEnd() throws {
        let hall = try #require(cutaway.place(in: "A", from: "1", to: "1"))
        let up = try #require(cutaway.place(in: "A", from: "2", to: "1"))
        let basement = try #require(cutaway.place(in: "A", from: "B", to: "B"))
        #expect(cutaway.shows(hall) && cutaway.shows(up) && !cutaway.shows(basement))
        var cutaway = cutaway
        cutaway[0] = 2
        #expect(!cutaway.shows(hall) && cutaway.shows(up))
        cutaway[0] = 0
        #expect(cutaway.shows(basement) && !cutaway.shows(up))
    }

    @Test func bridgesGoWithTheStoreysCutOffBelowThem() {
        typealias End = SceneFile.Bridge.End
        var cutaway = Cutaway(codes: ["A", "B"], floors: [[0, 4, 8], [0, 4, 8]], names: [["1", "2", "3"], ["1", "2", "3"]], shown: [1, 2])
        let low = [End(building: 0, floor: 1), End(building: 1, floor: 1)]
        let high = [End(building: 0, floor: 2), End(building: 1, floor: 2)]
        #expect(cutaway.presence(joining: []) == 1)
        // Both show at first, though one of them comes in over the floor shown in A.
        #expect(cutaway.presence(joining: low) == 1 && cutaway.presence(joining: high) == 1)
        // Going down in A takes away what would hang over it.
        cutaway[0] = 0.75
        #expect(cutaway.presence(joining: low) == 0.75 && cutaway.presence(joining: high) == 0.75)
        cutaway[0] = 0
        #expect(cutaway.presence(joining: low) == 0 && cutaway.presence(joining: high) == 0)
        // Going down in B leaves nothing that the high one leads to.
        cutaway[0] = 1
        cutaway[1] = 1
        #expect(cutaway.presence(joining: low) == 1 && cutaway.presence(joining: high) == 0)
    }

    @Test func whatIsOnABridgeShowsWithIt() {
        var cutaway = Cutaway(codes: ["A", "B"], floors: [[0, 4, 8], [0, 4, 8]], names: [["1", "2", "3"], ["1", "2", "3"]], shown: [1, 1])
        #expect(cutaway.shows(from: ("A", "2"), to: ("B", "2")) && cutaway.shows(from: ("A", "2"), to: ("A", "2")))
        #expect(!cutaway.shows(from: ("A", "3"), to: ("B", "3")) && !cutaway.shows(from: ("A", "1"), to: ("A", "1")))
        // With A taken down a floor, the bridge above it goes, and the stair up to it stays.
        cutaway[0] = 0
        #expect(!cutaway.shows(from: ("A", "2"), to: ("B", "2")) && !cutaway.shows(from: ("B", "2"), to: ("A", "2")))
        #expect(cutaway.shows(from: ("A", "1"), to: ("A", "2")))
        // Nothing is known about what isn't drawn, so it isn't hidden.
        #expect(cutaway.shows(from: ("C", "1"), to: ("C", "1")) && cutaway.shows(from: ("C", "1"), to: ("D", "1")))
    }
}
