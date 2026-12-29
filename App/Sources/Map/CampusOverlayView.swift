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
    /// Doors appear below this camera distance; above it they'd clutter the map.
    private static let doorsVisibleBelowDistance = 900.0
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
    private static let doorMarkerRadius = 13.0
    /// Taps this close to a door marker's center (in points) select the door.
    private static let doorTapRadius = 22.0

    /// What the map looks like now.
    struct Frame {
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

    private var labels: [BuildingLabel] = []
    /// The text each label shows now, so it's only reset when it changes.
    private var shownLabelTexts: [String: NSAttributedString] = [:]
    private var badges: [FloorBadge] = []
    private var doorMarkers: [(door: Door, point: SIMD3<Double>, view: DoorMarkerDot)] = []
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

    init(campus: CampusBundle, plane: MapPlane) {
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
        for door in campus.doors {
            let marker = DoorMarkerDot(door: door)
            marker.isHidden = true
            addSubview(marker)
            // Whatever floor it opens onto, a way in is reached from the ground.
            doorMarkers.append((door, SIMD3(plane.planar(door.coordinate), 0), marker))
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
            .filter { !$0.view.isHidden }
            .map { ($0.door.id, hypot($0.view.center.x - point.x, $0.view.center.y - point.y)) }
            .filter { $0.1 <= Self.doorTapRadius }
            .min { $0.1 < $1.1 }?.0
    }

    /// Door markers step aside while navigating, as they do for a route preview.
    var hidesDoors = false

    /// The routes to draw: the picked one over the others.
    func show(route: Route?, alternatives: [Route], plane: MapPlane) {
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

    /// Repositions everything for the current camera. `height` gives how high part of a
    /// building stands now, and `standing` how high the floor showing at a spot on the map is.
    func update(
        _ frame: Frame, plane: MapPlane, selection: Place?, userLocation: CLLocation?,
        height: (String, Int) -> Double, standing: (SIMD2<Double>) -> Double
    ) {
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
        if let selected = doorMarkers.first(where: { $0.door.id == selectedDoor }) {
            let screen = projector.project(selected.point)
            selected.view.isHidden = screen == nil
            selected.view.isSelectedMarker = true
            if let screen {
                selected.view.center = CGPoint(x: screen.x, y: screen.y)
                placed.append(selected.view.frame)
            }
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

        // Doors last: like Apple Maps' markers, they give way to labels and to each other.
        let showDoors = distance < Self.doorsVisibleBelowDistance && selectedLines.isEmpty && !hidesDoors
        for (door, point, marker) in doorMarkers where door.id != selectedDoor {
            marker.isSelectedMarker = false
            guard showDoors, let screen = projector.project(point) else {
                marker.isHidden = true
                continue
            }
            let frame = CGRect(x: screen.x - Self.doorMarkerRadius, y: screen.y - Self.doorMarkerRadius, width: 2 * Self.doorMarkerRadius, height: 2 * Self.doorMarkerRadius)
            let fits = bounds.intersects(frame) && !placed.contains { $0.intersects(frame) }
            marker.isHidden = !fits
            guard fits else { continue }
            placed.append(frame)
            marker.center = CGPoint(x: screen.x, y: screen.y)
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

/// A round door marker, styled like an Apple Maps point of interest: black and gold for a way
/// in, and gray where you can only leave.
private final class DoorMarkerDot: UIView {
    var isSelectedMarker = false {
        didSet {
            guard isSelectedMarker != oldValue else { return }
            transform = isSelectedMarker ? CGAffineTransform(scaleX: 1.4, y: 1.4) : .identity
            layer.borderWidth = isSelectedMarker ? 2.5 : 1.5
        }
    }

    init(door: Door) {
        super.init(frame: CGRect(x: 0, y: 0, width: 26, height: 26))
        backgroundColor = door.kind.isWayOut ? Palette.gray : .black
        let icon = UIImageView(image: UIImage(systemName: "door.left.hand.open", withConfiguration: UIImage.SymbolConfiguration(pointSize: 12, weight: .bold)))
        icon.tintColor = door.kind.isWayOut ? .white : Palette.gold
        icon.center = CGPoint(x: 13, y: 13)
        addSubview(icon)
        layer.cornerRadius = 13
        layer.borderColor = UIColor.white.cgColor
        layer.borderWidth = 1.5
        isAccessibilityElement = true
        accessibilityLabel = door.name
        accessibilityIdentifier = "door-\(door.id)"
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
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
