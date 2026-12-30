import CampusGeo
import CampusModel
import CampusScene
import MapKit
import Routing
import UIKit
import os

/// The campus map in both modes. MapKit owns gestures and the camera in both, so
/// switching modes never moves it. Over it stand the 3D campus, whole in Street mode and cut
/// open in Path mode, and an overlay of labels, doors and routes, both drawn from MapKit's
/// camera every frame (ADR-005).
///
/// It reports user actions through closures and takes app state through `apply…`;
/// it never owns app state itself.
final class CampusMapController: UIView, MKMapViewDelegate, UIGestureRecognizerDelegate {
    /// How long buildings take to open up, or close again.
    private static let revealSeconds = 0.65
    private static let logger = Logger(subsystem: "ca.yutochau.watpath", category: "map")
    /// How far inside a building with no halls drawn the pin lands.
    private static let snapInset = 3.0
    /// How far the map leans back at first, in degrees, so buildings stand up from it.
    static let tilt = 45.0
    /// What Apple labels around the campus, besides streets: only what's out in the open. The buildings
    /// there are ours, and would cut off the names of the shops inside them.
    private static let neighborhood: [MKPointOfInterestCategory] = [.park, .publicTransport]
    /// From far enough up Apple draws no buildings, and its map needs nothing from us. Ours sink
    /// into the ground on the way there, and then the ground fades too, in meters from the map.
    private static let citySinks = 4_500.0...6_500.0
    private static let landFades = 6_000.0...7_500.0
    /// Picking a spot indoors means seeing the lines, so the map comes in at least this close.
    private static let pickingDistance = 700.0
    /// How close to look at a place that the pin starts on.
    private static let underPinDistance = 400.0
    /// A finger held still this many seconds before lifting doesn't flick.
    private static let flickPause = 0.1
    /// How long the map takes to move to something picked, and how much longer for each time that
    /// doubles or halves its distance. `-glideSeconds` slows it down, so that a test has the time to
    /// touch the map on the way.
    private static let glideSeconds = UserDefaults.standard.object(forKey: "glideSeconds").map { _ in UserDefaults.standard.double(forKey: "glideSeconds") } ?? 0.25
    private static let glideSecondsPerDoubling = 0.07
    /// The most a glide moves on in a frame. The card coming up can hold one back, and the map
    /// would otherwise jump most of the way.
    private static let glideStep = 1.0 / 30
    /// How far to look down on the destination when navigation ends.
    private static let arrivalDistance = 400.0
    private static let controlsGap = 6.0
    /// Margin around a route shown whole, in points.
    private static let routeMargin = UIEdgeInsets(top: 60, left: 64, bottom: 36, right: 64)
    /// How close and how far to come when framing a route, in meters.
    private static let routeDistances = 180.0...3_000.0
    /// How many frames after MapKit reports a camera the street map is on screen as seen from
    /// it. Everything of ours waits as long, or it would slide against the streets as the
    /// map moves. Measured with tools/pan_lag; `-mapFrameDelay 0` turns the wait off.
    private static let mapFrameDelay = UserDefaults.standard.object(forKey: "mapFrameDelay").map { _ in UserDefaults.standard.integer(forKey: "mapFrameDelay") } ?? 2
    /// How fast a building changes floors: the share of the way left shrinks by a factor of
    /// e this many times a second.
    private static let floorRate = 9.0
    /// A train on screen is redrawn this many times a second when nothing else moves. It goes a
    /// pixel each time from the second distance, in meters, so from further away it takes fewer.
    /// Past the third it isn't drawn, since it would be a speck.
    private static let trainFrameRate = 30.0, trainPixelDistance = 1_200.0, trainDistance = 4_500.0
    /// Below this camera distance, the building in the middle of the screen is the one being
    /// looked at.
    private static let focusDistance = 480.0

    let mapView = MKMapView()
    var onSelect: ((Place?) -> Void)?
    /// While picking a location: the coordinate under the pin, as the map moves.
    var onPickerCoordinateChange: ((GeoCoordinate) -> Void)?
    /// Screen point (in this view) where MapKit keeps the camera center.
    var onAnchorChange: ((CGPoint) -> Void)?
    /// The building being looked at in the Path Map, or nil when that's all of campus.
    var onFocus: ((String?) -> Void)?
    /// While navigating: what's left of the route, whenever the card would show a change.
    var onNavigationStatus: ((AppModel.NavigationStatus, Bool) -> Void)?
    /// Height of the card over the bottom of the map; selections and routes are framed above it.
    var cardHeight = 300.0 {
        didSet {
            if cardHeight != oldValue { frameSelectedRoute() }
        }
    }
    /// How far down from the safe area the bar at the top reaches. The buttons go below it, and
    /// so does whatever is framed.
    var topClearance = 66.0 {
        didSet {
            guard topClearance != oldValue else { return }
            controlsTop?.constant = topClearance + Self.controlsGap
            frameSelectedRoute()
        }
    }
    /// While set, tapping the map selects nothing: it's busy showing something else.
    var isSelectionLocked = false
    var isPicking = false {
        didSet {
            guard isPicking != oldValue else { return }
            focusedCamera = nil  // the pin decides which building that is now, or no longer does
            guard isPicking else { return }
            snapPickerIntoPathIfNeeded()
            comeCloseEnoughToPick()
            let center = GeoCoordinate(mapView.centerCoordinate)
            Task { @MainActor [weak self] in self?.onPickerCoordinateChange?(center) }
        }
    }

    private let campus: CampusBundle
    private let plane: MapPlane
    private lazy var controls = MapControlsView(mapView: mapView)
    private var controlsTop: NSLayoutConstraint?
    private let campusScene = CampusSceneView()
    private let overlay: CampusOverlayView
    private let picker: BuildingPicker
    /// Which floor every building is cut open at, once the 3D scene has loaded.
    private var cutaway: Cutaway?
    /// Where the roofs of each building's parts are, in meters, by code.
    private var roofs: [String: [Double]] = [:]
    /// The light rail, once the 3D scene has loaded, and how long it has been running for.
    private var trainLine: TrainLine?
    private var trainSeconds = 0.0
    /// Everywhere a goose could be, once the 3D scene has loaded, and where they are this time.
    private var gooseHabitat: SceneFile.Habitat?
    private var geese: [Goose] = []
    /// Floors to show other than the usual ones, by building code.
    private var floors: [String: String] = [:]
    private var usualFloors: [String: String]
    private var focus: String?
    private var focusedCamera: MapCameraState?
    private var focusedSelection: Place?
    private let navigationOverlay = NavigationOverlayView()
    private var mode = AppModel.MapMode.street
    /// Whether buildings are open, or opening. Navigation closes them outdoors.
    private var isOpen = false
    /// How far open they are, from 0 (Street Map) to 1 (Path Map), at a steady pace.
    private var openness = 0.0
    private var displayLink: CADisplayLink?
    /// What there was to draw at the end of each of the last few frames, newest last.
    private var moments: [Moment] = []
    private var lastFrame: CFTimeInterval?
    /// Everything that moves during navigation. Nil the rest of the time.
    private var rig: NavigationRig?
    /// The camera while navigating. It's kept here because MapKit doesn't always hear it:
    /// see `advanceNavigation`.
    private var navigationCamera: MapCameraState?
    /// The camera's trip to the start of the route.
    private var flight: CameraFlight?
    /// The map on its way to something picked, and the camera it ends at.
    private var glide: (flight: CameraFlight, target: MapCameraState)?
    /// Whether the touch that's down now caught the map on its way somewhere.
    private var touchStoppedGlide = false
    private var reportedStatus: AppModel.NavigationStatus?
    private var reportedAtEnd = false
    private let scrubPan = UIPanGestureRecognizer()
    /// Fingers coming down, which stop whatever moves before any drag has started.
    private let touchDown = TouchDownRecognizer()
    private let scrubPinch = UIPinchGestureRecognizer()
    /// What the drag under way does, settled by which way it first moved, so a walk
    /// doesn't wander into a turn when the finger drifts.
    private var scrubAxis: ScrubAxis?
    private var lastScrubMove: CFTimeInterval = 0
    /// One finger of a pinch can register as a drag first, and lifting it mustn't flick.
    private var touchIsPinch = false

    private struct Moment {
        var camera: MapCameraState
        var pose: NavigationRig.Pose?
    }

    private enum ScrubAxis {
        case walk, turn
    }
    private let pathPan = UIPanGestureRecognizer()
    /// While panning the Path Map: the point the finger is holding.
    private var pathPanAnchor: SIMD3<Double>?
    /// Building outlines on the map plane, one for each part, for hit-testing taps and snapping.
    private let outlines: [BuildingPicker.Footprint]
    /// Everywhere indoors with a way through, and the buildings with none: the places a pin
    /// can stand when it needs to be somewhere walkable.
    private let walkableLines: [(corridor: Corridor?, points: [SIMD2<Double>])]
    private let linelessOutlines: [[[SIMD2<Double>]]]
    private var appliedSelection: Place?
    private var appliedCameraRequest: UUID?
    private var appliedRoutePreview: AppModel.RoutePreview?

    init(campus: CampusBundle) {
        let plane = MapPlane(origin: campus.origin)
        self.campus = campus
        self.plane = plane
        outlines = campus.buildings.flatMap { building in
            building.parts.enumerated().map { index, part in
                BuildingPicker.Footprint(code: building.code, part: index, rings: ([part.outline] + part.holes).map { $0.map(plane.planar) })
            }
        }
        picker = BuildingPicker(footprints: outlines)
        overlay = CampusOverlayView(campus: campus, plane: plane, picker: picker)
        usualFloors = Dictionary(uniqueKeysWithValues: campus.buildings.map { ($0.code, $0.shown) })
        let lines = campus.corridors.map { (corridor: Corridor?.some($0), points: $0.points.map(plane.planar)) }
            + campus.connections.flatMap(\.paths).map { (corridor: nil, points: $0.points.map(plane.planar)) }
        walkableLines = lines
        let traced = Set(campus.corridors.compactMap(\.building))
        linelessOutlines = outlines.filter { outline in
            !traced.contains(outline.code) && !lines.contains { line in line.points.contains { PolygonGeometry.contains(outline.rings, $0) } }
        }.map(\.rings)
        super.init(frame: .zero)

        mapView.delegate = self
        // Flat, because the campus drawn over it is, and light, because the campus is in daylight.
        let configuration = MKStandardMapConfiguration(elevationStyle: .flat)
        configuration.pointOfInterestFilter = MKPointOfInterestFilter(including: Self.neighborhood)
        mapView.preferredConfiguration = configuration
        mapView.overrideUserInterfaceStyle = .light
        mapView.showsUserLocation = true
        mapView.camera = MKMapCamera(lookingAtCenter: Self.campusCenter(campus).clCoordinate, fromDistance: 2_400, pitch: Self.tilt, heading: 0)
        addSubview(mapView)

        addSubview(overlay)
        layerScene(underLogo: true)
        addSubview(navigationOverlay)
        NotificationCenter.default.addObserver(self, selector: #selector(scatterGeese), name: UIApplication.willEnterForegroundNotification, object: nil)

        controls.translatesAutoresizingMaskIntoConstraints = false
        addSubview(controls)
        let controlsTop = controls.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: topClearance + Self.controlsGap)
        self.controlsTop = controlsTop
        NSLayoutConstraint.activate([
            controlsTop,
            controls.trailingAnchor.constraint(equalTo: safeAreaLayoutGuide.trailingAnchor, constant: -12),
        ])

        // Single taps select buildings. Our own double-tap recognizer makes single taps
        // wait for it to fail, so MapKit's double-tap zoom doesn't also select.
        let doubleTap = QuickDoubleTapRecognizer(target: nil, action: nil)
        doubleTap.cancelsTouchesInView = false
        doubleTap.delegate = self
        let tap = UITapGestureRecognizer(target: self, action: #selector(handleTap))
        tap.require(toFail: doubleTap)
        tap.delegate = self
        mapView.addGestureRecognizer(doubleTap)
        mapView.addGestureRecognizer(tap)

        pathPan.addTarget(self, action: #selector(handlePathPan))
        pathPan.isEnabled = false
        pathPan.delegate = self
        mapView.addGestureRecognizer(pathPan)

        scrubPan.addTarget(self, action: #selector(handleScrub))
        scrubPan.isEnabled = false
        // On this view, not the map, which is hidden for much of a walk. That leaves this
        // view taking the touches, and a plain view only gets the first finger of a pinch.
        isMultipleTouchEnabled = true
        scrubPan.maximumNumberOfTouches = 1
        scrubPan.delegate = self
        addGestureRecognizer(scrubPan)
        scrubPinch.addTarget(self, action: #selector(handleScrubPinch))
        scrubPinch.isEnabled = false
        scrubPinch.delegate = self
        addGestureRecognizer(scrubPinch)
        touchDown.addTarget(self, action: #selector(handleTouchDown))
        touchDown.cancelsTouchesInView = false
        touchDown.delegate = self
        addGestureRecognizer(touchDown)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    override func layoutSubviews() {
        super.layoutSubviews()
        for view in [mapView, campusScene, overlay, navigationOverlay] as [UIView] { view.frame = bounds }
        reportAnchor()
        syncOverlays()
    }

    override func safeAreaInsetsDidChange() {
        super.safeAreaInsetsDidChange()
        reportAnchor()
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        displayLink?.invalidate()
        displayLink = nil
        guard window != nil else { return }
        let link = CADisplayLink(target: self, selector: #selector(displayFrame))
        link.add(to: .main, forMode: .common)
        displayLink = link
        lastFrame = nil
    }

    /// Loads the 3D campus and fades it in over the street map.
    func loadScene(from directory: URL) async {
        do {
            let (renderer, scene) = try await SceneRenderer.load(from: directory)
            roofs = Dictionary(uniqueKeysWithValues: scene.buildings.map { ($0.code, $0.roofs) })
            trainLine = TrainLine(tracks: scene.tracks)
            cutaway = Cutaway(scene)
            gooseHabitat = scene.geese
            scatterGeese()
            overlay.keepBadges(of: Set(scene.bridges.filter { $0.run.count > 0 }.map(\.id)))
            moveFloors(seconds: .infinity)
            campusScene.show(renderer)
            syncOverlays()
            UIView.animate(withDuration: 0.4) { self.campusScene.alpha = 1 }
        } catch {
            Self.logger.error("3D campus unavailable: \(error)")
        }
    }

    /// They've moved every time the app is opened.
    @objc private func scatterGeese() {
        guard let gooseHabitat else { return }
        var generator = SystemRandomNumberGenerator()
        geese = Geese.scattered(over: gooseHabitat, using: &generator)
    }

    // MARK: Applying app state

    func apply(mode newMode: AppModel.MapMode, animated: Bool) {
        guard newMode != mode else { return }
        mode = newMode
        enableMapGestures()
        open(mode == .path, animated: animated)
        if isPicking {
            snapPickerIntoPathIfNeeded()
            comeCloseEnoughToPick()
        }
    }

    func apply(floors newFloors: [String: String]) {
        guard newFloors != floors else { return }
        floors = newFloors
        if isPicking { snapPickerIntoPathIfNeeded() }
    }

    func apply(selection: Place?) {
        appliedSelection = selection
    }

    /// Cuts the buildings open, or closes them up. The camera doesn't move.
    private func open(_ open: Bool, animated: Bool) {
        isOpen = open
        if !animated || UIAccessibility.isReduceMotionEnabled { openness = open ? 1 : 0 }
    }

    /// `openness`, easing in and out.
    private var reveal: Double { openness * openness * (3 - 2 * openness) }

    /// Who moves the map: nobody but the scrub gesture while navigating, and otherwise
    /// MapKit, except for the Path Map's own one-finger pan.
    private func enableMapGestures() {
        let navigating = rig != nil
        mapView.isScrollEnabled = !navigating && mode == .street
        mapView.isZoomEnabled = !navigating
        mapView.isRotateEnabled = !navigating
        mapView.isPitchEnabled = !navigating
        pathPan.isEnabled = !navigating && mode == .path
        scrubPan.isEnabled = navigating
        scrubPinch.isEnabled = navigating
    }

    func apply(cameraRequest: AppModel.CameraRequest?) {
        guard let cameraRequest, cameraRequest.id != appliedCameraRequest else { return }
        appliedCameraRequest = cameraRequest.id
        guard let summary = cameraRequest.place.summary(in: campus) else { return }
        if cameraRequest.isUnderPin {
            var camera = settledCamera
            camera.center = summary.coordinate
            camera.distance = Self.underPinDistance
            return glide(to: camera)
        }
        let camera = switch cameraRequest.place {
        case .campus(.building(let code)): camera(showing: summary.coordinate, distance: campus.building(code: code).map(framingDistance) ?? 400)
        case .campus(.door): camera(showing: summary.coordinate, distance: 280)
        case .mapItem, .droppedPin, .currentLocation: camera(showing: summary.coordinate, distance: 700)
        }
        glide(to: camera)
    }

    /// Shows routes on both maps, or clears them with nil, and frames the picked one.
    func apply(routePreview: AppModel.RoutePreview?) {
        guard routePreview != appliedRoutePreview else { return }
        appliedRoutePreview = routePreview
        let selected = routePreview?.routes.first { $0.id == routePreview?.selected }
        let others = routePreview?.routes.filter { $0.id != routePreview?.selected } ?? []

        overlay.show(route: selected, alternatives: others, plane: plane)
        frameSelectedRoute()
    }

    /// Fits the picked route between the top of the map and the card, seen from above.
    private func frameSelectedRoute() {
        guard let preview = appliedRoutePreview, let route = preview.routes.first(where: { $0.id == preview.selected }) else { return }
        let band = visibleBand.inset(by: Self.routeMargin)
        guard band.height > 40, bounds.height > 0 else { return }

        // The route's extent along the screen's axes, which the heading turns.
        let heading = settledCamera.heading * .pi / 180
        let right = SIMD2(cos(heading), -sin(heading)), up = SIMD2(sin(heading), cos(heading))
        let points = route.points.map { plane.planar($0.coordinate) }
        let across = points.map { ($0 * right).sum() }, along = points.map { ($0 * up).sum() }
        guard let west = across.min(), let east = across.max(), let south = along.min(), let north = along.max() else { return }
        let middle = right * ((west + east) / 2) + up * ((south + north) / 2)

        // Looking straight down, the screen's height covers 2·altitude·tan(FOV/2) of ground.
        let model = MapKitCameraModel.measured
        let metersPerPoint = max((east - west) / Double(band.width), (north - south) / Double(band.height))
        let distance = metersPerPoint * Double(bounds.height) / (2 * model.altitudeScale * tan(model.verticalFieldOfView * .pi / 360))
        let clamped = min(max(distance, Self.routeDistances.lowerBound), Self.routeDistances.upperBound)
        glide(to: cameraState(
            drawing: SIMD3(middle, 0), at: SIMD2(Double(band.midX), Double(band.midY)), distance: clamped, heading: settledCamera.heading, pitch: 0
        ))
    }

    // MARK: Path Map

    @objc private func displayFrame(_ link: CADisplayLink) {
        // A frame's real length, so a dropped one doesn't slow the walker down.
        let seconds = lastFrame.map { min(link.timestamp - $0, 0.1) } ?? 0
        lastFrame = link.timestamp
        if rig != nil { advanceNavigation(seconds: seconds) }
        advanceGlide(seconds: seconds)
        let step = seconds / Self.revealSeconds
        openness = isOpen ? min(openness + step, 1) : max(openness - step, 0)
        moveFloors(seconds: UIAccessibility.isReduceMotionEnabled ? .infinity : seconds)
        trainSeconds += seconds
        moments.append(Moment(camera: currentCamera, pose: rig?.pose))
        if moments.count > Self.mapFrameDelay + 1 { moments.removeFirst() }
        syncOverlays()
        updateFocus()
    }

    /// Moves every building on toward the floor it should show.
    private func moveFloors(seconds: Double) {
        guard var cutaway else { return }
        var targets = usualFloors.merging(floors) { $1 }.compactMap { code, name -> (building: Int, level: Double)? in
            guard let building = cutaway.index(of: code), let level = cutaway.level(of: name, in: building) else { return nil }
            return (building, level)
        }
        if let rig {
            // On stairs, the building opens up at the pace of the climb.
            for floor in rig.pose.floors {
                guard let building = cutaway.index(of: floor.building),
                      let from = cutaway.level(of: floor.from, in: building), let to = cutaway.level(of: floor.to, in: building)
                else { continue }
                targets.removeAll { $0.building == building }
                targets.append((building, from + (to - from) * floor.share))
            }
        }
        let share = 1 - exp(-seconds * Self.floorRate)
        for (building, level) in targets {
            let left = level - cutaway[building]
            cutaway[building] = abs(left) < 0.004 ? level : cutaway[building] + left * share
        }
        self.cutaway = cutaway
    }

    /// How high part of a building stands now: its roof, or where it's cut open.
    private func height(of code: String, part: Int) -> Double {
        let roof = roofs[code].flatMap { $0.indices.contains(part) ? $0[part] : $0.max() } ?? 0
        guard openness > 0, let cutaway, let building = cutaway.index(of: code) else { return roof }
        return roof + (cutaway.top(building) - roof) * reveal
    }

    private func height(of footprint: BuildingPicker.Footprint) -> Double {
        height(of: footprint.code, part: footprint.part)
    }

    /// The trains in view, or one standing at the station for people who'd rather nothing moved,
    /// or need their battery.
    private func trains(seenBy camera: SceneCamera, from distance: Double) -> [Train] {
        guard let trainLine, distance < Self.trainDistance else { return [] }
        let isStill = UIAccessibility.isReduceMotionEnabled || ProcessInfo.processInfo.isLowPowerModeEnabled
        let rate = Self.trainFrameRate * min(Self.trainPixelDistance / distance, 1)
        let seconds = (trainSeconds * rate).rounded(.down) / rate
        return trainLine.visible(isStill ? trainLine.parked : trainLine.trains(at: seconds), from: camera)
    }

    /// How high someone at a spot on the map stands, as far as the map shows: on the floor
    /// it's cut open at, in a building, or on the ground.
    private func standingHeight(at point: SIMD2<Double>) -> Double {
        guard openness > 0, let cutaway,
              let code = outlines.first(where: { PolygonGeometry.contains($0.rings, point) })?.code,
              let building = cutaway.index(of: code)
        else { return 0 }
        return cutaway.ground(building) * reveal
    }

    /// Works out which building is being looked at, when the camera has moved.
    private func updateFocus() {
        let camera = currentCamera
        guard camera != focusedCamera || isOpen != (focusedCamera != nil) || focusedSelection != appliedSelection else { return }
        focusedCamera = isOpen ? camera : nil
        focusedSelection = appliedSelection
        var code: String?
        if isOpen, rig == nil {
            // The pin says more about where to look than whatever was selected before it.
            code = switch isPicking ? nil : appliedSelection {
            case .campus(.building(let selected)): selected
            case .campus(.door(let id)): campus.door(id: id)?.building
            default: nil
            }
            if code == nil, camera.distance <= (isPicking ? Self.pickingDistance : Self.focusDistance) {
                let middle = isPicking ? SIMD2(Double(bounds.midX) + cameraAnchor.x, Double(bounds.midY) + cameraAnchor.y) : SIMD2(Double(visibleBand.midX), Double(visibleBand.midY))
                code = picker.building(at: middle, projector: projector(for: camera), height: height(of:))?.code
            }
        }
        guard code != focus else { return }
        focus = code
        Task { @MainActor [weak self] in self?.onFocus?(code) }
    }

    /// Redraws what we draw ourselves, from the camera that Apple's map on screen is seen
    /// from. That's a little behind the one MapKit reports, unless we cover the map entirely.
    private func syncOverlays() {
        guard bounds.height > 0 else { return }
        let now = Moment(camera: currentCamera, pose: rig?.pose)
        if !moments.isEmpty { moments[moments.count - 1] = now }
        let moment = openness < 1 ? moments.first ?? now : now
        let state = moment.camera, pose = rig == nil ? nil : moment.pose ?? now.pose
        let projector = projector(for: state)
        // Close up, a highlighted destination would fill the screen. The flag marks it.
        let selection = rig == nil ? appliedSelection : nil
        var building: String? = if case .campus(.building(let code)) = selection { code } else { nil }
        // Inside, that dims the others, and a route may go through those.
        if reveal > 0, appliedRoutePreview != nil { building = nil }
        layerScene(underLogo: openness < 1)
        let camera = SceneCamera(projector)
        campusScene.update(SceneRenderer.Frame(
            camera: camera,
            reveal: reveal,
            selected: building.flatMap { cutaway?.index(of: $0) },
            walker: pose?.walker,
            cutaway: cutaway,
            trains: trains(seenBy: camera, from: state.distance),
            geese: geese,
            city: Self.left(of: Self.citySinks, from: state.distance),
            land: Self.left(of: Self.landFades, from: state.distance),
            scale: traitCollection.displayScale
        ))
        overlay.update(
            CampusOverlayView.Frame(projector: projector, distance: state.distance, reveal: reveal, cutaway: cutaway),
            plane: plane,
            selection: selection,
            userLocation: mapView.userLocation.location,
            height: height(of:part:),
            standing: standingHeight(at:),
            isHidden: { [picker] in picker.hides($0, from: projector.pose.eye, height: height(of:)) }
        )
        if let pose { navigationOverlay.update(projector: projector, pose: pose, cutaway: reveal > 0.5 ? cutaway : nil) }
    }

    /// All before the first distance, none after the last.
    private static func left(of range: ClosedRange<Double>, from distance: Double) -> Double {
        min(max((range.upperBound - distance) / (range.upperBound - range.lowerBound), 0), 1)
    }

    /// While Apple's map shows around the campus, its logo and legal link have to show too,
    /// so the campus goes inside the map view, right above the map itself. Once the buildings
    /// are open the campus covers everything, and stays on screen while the map is hidden.
    private func layerScene(underLogo: Bool) {
        guard campusScene.superview !== (underLogo ? mapView : self) else { return }
        if underLogo {
            mapView.insertSubview(campusScene, at: min(1, mapView.subviews.count))
        } else {
            insertSubview(campusScene, belowSubview: overlay)
        }
    }

    /// The camera everything we draw is drawn from.
    private var currentCamera: MapCameraState {
        navigationCamera ?? MapCameraState(mapView.camera)
    }

    private func projector(for state: MapCameraState) -> PinholeProjector {
        PinholeProjector(state: state, plane: plane, model: .measured, viewportSize: viewportSize, anchor: cameraAnchor)
    }

    /// In the Path Map, a pin out in the black is nowhere. The map slides so that it lands on
    /// the nearest place someone could be walking.
    private func snapPickerIntoPathIfNeeded() {
        guard isPicking, mode == .path else { return }
        var camera = settledCamera
        let center = plane.planar(camera.center)
        guard !outlines.contains(where: { PolygonGeometry.contains($0.rings, center) }) else { return }
        var candidates = linelessOutlines.map {
            PolygonGeometry.nearestPointInside($0, center, inset: Self.snapInset)
        }
        let lines = walkableLines.filter { line in
            guard let corridor = line.corridor, let code = corridor.building else { return true }
            return corridor.floor == floors[code] ?? usualFloors[code]
        }.map(\.points)
        if let onLine = PolygonGeometry.nearestPoint(onLines: lines, to: center) {
            candidates.append(onLine)
        }
        guard let target = candidates.min(by: { length($0 - center) < length($1 - center) }) else { return }
        camera.center = plane.coordinate(fromPlanar: target)
        glide(to: camera)
    }

    private func comeCloseEnoughToPick() {
        var camera = settledCamera
        guard mode == .path, camera.distance > Self.pickingDistance else { return }
        camera.distance = Self.pickingDistance
        glide(to: camera)
    }

    // MARK: Navigation

    /// Starts navigating `route`, or stops with nil.
    func apply(navigation route: Route?) {
        guard (route == nil) != (rig == nil) else { return }
        if let route {
            let rig = NavigationRig(route: route, plane: plane)
            self.rig = rig
            glide = nil
            flight = CameraFlight(from: MapCameraState(mapView.camera), seconds: rig.tuning.flightSeconds)
            reportedStatus = nil
            reportedAtEnd = false
            navigationOverlay.show(track: rig.track, dotSpacing: rig.tuning.dotSpacing)
        } else {
            // MapKit may have slept through the walk, so it hears where it ended first.
            if let navigationCamera { mapView.setCamera(camera(for: navigationCamera), animated: false) }
            mapView.isHidden = false
            navigationCamera = nil
            rig = nil
            flight = nil
            navigationOverlay.hide()
            open(mode == .path, animated: true)
            // Back to looking at the destination from above, clear of its card.
            if let end = selectionCoordinate { glide(to: camera(showing: end, distance: Self.arrivalDistance, pitch: Self.tilt)) }
        }
        let navigating = rig != nil
        overlay.hidesDoors = navigating
        controls.isHidden = navigating
        enableMapGestures()
    }

    /// Moves the walker and the camera on by a frame.
    private func advanceNavigation(seconds: Double) {
        rig?.advance(seconds: seconds)
        guard let rig, bounds.height > 0 else { return }
        let pose = rig.pose
        var state = cameraState(
            drawing: pose.aim,
            at: SIMD2(Double(bounds.midX), Double(bounds.height) * rig.tuning.walkerHeight),
            distance: pose.cameraDistance,
            heading: pose.heading,
            pitch: rig.tuning.pitch
        )
        if flight != nil {
            flight?.advance(seconds: seconds)
            state = flight?.state(toward: state) ?? state
            if flight?.isFinished == true { flight = nil }
        }
        navigationCamera = state

        // MapKit would spend most of the frame drawing a map behind an opaque Path Map, so
        // while nobody can see it, it's hidden and not told about the camera. The
        // route says when an outdoor stretch is coming, in time to wake it first.
        let isNeeded = flight != nil || openness < 1
            || rig.track.isNearOutside(at: pose.distance, within: rig.tuning.streetMapLeadMeters)
        if mapView.isHidden == isNeeded { mapView.isHidden = !isNeeded }
        if isNeeded { mapView.setCamera(camera(for: state), animated: false) }

        open(!pose.isOutside, animated: true)
        reportNavigation(pose, isAtEnd: rig.isAtEnd)
    }

    private func camera(for state: MapCameraState) -> MKMapCamera {
        MKMapCamera(lookingAtCenter: state.center.clCoordinate, fromDistance: state.distance, pitch: state.pitch, heading: state.heading)
    }

    /// Tells the app only when what it shows would change, since a report redraws it.
    private func reportNavigation(_ pose: NavigationRig.Pose, isAtEnd: Bool) {
        let status = AppModel.NavigationStatus(
            place: pose.place,
            distanceRemaining: (pose.distanceRemaining / 10).rounded() * 10,
            // Rounded down, so it's still the same minute as in the list of routes.
            secondsRemaining: (pose.secondsRemaining / 15).rounded(.down) * 15
        )
        guard status != reportedStatus || isAtEnd != reportedAtEnd else { return }
        reportedStatus = status
        reportedAtEnd = isAtEnd
        Task { @MainActor [weak self] in self?.onNavigationStatus?(status, isAtEnd) }
    }

    /// Meters of route a point of finger movement covers: however much ground it drags
    /// past the walker, so the route tracks the finger, times the gain.
    private var scrubMetersPerPoint: Double {
        guard let rig else { return 0 }
        let screen = SIMD2(Double(bounds.midX), Double(bounds.height) * rig.tuning.walkerHeight)
        let projector = projector(for: currentCamera)
        let height = rig.pose.walker.z
        guard let here = projector.unproject(screen, height: height), let next = projector.unproject(screen + SIMD2(0, 1), height: height) else { return 0 }
        return length(SIMD2(here.x - next.x, here.y - next.y)) * rig.tuning.dragGain
    }

    /// A drag down walks forward, the way the ground would move past you, and a drag
    /// across turns the camera, with the world following the finger. The flight to the
    /// start isn't interrupted: the camera is about to land.
    @objc private func handleScrub(_ recognizer: UIPanGestureRecognizer) {
        guard flight == nil, let rig else { return recognizer.setTranslation(.zero, in: self) }
        let moved = recognizer.translation(in: self)
        let scale = scrubMetersPerPoint
        switch recognizer.state {
        case .changed:
            guard moved != .zero, !touchIsPinch else { return recognizer.setTranslation(.zero, in: self) }
            lastScrubMove = CACurrentMediaTime()
            let axis = scrubAxis ?? (abs(moved.x) > abs(moved.y) ? .turn : .walk)
            scrubAxis = axis
            switch axis {
            case .walk: self.rig?.drag(by: Double(moved.y) * scale)
            case .turn: self.rig?.turn(byDegrees: -Double(moved.x / bounds.width) * rig.tuning.turnDegreesPerScreen)
            }
            recognizer.setTranslation(.zero, in: self)
        case .ended:
            // A finger that stopped before lifting isn't a flick, whatever speed it last had.
            let isMoving = CACurrentMediaTime() - lastScrubMove < Self.flickPause && !touchIsPinch
            let speed = isMoving ? recognizer.velocity(in: self) : .zero
            switch scrubAxis {
            case .walk: if isMoving { self.rig?.flick(metersPerSecond: Double(speed.y) * scale) }
            case .turn: self.rig?.releaseTurn(degreesPerSecond: -Double(speed.x / bounds.width) * rig.tuning.turnDegreesPerScreen)
            case nil: break
            }
            scrubAxis = nil
        case .cancelled, .failed:
            if scrubAxis == .turn { self.rig?.releaseTurn(degreesPerSecond: 0) }
            scrubAxis = nil
        default:
            break
        }
    }

    /// Zooms around the walker, who stays where they are on screen.
    @objc private func handleScrubPinch(_ recognizer: UIPinchGestureRecognizer) {
        touchIsPinch = true
        guard flight == nil, recognizer.state == .changed else { return }
        rig?.zoom(by: Double(recognizer.scale))
        recognizer.scale = 1
    }

    /// Wherever the map was going by itself, a finger on it has it now.
    @objc private func handleTouchDown(_ recognizer: TouchDownRecognizer) {
        switch recognizer.state {
        case .began:
            rig?.hold()
            touchIsPinch = false
            touchStoppedGlide = glide != nil
            glide = nil
        case .ended, .cancelled:
            // It may have been bringing the pin in from the black.
            if touchStoppedGlide { snapPickerIntoPathIfNeeded() }
            touchStoppedGlide = false
        default:
            break
        }
    }

    // MARK: Framing

    /// Moves the map to something picked. MapKit's own animation takes its time, and a finger can't stop it.
    private func glide(to target: MapCameraState) {
        let start = MapCameraState(mapView.camera)
        let seconds = Self.glideSeconds + Self.glideSecondsPerDoubling * abs(log2(target.distance / start.distance))
        glide = (CameraFlight(from: start, seconds: UIAccessibility.isReduceMotionEnabled ? 0 : seconds, curve: .easeOut), target)
    }

    private func advanceGlide(seconds: Double) {
        guard case (var flight, let target)? = glide else { return }
        flight.advance(seconds: min(seconds, Self.glideStep))
        glide = flight.isFinished ? nil : (flight, target)
        mapView.setCamera(camera(for: flight.state(toward: target)), animated: false)
    }

    /// The camera, or where it's about to be.
    private var settledCamera: MapCameraState {
        glide?.target ?? MapCameraState(mapView.camera)
    }

    /// Pans (keeping zoom) if `coordinate` is off screen or under the search field or card.
    private func keepVisible(_ coordinate: GeoCoordinate) {
        let point = mapView.convert(coordinate.clCoordinate, toPointTo: self)
        let band = visibleBand.insetBy(dx: 20, dy: 40)
        // A finger that's already back on the map is taking it somewhere else.
        guard !band.contains(point), !touchDown.isTouched else { return }
        glide(to: camera(showing: coordinate, distance: settledCamera.distance))
    }

    /// The part of the screen not covered by the bar at the top or the card.
    private var visibleBand: CGRect {
        let top = safeAreaInsets.top + topClearance
        let bottom = max(bounds.height - cardHeight, top + 1)
        return CGRect(x: 0, y: top, width: bounds.width, height: bottom - top)
    }

    /// A camera (current pitch and heading) that draws `coordinate` in the middle of
    /// `visibleBand` rather than at MapKit's center. With the camera centered on the
    /// target, find the ground point drawn where we want the target; shifting the
    /// camera by the difference moves the target there, since moving the camera
    /// across a flat map moves everything on screen equally.
    private func camera(showing coordinate: GeoCoordinate, distance: Double, pitch: Double? = nil) -> MapCameraState {
        let band = visibleBand, now = settledCamera
        return cameraState(
            drawing: SIMD3(plane.planar(coordinate), 0),
            at: SIMD2(Double(band.midX), Double(band.midY)),
            distance: distance,
            heading: now.heading,
            pitch: pitch ?? now.pitch
        )
    }

    /// The camera that draws `target` at the screen point `screen`.
    private func cameraState(drawing target: SIMD3<Double>, at screen: SIMD2<Double>, distance: Double, heading: Double, pitch: Double) -> MapCameraState {
        MapCameraState(
            drawing: target, at: screen, distance: distance, heading: heading, pitch: pitch,
            plane: plane, model: .measured, viewportSize: viewportSize, anchor: cameraAnchor
        )
    }

    /// Camera distance that fits the building across a portrait screen. MapKit's
    /// 30° vertical FOV is only ~14° wide on a phone, hence the large factor.
    private func framingDistance(for building: Building) -> Double {
        let points = building.parts.flatMap { $0.outline.map(plane.planar) }
        let minimum = points.reduce(SIMD2(Double.infinity, .infinity)) { pointwiseMin($0, $1) }
        let maximum = points.reduce(SIMD2(-Double.infinity, -.infinity)) { pointwiseMax($0, $1) }
        let size = maximum - minimum
        return min(max(5 * max(size.x, size.y / 2), 250), 1_500)
    }

    /// Where MapKit keeps its center: the middle of the safe area, as an offset from
    /// the view's middle (ADR-001).
    private var cameraAnchor: SIMD2<Double> {
        let insets = mapView.safeAreaInsets
        return SIMD2(Double(insets.left - insets.right) / 2, Double(insets.top - insets.bottom) / 2)
    }

    private var viewportSize: SIMD2<Double> {
        SIMD2(Double(bounds.width), Double(bounds.height))
    }

    // MARK: MKMapViewDelegate

    func mapViewDidChangeVisibleRegion(_ mapView: MKMapView) {
        syncOverlays()  // in the Path Map, as soon as the camera moves, for the least lag behind the finger
        controls.updatePitchButton()
        if isPicking {
            onPickerCoordinateChange?(GeoCoordinate(mapView.centerCoordinate))
        }
    }

    func mapView(_ mapView: MKMapView, regionDidChangeAnimated animated: Bool) {
        // Path panning moves the camera every frame; it snaps once the finger lifts. A glide does
        // too, and is already on its way to somewhere it can stay.
        guard pathPanAnchor == nil, glide == nil else { return }
        snapPickerIntoPathIfNeeded()
    }

    /// The overlay draws the blue dot, over the campus that would otherwise cover it.
    func mapView(_ mapView: MKMapView, viewFor annotation: any MKAnnotation) -> MKAnnotationView? {
        guard annotation is MKUserLocation else { return nil }
        let view = MKAnnotationView(annotation: annotation, reuseIdentifier: nil)
        view.isEnabled = false
        return view
    }

    // MARK: Gestures

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        true
    }

    /// Path mode pans with this instead of MapKit: the ground point under the finger
    /// stays under it, and the map stops dead when the finger lifts. MapKit's own pan
    /// glides on after a fling (with no public switch to stop it). Two fingers pause
    /// it, leaving pinch, rotate and tilt to MapKit.
    @objc private func handlePathPan(_ recognizer: UIPanGestureRecognizer) {
        let point = recognizer.location(in: self)
        switch recognizer.state {
        case .began, .changed:
            guard recognizer.numberOfTouches == 1 else {
                pathPanAnchor = nil
                return
            }
            let projector = projector(for: MapCameraState(mapView.camera))
            let finger = SIMD2(Double(point.x), Double(point.y))
            guard let anchor = pathPanAnchor else {
                // Whatever floor it landed on is what it holds.
                let floor = picker.building(at: finger, projector: projector, height: height(of:)).flatMap { cutaway?.index(of: $0.code) }
                pathPanAnchor = projector.unproject(finger, height: floor.flatMap { cutaway?.ground($0) } ?? 0)
                return
            }
            // Moving the camera across the map moves everything at one height equally.
            guard let under = projector.unproject(finger, height: anchor.z), let camera = mapView.camera.copy() as? MKMapCamera else { return }
            let center = plane.planar(GeoCoordinate(camera.centerCoordinate)) + SIMD2(anchor.x - under.x, anchor.y - under.y)
            camera.centerCoordinate = plane.coordinate(fromPlanar: center).clCoordinate
            mapView.setCamera(camera, animated: false)
        default:
            pathPanAnchor = nil
            snapPickerIntoPathIfNeeded()
        }
    }

    @objc private func handleTap(_ recognizer: UITapGestureRecognizer) {
        guard !isPicking, !isSelectionLocked else { return }
        let point = recognizer.location(in: overlay)
        // Door markers never take touches, so drags that start on one still move the map.
        if let id = overlay.door(at: point), let door = campus.door(id: id) {
            onSelect?(.campus(.door(id: id)))
            keepVisible(door.coordinate)
            return
        }
        let tapped = picker.building(at: SIMD2(Double(point.x), Double(point.y)), projector: projector(for: currentCamera), height: height(of:))
        let selection = tapped.map { Place.campus(.building(code: $0.code)) }
        guard selection != appliedSelection else { return }
        onSelect?(selection)
        // A place may be spread out, so it's the hall they tapped that stays in view.
        if let tapped { keepVisible(plane.coordinate(fromPlanar: PolygonGeometry.labelPoint(tapped.rings))) }
    }

    // MARK: Helpers

    /// Where the selected place is.
    private var selectionCoordinate: GeoCoordinate? {
        appliedSelection?.summary(in: campus)?.coordinate
    }

    private func reportAnchor() {
        let anchor = CGPoint(x: bounds.midX + cameraAnchor.x, y: bounds.midY + cameraAnchor.y)
        Task { @MainActor [weak self] in self?.onAnchorChange?(anchor) }
    }

    private static func campusCenter(_ campus: CampusBundle) -> GeoCoordinate {
        let centers = campus.buildings.filter { $0.group == .core }.map(\.center)
        let latitudes = centers.map(\.latitude), longitudes = centers.map(\.longitude)
        return GeoCoordinate(
            latitude: ((latitudes.min() ?? 0) + (latitudes.max() ?? 0)) / 2,
            longitude: ((longitudes.min() ?? 0) + (longitudes.max() ?? 0)) / 2
        )
    }
}

private func length(_ v: SIMD2<Double>) -> Double {
    (v * v).sum().squareRoot()
}
