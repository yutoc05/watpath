import CampusGeo
import CampusModel
import CampusSearch
import CoreLocation
import Foundation
import Observation
import Routing
import os

/// App-wide state: what's selected, what the user is doing, and their recents.
/// Views read it; the map controller reports taps and camera moves back into it.
@Observable
final class AppModel {
    enum MapMode: String, CaseIterable, Identifiable, Sendable {
        /// Apple's map with campus doors.
        case street
        /// Buildings and the lines through them on black, as if seeing through walls.
        case path

        var id: Self { self }
    }

    enum Activity: Equatable {
        case browsing
        case searching
        /// "Choose on map": a pin stays centered while the map moves.
        case pickingLocation
        /// The two stops are up, and the routes between them.
        case directions
        /// Scrubbing along a route.
        case navigating
    }

    /// Where the walker is, and what's left of the route.
    struct NavigationStatus: Equatable {
        var place: RoutePlace?
        /// Meters.
        var distanceRemaining: Double
        var secondsRemaining: Double
    }

    /// The routes on the map, and which one is picked.
    struct RoutePreview: Equatable {
        var routes: [Route]
        var selected: Route.ID
    }

    typealias Stop = DirectionsFlow<Place>.Stop

    let campus: CampusBundle
    let bundleURL: URL
    let searchIndex: SearchIndex

    private(set) var selection: Place?
    private var browsingActivity = Activity.browsing
    private(set) var directions = DirectionsFlow<Place>()
    private(set) var navigationStatus: NavigationStatus?
    var mapMode = MapMode.street
    /// The camera moves to show this place; a new request (new id) per move.
    private(set) var cameraRequest: CameraRequest?
    /// Map center while picking a location, updated as the map moves.
    var pickerCoordinate: GeoCoordinate?
    /// Screen point where the map keeps its center (the safe-area middle).
    var mapAnchor: CGPoint?
    /// Which floor buildings are cut open at, by code, where it isn't the usual one: picked
    /// by hand, or the one a route on the map uses.
    private(set) var floors: [String: String] = [:]
    /// The building the floor picker is for: the selected one, or the one zoomed in on.
    var focusedBuilding: String?
    /// Height of the place card when it first opens.
    static let cardPeekHeight = 300.0
    /// How much of the screen the place card covers, so the map frames places above it.
    var cardHeight = AppModel.cardPeekHeight
    /// How far down from the safe area the bar at the top reaches, with a little room below it.
    var topClearance = 66.0
    private(set) var recents: RecentList<Place>

    @ObservationIgnored private let locationManager = CLLocationManager()
    @ObservationIgnored private let recentsURL: URL?
    /// Built off the main thread at launch, since nothing needs it until directions start.
    @ObservationIgnored private let router: Task<Router?, Never>
    /// What `floors` was before directions changed it.
    @ObservationIgnored private var floorsBeforeRoute: [String: String]?
    private static let logger = Logger(subsystem: "ca.yutochau.watpath", category: "app")

    struct CameraRequest: Equatable {
        let id = UUID()
        let place: Place
        /// Puts the place under the pin that picks a location, rather than clear of the card.
        var isUnderPin = false
    }

    /// What the user is doing right now, whether or not they're getting directions.
    var activity: Activity {
        switch directions.step {
        case .idle: browsingActivity
        case .pickingOnMap: .pickingLocation
        case .searching: .searching
        case .choosingStops, .findingRoutes, .routes, .noRoutes: .directions
        case .navigating, .arrived: .navigating
        }
    }

    /// The place the map marks: the one selected, or where the directions lead.
    var markedPlace: Place? {
        directions.destination ?? selection
    }

    var isAtEndOfRoute: Bool {
        if case .arrived = directions.step { true } else { false }
    }

    var routePreview: RoutePreview? {
        guard case .routes(let routes, let selected) = directions.step else { return nil }
        return RoutePreview(routes: routes, selected: selected)
    }

    /// Where the phone is, if the system knows.
    var currentLocation: GeoCoordinate? {
        locationManager.location.map { GeoCoordinate($0.coordinate) }
    }

    /// Why there's no location, if there isn't.
    var locationProblem: String? {
        if [.denied, .restricted].contains(locationManager.authorizationStatus) { return "Turned off in Settings" }
        return currentLocation == nil ? "Not available" : nil
    }

    init(campus: CampusBundle, bundleURL: URL) {
        self.campus = campus
        self.bundleURL = bundleURL
        searchIndex = SearchIndex(campus: campus)
        router = Task.detached(priority: .utility) {
            do {
                return try Router(graph: WalkGraph.load(from: bundleURL), campus: campus)
            } catch {
                Logger(subsystem: "ca.yutochau.watpath", category: "app").error("Couldn't load the walking graph: \(error.localizedDescription, privacy: .public)")
                return nil
            }
        }
        recentsURL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?
            .appendingPathComponent("recents.json")
        recents = RecentList()
        if ProcessInfo.processInfo.arguments.contains("-resetRecents"), let recentsURL {
            try? FileManager.default.removeItem(at: recentsURL)  // UI tests start from a clean slate
        }
        recents = loadRecents()
    }

    // MARK: Floors

    /// The floor a building is cut open at.
    func floor(of building: Building) -> String {
        floors[building.code] ?? building.shown
    }

    func showFloor(_ name: String, in code: String) {
        floors[code] = name
    }

    /// Opens the buildings along the picked route at the floors it uses.
    private func showFloorsOfRoute() {
        guard let preview = routePreview, let route = preview.routes.first(where: { $0.id == preview.selected }) else { return }
        let before = floorsBeforeRoute ?? floors
        floorsBeforeRoute = before
        floors = before.merging(route.mainFloors) { $1 }
    }

    /// Puts every building back as it was, other than one just walked into.
    private func restoreFloors(arrivedOn level: WalkGraph.Level? = nil) {
        guard let before = floorsBeforeRoute else { return }
        floorsBeforeRoute = nil
        floors = before
        if let level { floors[level.building] = level.floor }
    }

    // MARK: Selection

    /// Selects `place` (or clears the selection). `focus` moves the camera to it and
    /// `remember` adds it to Recents, both for selections made outside the map.
    func select(_ place: Place?, focus: Bool = false, remember: Bool = false) {
        selection = place
        browsingActivity = .browsing
        guard let place else { return }
        if case .campus(.door(let id)) = place, let door = campus.door(id: id), let floor = door.floor {
            showFloor(floor, in: door.building)  // the way in is only seen with its floor open
        }
        if focus { cameraRequest = CameraRequest(place: place) }
        if remember { addToRecents(place) }
    }

    func beginSearch() {
        browsingActivity = .searching
    }

    func endSearch() {
        if directions.isActive {
            advanceDirections(.back)
        } else if browsingActivity == .searching {
            browsingActivity = .browsing
        }
    }

    // MARK: Choose on map

    /// The pin starts on the stop it's for, if there is one yet, and otherwise wherever the map is.
    func beginPickingLocation() {
        if let stop = directions.stopBeingChosen {
            advanceDirections(.pickOnMap)
            if let place = directions[stop] { cameraRequest = CameraRequest(place: place, isUnderPin: true) }
        } else {
            selection = nil
            browsingActivity = .pickingLocation
        }
    }

    func finishPickingLocation() {
        guard let coordinate = pickerCoordinate else { return cancelPickingLocation() }
        let place = Place.droppedPin(pin(at: coordinate))
        if directions.isActive {
            setStop(place)
        } else {
            select(place, remember: true)
        }
    }

    func cancelPickingLocation() {
        if directions.isActive {
            advanceDirections(.back)
        } else {
            browsingActivity = .browsing
        }
    }

    /// In the Path Map a pin is somewhere indoors, on the floor its building is cut open at.
    private func pin(at coordinate: GeoCoordinate) -> DroppedPin {
        guard mapMode == .path else { return DroppedPin(coordinate) }
        let plane = MapPlane(origin: campus.origin), point = plane.planar(coordinate)
        let building = campus.buildings.first { building in
            building.parts.contains { PolygonGeometry.contains(([$0.outline] + $0.holes).map { $0.map(plane.planar) }, point) }
        }
        let level = building.map { WalkGraph.Level(building: $0.code, floor: floor(of: $0)) }
        let hasHalls = campus.corridors.contains { $0.building == level?.building && $0.floor == level?.floor }
        return DroppedPin(coordinate, isIndoors: true, level: hasHalls ? level : nil)
    }

    // MARK: Directions

    /// Directions to the selected place, from where the phone is if that's on campus.
    func beginDirections() {
        guard let selection else { return }
        let start = currentLocation.flatMap { isNearCampus($0) ? Place.currentLocation($0) : nil }
        advanceDirections(.chooseDestination(selection, from: start))
    }

    /// Searches for another place to start from, or to go to.
    func change(_ stop: Stop) {
        advanceDirections(.search(stop))
    }

    /// Sets the stop being searched for, or picked on the map.
    func setStop(_ place: Place, remember: Bool = false) {
        if remember { addToRecents(place) }
        advanceDirections(.set(place))
    }

    func swapStops() {
        advanceDirections(.swap)
    }

    /// Every change to the directions goes through here, so that the routes and the floors the
    /// buildings are open at keep up with it.
    private func advanceDirections(_ event: DirectionsFlow<Place>.Event) {
        let before = directions
        directions.send(event)
        guard directions != before else { return }
        switch directions.step {
        case .findingRoutes:
            restoreFloors()
            findRoutes()
        case .routes: showFloorsOfRoute()
        case .navigating, .arrived: break
        case .idle, .choosingStops, .searching, .pickingOnMap, .noRoutes: restoreFloors()
        }
    }

    private func findRoutes() {
        guard let origin = directions.origin, let destination = directions.destination else { return }
        Task {
            let router = await router.value
            let routes = await Task.detached(priority: .userInitiated) {
                guard let router, origin != destination, let start = router.endpoint(for: origin), let end = router.endpoint(for: destination)
                else { return [Route]() }
                return router.routes(from: start, to: end)
            }.value
            advanceDirections(.found(routes, from: origin, to: destination))
        }
    }

    func selectRoute(_ id: Route.ID) {
        advanceDirections(.selectRoute(id))
    }

    /// Navigation happens on the Path Map, which steps aside by itself outdoors.
    func startRoute(_ id: Route.ID) {
        mapMode = .path
        advanceDirections(.startRoute(id))
    }

    /// The map reports this as the walker moves, when anything on the card would change.
    func updateNavigation(_ status: NavigationStatus, isAtEnd: Bool) {
        navigationStatus = status
        if isAtEnd != isAtEndOfRoute {
            advanceDirections(isAtEnd ? .reachedEnd : .leftEnd)
        }
    }

    /// Back to the place's card: the one directions began from or, after a walk, the one it led to.
    func endDirections() {
        restoreFloors(arrivedOn: isAtEndOfRoute ? directions.activeRoute?.lastLevel : nil)
        if directions.activeRoute != nil, let destination = directions.destination {
            if case .currentLocation = destination {} else { selection = destination }
        }
        advanceDirections(.cancel)
        navigationStatus = nil
    }

    /// Whether anywhere on campus is near enough to walk from here.
    private func isNearCampus(_ coordinate: GeoCoordinate) -> Bool {
        let plane = MapPlane(origin: campus.origin), point = plane.planar(coordinate)
        let outlines = campus.buildings.flatMap { $0.parts.map { $0.outline.map(plane.planar) } }
        guard let nearest = PolygonGeometry.nearestPoint(onLines: outlines, to: point) else { return false }
        let offset = nearest - point
        return (offset * offset).sum().squareRoot() < TimeModel.standard.maximumSnapMeters
    }

    // MARK: Location

    func requestLocationPermission() {
        if locationManager.authorizationStatus == .notDetermined {
            locationManager.requestWhenInUseAuthorization()
        }
    }

    // MARK: Recents

    func clearRecents() {
        recents.removeAll()
        saveRecents()
    }

    private func addToRecents(_ place: Place) {
        recents.add(place)
        saveRecents()
    }

    private func loadRecents() -> RecentList<Place> {
        guard let recentsURL, let data = try? Data(contentsOf: recentsURL) else { return RecentList() }
        do {
            var stored = try JSONDecoder().decode(RecentList<Place>.self, from: data)
            // Doors can disappear when the map data is re-imported.
            for place in stored.items where place.summary(in: campus) == nil {
                stored.remove(place)
            }
            return stored
        } catch {
            Self.logger.error("Discarding unreadable recents: \(error.localizedDescription, privacy: .public)")
            return RecentList()
        }
    }

    private func saveRecents() {
        guard let recentsURL else { return }
        do {
            try FileManager.default.createDirectory(at: recentsURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(recents).write(to: recentsURL, options: .atomic)
        } catch {
            Self.logger.error("Couldn't save recents: \(error.localizedDescription, privacy: .public)")
        }
    }
}

nonisolated extension Router {
    func endpoint(for place: Place) -> Endpoint? {
        switch place {
        case .campus(.building(let code)): endpoint(building: code)
        case .campus(.door(let id)): endpoint(door: id)
        case .mapItem(let item): endpoint(at: item.coordinate, surface: .outdoors)
        case .droppedPin(let pin): endpoint(pin: pin)
        case .currentLocation(let coordinate): endpoint(at: coordinate, surface: .outdoors)
        }
    }
}
