import CampusGeo
import CampusModel
import CampusScene
import CoreLocation
import Routing
import UIKit

/// Everything placed over the 3D campus, in both modes: building labels, the floor numbers
/// at each end of a bridge or tunnel, door markers, routes, the pin and the user's location.
/// It's all positioned from MapKit's camera every frame, in one Core Animation transaction
/// with the campus below it (ADR-005).
///
/// It never takes touches, so every gesture reaches the map underneath, even one that
/// starts on a door marker; the map controller asks `door(at:)` when it sees a tap.
final class CampusOverlayView: UIView {
    /// Doors fade in over these distances from the camera, in meters, the nearest first. A building
    /// that's picked is seen whole, from further off, and its doors show from there.
    private static let doorsFade = 300.0...400.0, pickedDoorsFade = 1_000.0...1_200.0
    /// How long a door takes to appear, or to go when something gets in front of it.
    private static let doorSeconds = 0.18
    /// Gold edged in black, which shows on the floors of every faculty, and on grass.
    static let routeColor = Palette.gold, routeEdgeColor = UIColor.black
    /// Routes not picked.
    private static let alternativeRouteColor = Palette.paleGold, alternativeRouteEdgeColor = Palette.gray
    /// Routes are the widest thing on either map, in points.
    private static let routeWidth = 5.0, routeEdgeWidth = 8.5
    /// Building names join the codes below this camera distance.
    private static let namesVisibleBelowDistance = 450.0
    /// Floor numbers at bridge and tunnel ends appear below this camera distance.
    private static let floorBadgesVisibleBelowDistance = 900.0
    /// Gap between a floor badge and its line, in points.
    private static let lineClearance = 5.0
    private static let doorMarkerRadius = 12.0
    /// Markers keep this far apart, in points, so they never look like a row of buttons.
    private static let doorGap = 10.0
    /// Taps this close to a door marker's center (in points) select the door.
    private static let doorTapRadius = 22.0

    /// What the map looks like now.
    struct Frame: Equatable {
        var projector: PinholeProjector
        /// The camera's, in meters.
        var distance: Double
        /// How far the buildings are cut open, from 0 to 1, and at which floors.
        var reveal: Double
        var cutaway: Cutaway?
    }

    /// Part of a route: all on one floor, up one stair, or from one building to the next.
    private struct RouteLine {
        var points: [SIMD3<Double>]
        /// The floors it runs between, and nil outdoors.
        var from: WalkGraph.Level?
        var to: WalkGraph.Level?
    }

    /// Everything that decides where things go on screen, for telling when nothing has to move.
    private struct Layout: Equatable {
        var frame: Frame
        var bounds: CGRect
        var selection: Place?
        var userLocation: GeoCoordinate?
        var accuracy: Double?
        var hidesDoors: Bool
        /// Counts the changes to the routes and the badges.
        var contents: Int
    }

    private struct BuildingLabel {
        let code: String
        let priority: Int
        let anchor: SIMD2<Double>
        /// Which of the building's parts it's over.
        let part: Int
        let view: UILabel
        let shortText: Text
        /// Code and name.
        let longText: Text
    }

    private struct Text {
        let string: NSAttributedString
        let size: CGSize

        init(_ string: NSAttributedString) {
            self.string = string
            let bounds = string.boundingRect(with: CGSize(width: 170, height: 100), options: [.usesLineFragmentOrigin], context: nil)
            // Room around the text for its shadow.
            size = CGSize(width: ceil(bounds.width) + 8, height: ceil(bounds.height) + 6)
        }
    }

    /// The floor(s) a bridge or tunnel meets one building at, like "2,3".
    private struct FloorBadge {
        let connection: String
        let point: SIMD3<Double>
        /// A point a little way along the line, which says which way it runs on screen.
        let inward: SIMD3<Double>
        /// The floors it joins, once for each one it crosses on.
        let crossings: [[(building: String, floor: String)]]
        let view: UILabel
    }

    private struct DoorMarker {
        let door: Door
        /// Where it is, on the ground: whatever floor it opens onto, that's where it's reached from.
        let point: SIMD3<Double>
        /// Just outside, where a wall it's set into doesn't hide it.
        let outside: SIMD2<Double>
        let view: DoorMarkerDot
        /// How much of it shows, from 0 to 1.
        var presence = 0.0
    }

    private var labels: [BuildingLabel] = []
    /// The text each label shows now, so it's only reset when it changes.
    private var shownLabelTexts: [String: NSAttributedString] = [:]
    private var badges: [FloorBadge] = []
    private var doorMarkers: [DoorMarker] = []
    private var lastUpdate: CFTimeInterval?
    private var shownLayout: Layout?
    private var contents = 0
    /// Whether any door is partway through appearing or going.
    private var doorsAreFading = false
    private let alternativeRoutesEdge = CAShapeLayer()
    private let alternativeRoutes = CAShapeLayer()
    private let selectedRouteEdge = CAShapeLayer()
    private let selectedRoute = CAShapeLayer()
    /// The picked route where it's on floors that aren't showing.
    private let hiddenRoute = CAShapeLayer()
    private var alternativeLines: [[SIMD3<Double>]] = []
    private var selectedLines: [RouteLine] = []
    private let routeStartDot = UIImageView(image: UIGraphicsImageRenderer(size: CGSize(width: 18, height: 18)).image { context in
        let box = CGRect(x: 1.5, y: 1.5, width: 15, height: 15)
        UIColor.white.setFill()
        context.cgContext.fillEllipse(in: box)
        CampusOverlayView.routeEdgeColor.setStroke()
        context.cgContext.setLineWidth(3)
        context.cgContext.strokeEllipse(in: box)
    })
    private let userDot = UserLocationDot()
    private let pin = UIImageView(image: UIImage(systemName: "mappin", withConfiguration: UIImage.SymbolConfiguration(pointSize: 34, weight: .semibold)))

    init(campus: CampusBundle, plane: MapPlane, picker: BuildingPicker) {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        for (route, color, width) in [
            (alternativeRoutesEdge, Self.alternativeRouteEdgeColor, Self.routeEdgeWidth),
            (alternativeRoutes, Self.alternativeRouteColor, Self.routeWidth),
            (hiddenRoute, Self.routeColor.withAlphaComponent(0.5), Self.routeWidth),
            (selectedRouteEdge, Self.routeEdgeColor, Self.routeEdgeWidth),
            (selectedRoute, Self.routeColor, Self.routeWidth),
        ] {
            style(route, color: color, width: width)
            layer.addSublayer(route)
        }
        for connection in campus.connections {
            addBadges(for: connection, in: campus, plane: plane)
        }
        for building in campus.buildings {
            addLabel(for: building, plane: plane)
        }
        // A main entrance goes ahead of the others where there isn't room for all.
        for door in campus.doors.filter({ $0.kind == .main }) + campus.doors.filter({ $0.kind != .main }) {
            let marker = DoorMarkerDot(door: door), point = plane.planar(door.coordinate)
            marker.isHidden = true
            addSubview(marker)
            doorMarkers.append(DoorMarker(door: door, point: SIMD3(point, 0), outside: picker.openGround(by: point) ?? point, view: marker))
        }
        pin.tintColor = .systemRed
        pin.isHidden = true
        routeStartDot.isHidden = true
        addSubview(userDot)
        addSubview(routeStartDot)
        addSubview(pin)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    /// The door whose marker is under `point` (in this view), if any.
    func door(at point: CGPoint) -> String? {
        doorMarkers
            .filter { !$0.view.isHidden && $0.presence > 0.5 }
            .map { ($0.door.id, hypot($0.view.center.x - point.x, $0.view.center.y - point.y)) }
            .filter { $0.1 <= Self.doorTapRadius }
            .min { $0.1 < $1.1 }?.0
    }

    /// Door markers step aside while navigating, as they do for a route preview.
    var hidesDoors = false

    /// The routes to draw: the picked one over the others.
    func show(route: Route?, alternatives: [Route], plane: MapPlane) {
        contents += 1
        func place(_ point: RoutePoint) -> SIMD3<Double> { SIMD3(plane.planar(point.coordinate), point.height) }
        selectedLines = route?.spans.filter { $0.points.count > 1 }.map { span in
            RouteLine(points: span.points.map(place), from: span.from, to: span.to)
        } ?? []
        alternativeLines = alternatives.map { $0.points.map(place) }
        routeStartDot.isHidden = selectedLines.isEmpty
        if selectedLines.isEmpty {
            for shape in [alternativeRoutesEdge, alternativeRoutes, hiddenRoute, selectedRouteEdge, selectedRoute] { shape.path = nil }
        }
    }

    /// Repositions everything for the current camera, if anything has changed. `height` gives how high part of a
    /// building stands now, `standing` how high the floor showing at a spot on the map is, and
    /// `isHidden` whether a building is in front of a spot on the ground.
    func update(
        _ frame: Frame, plane: MapPlane, selection: Place?, userLocation: CLLocation?,
        height: (String, Int) -> Double, standing: (SIMD2<Double>) -> Double, isHidden: (SIMD2<Double>) -> Bool
    ) {
        let now = CACurrentMediaTime(), step = min(now - (lastUpdate ?? 0), 0.1) / Self.doorSeconds
        lastUpdate = now
        let layout = Layout(
            frame: frame, bounds: bounds, selection: selection,
            userLocation: userLocation.map { GeoCoordinate($0.coordinate) }, accuracy: userLocation?.horizontalAccuracy,
            hidesDoors: hidesDoors, contents: contents
        )
        guard layout != shownLayout || doorsAreFading else { return }
        shownLayout = layout

        let projector = frame.projector, distance = frame.distance, reveal = frame.reveal
        let cutaway = reveal > 0.5 ? frame.cutaway : nil
        let selectedBuilding: String? = if case .campus(.building(let code)) = selection { code } else { nil }
        let selectedDoor: String? = if case .campus(.door(let id)) = selection { id } else { nil }

        CATransaction.begin()
        CATransaction.setDisableActions(true)  // a shape layer would animate between paths
        defer { CATransaction.commit() }
        let projection = LineProjection(projector)
        if let start = selectedLines.first?.points.first {
            // Runs of what shows, so the line has no seam where one stretch meets the next.
            var shown: [[SIMD3<Double>]] = [], hidden: [[SIMD3<Double>]] = []
            var wasShown: Bool?
            for line in selectedLines {
                let isShown = if let cutaway, let from = line.from, let to = line.to {
                    cutaway.shows(from: (from.building, from.floor), to: (to.building, to.floor))
                } else {
                    true
                }
                if isShown == wasShown {
                    if isShown { shown[shown.count - 1] += line.points } else { hidden[hidden.count - 1] += line.points }
                } else if isShown {
                    shown.append(line.points)
                } else {
                    hidden.append(line.points)
                }
                wasShown = isShown
            }
            let path = Self.strokedPath(of: shown, projection)
            selectedRoute.path = path
            selectedRouteEdge.path = path
            hiddenRoute.path = Self.strokedPath(of: hidden, projection)
            let others = Self.strokedPath(of: alternativeLines, projection)
            alternativeRoutesEdge.path = others
            alternativeRoutes.path = others
            if let screen = projector.project(start) {
                routeStartDot.isHidden = false
                routeStartDot.center = CGPoint(x: screen.x, y: screen.y)
            } else {
                routeStartDot.isHidden = true
            }
        }

        // Labels: selected building first, then by importance; drop any that would overlap.
        let showNames = distance < Self.namesVisibleBelowDistance
        var placed: [CGRect] = []
        let ordered = labels.sorted { a, b in
            if (a.code == selectedBuilding) != (b.code == selectedBuilding) { return a.code == selectedBuilding }
            return a.priority < b.priority
        }
        for label in ordered {
            guard let screen = projector.project(SIMD3(label.anchor, height(label.code, label.part))) else {
                label.view.isHidden = true
                continue
            }
            let text = showNames ? label.longText : label.shortText
            let frame = CGRect(x: screen.x - text.size.width / 2, y: screen.y - text.size.height / 2, width: text.size.width, height: text.size.height)
            let fits = bounds.intersects(frame) && !placed.contains { $0.insetBy(dx: -4, dy: -2).intersects(frame) }
            label.view.isHidden = !fits
            guard fits else { continue }
            placed.append(frame)
            if shownLabelTexts[label.code] !== text.string {
                label.view.attributedText = text.string
                shownLabelTexts[label.code] = text.string
            }
            label.view.frame = frame
            label.view.alpha = label.code == selectedBuilding || selectedBuilding == nil ? 1 : 0.75
        }

        // The selected door always shows, ahead of everything else.
        if let index = doorMarkers.firstIndex(where: { $0.door.id == selectedDoor }) {
            let screen = projector.project(doorMarkers[index].point)
            doorMarkers[index].presence = screen == nil ? 0 : 1
            doorMarkers[index].view.show(at: screen, presence: 1, size: 1, isSelected: true)
            if let screen { placed.append(Self.square(around: screen, radius: Self.doorMarkerRadius * 1.4)) }
        }

        // Floor badges beside each end of a line,
        // kept clear of labels and each other.
        let showBadges = distance < Self.floorBadgesVisibleBelowDistance && reveal > 0.5
        for badge in badges {
            guard showBadges, cutaway.map({ cut in badge.crossings.contains { cut.shows(from: $0[0], to: $0[$0.count - 1]) } }) ?? true,
                  let end = projector.project(badge.point),
                  let inward = projector.project(badge.inward)
            else {
                badge.view.isHidden = true
                continue
            }
            var along = inward - end
            let length = (along * along).sum().squareRoot()
            along = length > 0.01 ? along / length : SIMD2(1, 0)
            // Beside the line, on its upper side (its right side if it runs straight up and down).
            var beside = SIMD2(along.y, -along.x)
            if beside.y > 0.05 || (abs(beside.y) <= 0.05 && beside.x < 0) { beside = -beside }
            let size = badge.view.bounds.size
            let center = end + along * Double(size.width / 2) + beside * Double(size.height / 2 + Self.lineClearance)
            let frame = CGRect(x: center.x - size.width / 2, y: center.y - size.height / 2, width: size.width, height: size.height)
            let fits = bounds.intersects(frame) && !placed.contains { $0.intersects(frame) }
            badge.view.isHidden = !fits
            guard fits else { continue }
            placed.append(frame)
            badge.view.center = CGPoint(x: center.x, y: center.y)
        }

        // Doors last: like Apple Maps' markers, they give way to labels and to each other. Only ways in
        // show, since those are what anyone looks for, and each is a way out as well.
        let showDoors = selectedLines.isEmpty && !hidesDoors
        doorsAreFading = false
        for index in doorMarkers.indices where doorMarkers[index].door.id != selectedDoor {
            let marker = doorMarkers[index]
            let isPicked = marker.door.building == selectedBuilding
            let fade = isPicked ? Self.pickedDoorsFade : Self.doorsFade
            let toEye = marker.point - projector.pose.eye
            let nearness = (fade.upperBound - (toEye * toEye).sum().squareRoot()) / (fade.upperBound - fade.lowerBound)
            let screen = nearness > 0 && !marker.door.kind.isWayOut ? projector.project(marker.point) : nil
            var shows = false
            if showDoors, let screen {
                let frame = Self.square(around: screen, radius: Self.doorMarkerRadius)
                let room = frame.insetBy(dx: -Self.doorGap, dy: -Self.doorGap)
                shows = bounds.intersects(frame) && !placed.contains { $0.intersects(room) } && !isHidden(marker.outside)
                if shows { placed.append(frame) }
            }
            let presence = shows ? min(marker.presence + step, 1) : max(marker.presence - step, 0)
            doorMarkers[index].presence = presence
            if presence != (shows ? 1 : 0) { doorsAreFading = true }
            marker.view.show(at: screen, presence: presence, size: min(max(nearness, 0), 1), isSelected: false)
        }

        func stand(_ coordinate: GeoCoordinate) -> SIMD3<Double> {
            let point = plane.planar(coordinate)
            return SIMD3(point, standing(point))
        }
        if let userLocation, case let here = stand(GeoCoordinate(userLocation.coordinate)), let screen = projector.project(here) {
            // Accuracy halo: project a point `accuracy` meters east to get its radius on screen.
            let east = here + SIMD3(max(userLocation.horizontalAccuracy, 0), 0, 0)
            let edge = projector.project(east) ?? screen
            userDot.isHidden = false
            userDot.update(center: CGPoint(x: screen.x, y: screen.y), haloRadius: hypot(edge.x - screen.x, edge.y - screen.y))
        } else {
            userDot.isHidden = true
        }

        switch selection {
        case .mapItem(let item):
            placePin(at: projector.project(stand(item.coordinate)))
        case .droppedPin(let pin):
            placePin(at: projector.project(stand(pin.coordinate)))
        case .currentLocation(let coordinate):
            placePin(at: projector.project(stand(coordinate)))
        default:
            pin.isHidden = true
        }
    }

    private static func square(around center: SIMD2<Double>, radius: Double) -> CGRect {
        CGRect(x: center.x - radius, y: center.y - radius, width: 2 * radius, height: 2 * radius)
    }

    private func placePin(at screen: SIMD2<Double>?) {
        guard let screen else {
            pin.isHidden = true
            return
        }
        pin.isHidden = false
        pin.sizeToFit()
        // The symbol's tip, not its middle, marks the spot.
        pin.center = CGPoint(x: screen.x, y: screen.y - pin.bounds.height / 2)
    }

    private static func strokedPath(of lines: [[SIMD3<Double>]], _ projection: LineProjection) -> CGPath {
        let path = CGMutablePath()
        for line in lines {
            for piece in projection.project(line: line) {
                path.addLines(between: piece.map { CGPoint(x: $0.x, y: $0.y) })
            }
        }
        return path
    }

    // MARK: Building

    private func style(_ shape: CAShapeLayer, color: UIColor, width: CGFloat) {
        shape.strokeColor = color.cgColor
        shape.fillColor = nil
        shape.lineWidth = width
        shape.lineCap = .round
        shape.lineJoin = .round
    }

    private func addLabel(for building: Building, plane: MapPlane) {
        let parts = building.parts.map { part in ([part.outline] + part.holes).map { $0.map(plane.planar) } }
        let placed = building.label.map(plane.planar)
        let part = placed.flatMap { spot in parts.firstIndex { PolygonGeometry.contains($0, spot) } }
            ?? parts.indices.max { parts[$0][0].count < parts[$1][0].count } ?? 0
        // The widest point inside sits in a thick wing of T- and cross-shaped
        // buildings, so the data can place the label by hand instead.
        let anchor = placed ?? PolygonGeometry.labelPoint(parts[part])
        let view = UILabel()
        view.numberOfLines = 0
        view.textAlignment = .center
        view.isHidden = true
        view.accessibilityIdentifier = "pathLabel-\(building.code)"
        addSubview(view)
        labels.append(BuildingLabel(
            code: building.code,
            priority: building.priority,
            anchor: anchor,
            part: part,
            view: view,
            shortText: Text(Self.labelText(code: building.code, details: nil)),
            longText: Text(Self.labelText(code: building.code, details: building.name))
        ))
    }

    private static func labelText(code: String, details: String?) -> NSAttributedString {
        // The shadow is part of the text, not the layer: a layer shadow on every label
        // is an offscreen render pass each, every frame the map moves.
        let shadow = NSShadow()
        shadow.shadowColor = UIColor.black.withAlphaComponent(0.9)
        shadow.shadowBlurRadius = 3
        shadow.shadowOffset = .zero
        let text = NSMutableAttributedString(string: code, attributes: [
            .font: UIFont.systemFont(ofSize: 15, weight: .heavy),
            .foregroundColor: UIColor.white,
            .shadow: shadow,
        ])
        if let details {
            text.append(NSAttributedString(string: "\n\(details)", attributes: [
                .font: UIFont.systemFont(ofSize: 11, weight: .semibold),
                .foregroundColor: UIColor(white: 0.85, alpha: 1),
                .shadow: shadow,
            ]))
        }
        return text
    }

    // MARK: Connections

    private func addBadges(for connection: Connection, in campus: CampusBundle, plane: MapPlane) {
        for path in connection.paths {
            // Floors a connection joins are level with each other, so either end says how high it is.
            let height = connection.ends.lazy.compactMap { end in
                end.floors.first.flatMap { campus.building(code: end.building)?.floor(named: $0)?.height }
            }.first ?? 0
            let points = path.points.map { SIMD3(plane.planar($0), height) }
            if let end = path.from { addBadge(for: connection, end: end, at: points[0], toward: points[1]) }
            if let end = path.to { addBadge(for: connection, end: end, at: points[points.count - 1], toward: points[points.count - 2]) }
        }
    }

    /// Keeps only the badges of connections there's something to see of. Where two buildings touch,
    /// their halls run straight on into each other, and a badge would sit on nothing.
    func keepBadges(of drawn: Set<String>) {
        contents += 1
        for badge in badges where !drawn.contains(badge.connection) { badge.view.removeFromSuperview() }
        badges.removeAll { !drawn.contains($0.connection) }
    }

    private func addBadge(for connection: Connection, end index: Int, at point: SIMD3<Double>, toward next: SIMD3<Double>) {
        let end = connection.ends[index]
        guard !end.floors.isEmpty else { return }
        let step = next - point
        let view = UILabel()
        view.text = end.floors.joined(separator: ",")
        view.font = .systemFont(ofSize: 11, weight: .bold)
        view.textColor = .black
        view.textAlignment = .center
        // On the layer with no clipping, which would be an offscreen render pass per badge.
        view.layer.backgroundColor = connection.kind.color.cgColor
        view.layer.cornerRadius = 8
        view.layer.borderColor = UIColor.black.cgColor
        view.layer.borderWidth = 1
        view.sizeToFit()
        view.bounds.size = CGSize(width: max(16, view.bounds.width + 8), height: 16)
        view.isHidden = true
        view.accessibilityLabel = "\(end.building) floor \(view.text ?? "")"
        view.accessibilityIdentifier = "floorBadge-\(connection.id)-\(index)"
        addSubview(view)
        let crossings = end.floors.indices.map { crossing in
            connection.ends.filter { !$0.floors.isEmpty }.map { ($0.building, $0.floors[min(crossing, $0.floors.count - 1)]) }
        }
        badges.append(FloorBadge(connection: connection.id, point: point, inward: point + step / max((step * step).sum().squareRoot(), 0.01), crossings: crossings, view: view))
    }
}

/// A round door marker, styled like an Apple Maps point of interest: white on black, and black on
/// gold once it's picked. Its card says in words what kind of door it is.
private final class DoorMarkerDot: UIView {
    private let icon = UIImageView(image: UIImage(systemName: "door.left.hand.open", withConfiguration: UIImage.SymbolConfiguration(pointSize: 11, weight: .bold)))
    private var isSelected = false {
        didSet {
            guard isSelected != oldValue else { return }
            color()
        }
    }

    init(door: Door) {
        super.init(frame: CGRect(x: 0, y: 0, width: 24, height: 24))
        icon.center = CGPoint(x: 12, y: 12)
        addSubview(icon)
        layer.cornerRadius = 12
        layer.borderWidth = 1.5
        color()
        isAccessibilityElement = true
        accessibilityLabel = door.name
        accessibilityIdentifier = "door-\(door.id)"
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    private func color() {
        backgroundColor = isSelected ? Palette.gold : .black
        icon.tintColor = isSelected ? .black : .white
        layer.borderColor = (isSelected ? UIColor.black : .white).cgColor
    }

    /// `presence` is how far it has faded in, and `size` is smaller for a door further away.
    func show(at screen: SIMD2<Double>?, presence: Double, size: Double, isSelected: Bool) {
        isHidden = screen == nil || presence == 0
        guard let screen, presence > 0 else { return }
        self.isSelected = isSelected
        alpha = presence
        let scale = (isSelected ? 1.4 : 0.75 + 0.25 * size) * (0.6 + 0.4 * presence)
        transform = CGAffineTransform(scaleX: scale, y: scale)
        center = CGPoint(x: screen.x, y: screen.y)
    }
}

/// Apple Maps' blue dot, with a translucent halo for horizontal accuracy.
private final class UserLocationDot: UIView {
    private let halo = UIView()
    private let dot = UIView(frame: CGRect(x: 0, y: 0, width: 18, height: 18))

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        isHidden = true
        halo.backgroundColor = UIColor.systemBlue.withAlphaComponent(0.15)
        dot.backgroundColor = .systemBlue
        dot.layer.cornerRadius = 9
        dot.layer.borderColor = UIColor.white.cgColor
        dot.layer.borderWidth = 3
        addSubview(halo)
        addSubview(dot)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    func update(center: CGPoint, haloRadius: CGFloat) {
        let radius = max(haloRadius, 12)
        frame = CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)
        halo.frame = bounds
        halo.layer.cornerRadius = radius
        dot.center = CGPoint(x: radius, y: radius)
    }
}

extension Connection.Kind {
    /// The color of its floor on the Path Map.
    fileprivate var color: UIColor {
        switch self {
        case .bridge: Palette.gold
        case .tunnel: Palette.paleGray
        case .link: .white
        }
    }
}
