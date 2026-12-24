/// Getting directions, one step at a time. Every step and every way between them is
/// here, as plain values, so the flow can be tested without a screen. An event that
/// makes no sense in the current step is ignored.
///
/// ```
/// idle → choosingStops → findingRoutes → routes | noRoutes
///
/// from any of those, to change either stop:
///     → searching(stop) ⇄ pickingOnMap(stop) → findingRoutes
///
/// routes → navigating ⇄ arrived
/// ```
public struct DirectionsFlow<Place: Hashable & Sendable>: Sendable, Equatable {
    /// An end of the route, and the field that shows it.
    public enum Stop: Sendable, Hashable {
        case origin, destination
    }

    public enum Step: Sendable, Equatable {
        case idle
        /// One of the stops is still missing.
        case choosingStops
        case searching(Stop)
        /// "Choose on map": a pin that stays put while the map moves under it.
        case pickingOnMap(Stop)
        case findingRoutes
        case routes([Route], selected: Route.ID)
        case noRoutes
        /// Scrubbing along a route.
        case navigating(Route)
        /// At the end of it. Scrubbing back is still allowed.
        case arrived(Route)
    }

    public enum Event: Sendable {
        /// `from` is where to start, when that's already clear.
        case chooseDestination(Place, from: Place?)
        case search(Stop)
        /// For the stop being searched for.
        case pickOnMap
        /// The stop being searched for, or picked on the map.
        case set(Place)
        case swap
        /// Routes between two places, however long ago they were asked for.
        case found([Route], from: Place, to: Place)
        case selectRoute(Route.ID)
        case startRoute(Route.ID)
        case reachedEnd
        case leftEnd
        /// One step back.
        case back
        /// All the way out.
        case cancel
    }

    public private(set) var origin: Place?
    public private(set) var destination: Place?
    /// Where things stand while no stop is being changed.
    private var resting = Step.idle
    /// Changing a stop, which going back returns from with nothing lost.
    private var detour: Step?

    public init() {}

    public var step: Step { detour ?? resting }

    public var isActive: Bool { step != .idle }

    /// The stop being searched for, or picked on the map.
    public var stopBeingChosen: Stop? {
        switch detour {
        case .searching(let stop), .pickingOnMap(let stop): stop
        default: nil
        }
    }

    /// The route being walked, if any.
    public var activeRoute: Route? {
        switch step {
        case .navigating(let route), .arrived(let route): route
        default: nil
        }
    }

    public private(set) subscript(stop: Stop) -> Place? {
        get { stop == .origin ? origin : destination }
        set { if stop == .origin { origin = newValue } else { destination = newValue } }
    }

    /// Whether the stops are on show, and can be changed.
    private var isPlanning: Bool {
        switch step {
        case .choosingStops, .findingRoutes, .routes, .noRoutes: true
        case .idle, .searching, .pickingOnMap, .navigating, .arrived: false
        }
    }

    public mutating func send(_ event: Event) {
        switch (step, event) {
        case (.idle, .chooseDestination(let place, let start)):
            destination = place
            origin = start
            settle()
        case (_, .search(let stop)) where isPlanning:
            detour = .searching(stop)
        case (.searching(let stop), .pickOnMap):
            detour = .pickingOnMap(stop)
        case (.searching(let stop), .set(let place)), (.pickingOnMap(let stop), .set(let place)):
            self[stop] = place
            settle()
        case (_, .swap) where isPlanning:
            (origin, destination) = (destination, origin)
            settle()
        case (_, .found(let routes, let from, let to)) where resting == .findingRoutes && from == origin && to == destination:
            resting = routes.first.map { .routes(routes, selected: $0.id) } ?? .noRoutes
        case (.routes(let routes, _), .selectRoute(let id)) where routes.contains(where: { $0.id == id }):
            resting = .routes(routes, selected: id)
        case (.routes(let routes, _), .startRoute(let id)):
            if let route = routes.first(where: { $0.id == id }) { resting = .navigating(route) }
        case (.navigating(let route), .reachedEnd):
            resting = .arrived(route)
        case (.arrived(let route), .leftEnd):
            resting = .navigating(route)
        case (.pickingOnMap(let stop), .back):
            detour = .searching(stop)
        case (.searching, .back):
            detour = nil
        case (_, .back) where isPlanning, (_, .cancel):
            self = DirectionsFlow()
        default:
            break
        }
    }

    /// After a stop changes: on to the routes, once there are two.
    private mutating func settle() {
        detour = nil
        resting = origin == nil || destination == nil ? .choosingStops : .findingRoutes
    }
}
