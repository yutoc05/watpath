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
}
