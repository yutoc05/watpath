import Testing

@testable import Routing

struct DirectionsFlowTests {
    private typealias Flow = DirectionsFlow<String>

    private func route(_ id: Int) -> Route {
        var route = Route(spans: [], distance: 100, insideLength: 100, outsideLength: 0, seconds: 77, storeys: 0, buildings: [], edges: [])
        route.id = id
        return route
    }

    private func flow(_ events: Flow.Event...) -> Flow {
        var flow = Flow()
        for event in events { flow.send(event) }
        return flow
    }

    /// Two routes from MC to DC, with the first one selected.
    private func withRoutes(_ events: Flow.Event...) -> Flow {
        var flow = flow(.chooseDestination("DC", from: "MC"), .found([route(0), route(1)], from: "MC", to: "DC"))
        for event in events { flow.send(event) }
        return flow
    }

    @Test func startsIdle() {
        #expect(Flow().step == .idle)
        #expect(!Flow().isActive)
    }

    @Test func aKnownStartGoesStraightToTheRoutes() {
        let flow = flow(.chooseDestination("DC", from: "here"))
        #expect(flow.step == .findingRoutes)
        #expect(flow.origin == "here" && flow.destination == "DC")
        #expect(flow[.origin] == "here" && flow[.destination] == "DC")
    }

    @Test func anUnknownStartIsLeftToChoose() {
        let flow = flow(.chooseDestination("DC", from: nil))
        #expect(flow.step == .choosingStops)
        #expect(flow.origin == nil && flow.destination == "DC")
        #expect(flow.isActive)
    }

    @Test func eitherStopCanBeSearchedForOrPickedOnTheMap() {
        for (stop, expected) in [(Flow.Stop.origin, ["SLC", "DC"]), (.destination, ["MC", "SLC"])] {
            for path in [[Flow.Event.search(stop)], [.search(stop), .pickOnMap]] {
                var flow = withRoutes()
                path.forEach { flow.send($0) }
                #expect(flow.step == (path.count == 1 ? .searching(stop) : .pickingOnMap(stop)))
                #expect(flow.stopBeingChosen == stop)
                flow.send(.set("SLC"))
                #expect(flow.step == .findingRoutes)
                #expect([flow.origin, flow.destination] == expected)
                #expect(flow.stopBeingChosen == nil)
            }
        }
    }

    @Test func changingTheDestinationWithNoStartStillNeedsOne() {
        let flow = flow(.chooseDestination("DC", from: nil), .search(.destination), .set("SLC"))
        #expect(flow.step == .choosingStops)
        #expect(flow.destination == "SLC")
    }

    @Test func swappingFindsTheWayBack() {
        let flow = withRoutes(.swap)
        #expect(flow.step == .findingRoutes)
        #expect(flow.origin == "DC" && flow.destination == "MC")
    }

    @Test func swappingWithNoStartLeavesTheDestinationToChoose() {
        let flow = flow(.chooseDestination("DC", from: nil), .swap)
        #expect(flow.step == .choosingStops)
        #expect(flow.origin == "DC" && flow.destination == nil)
    }

    @Test func routesShowWithTheFirstOneSelected() {
        #expect(withRoutes().step == .routes([route(0), route(1)], selected: 0))
    }

    @Test func selectingARouteShowsIt() {
        #expect(withRoutes(.selectRoute(1)).step == .routes([route(0), route(1)], selected: 1))
        #expect(withRoutes(.selectRoute(1), .selectRoute(7)).step == .routes([route(0), route(1)], selected: 1))
    }

    @Test func noRoutesIsItsOwnStep() {
        #expect(flow(.chooseDestination("DC", from: "MC"), .found([], from: "MC", to: "DC")).step == .noRoutes)
    }

    @Test func routesBetweenOldStopsAreIgnored() {
        var flow = flow(.chooseDestination("DC", from: "MC"), .search(.origin), .set("SLC"))
        flow.send(.found([route(0)], from: "MC", to: "DC"))
        #expect(flow.step == .findingRoutes)
        flow.send(.swap)
        flow.send(.found([route(0)], from: "SLC", to: "DC"))
        #expect(flow.step == .findingRoutes)
        flow.send(.found([route(0)], from: "DC", to: "SLC"))
        #expect(flow.step == .routes([route(0)], selected: 0))
    }

    @Test func routesArrivingAfterLeavingAreIgnored() {
        #expect(flow(.chooseDestination("DC", from: "MC"), .cancel, .found([route(0)], from: "MC", to: "DC")).step == .idle)
    }

    @Test func routesArrivingDuringASearchAreThereAfterIt() {
        var flow = flow(.chooseDestination("DC", from: "MC"), .search(.origin), .found([route(0)], from: "MC", to: "DC"))
        #expect(flow.step == .searching(.origin))
        flow.send(.back)
        #expect(flow.step == .routes([route(0)], selected: 0))
    }

    @Test func backGoesOneStepAtATime() {
        #expect(withRoutes(.search(.origin), .pickOnMap, .back).step == .searching(.origin))
        #expect(withRoutes(.back) == Flow())
        #expect(flow(.chooseDestination("DC", from: nil), .back) == Flow())
    }

    @Test func backFromASearchLosesNothing() {
        let flow = withRoutes(.selectRoute(1), .search(.destination), .pickOnMap, .back, .back)
        #expect(flow == withRoutes(.selectRoute(1)))
    }

    @Test func cancelLeavesFromAnywhere() {
        #expect(withRoutes(.cancel) == Flow())
        #expect(withRoutes(.search(.origin), .pickOnMap, .cancel) == Flow())
        #expect(withRoutes(.startRoute(1), .cancel) == Flow())
        #expect(withRoutes(.startRoute(1), .reachedEnd, .cancel) == Flow())
    }

    @Test func startingARouteNavigatesThatRoute() {
        let flow = withRoutes(.startRoute(1))
        #expect(flow.step == .navigating(route(1)))
        #expect(flow.activeRoute == route(1))
        #expect(flow.destination == "DC")
    }

    @Test func aRouteThatIsntOnTheListDoesntStart() {
        #expect(withRoutes(.startRoute(9)).activeRoute == nil)
    }

    @Test func reachingTheEndArrivesAndScrubbingBackUndoesIt() {
        var flow = withRoutes(.startRoute(1), .reachedEnd)
        #expect(flow.step == .arrived(route(1)))
        #expect(flow.activeRoute == route(1))
        flow.send(.leftEnd)
        #expect(flow.step == .navigating(route(1)))
    }

    @Test func navigationIsOnlyLeftByEndingIt() {
        for event in [Flow.Event.back, .search(.origin), .swap] {
            #expect(withRoutes(.startRoute(1), event).step == .navigating(route(1)))
        }
    }

    @Test func eventsThatMakeNoSenseAreIgnored() {
        for event in [Flow.Event.search(.origin), .pickOnMap, .set("MC"), .swap, .back, .reachedEnd] {
            #expect(flow(event) == Flow())
        }
        #expect(withRoutes(.set("SLC")) == withRoutes())
        #expect(withRoutes(.pickOnMap) == withRoutes())
        #expect(withRoutes(.chooseDestination("SLC", from: nil)) == withRoutes())
        #expect(withRoutes(.search(.origin), .search(.destination)).step == .searching(.origin))
        #expect(flow(.chooseDestination("DC", from: nil), .startRoute(0)).step == .choosingStops)
    }
}
