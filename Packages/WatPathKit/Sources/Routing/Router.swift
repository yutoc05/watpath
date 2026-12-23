import CampusGeo
import CampusModel

/// Finds routes around campus. It never changes the graph, so one router can serve
/// any number of searches at once.
public struct Router: Sendable {
    /// Which side of the walls to look on for a point that isn't in a building.
    public enum Surface: Sendable {
        case indoors, outdoors
    }

    public let graph: WalkGraph
    public let model: TimeModel
    private let plane: MapPlane
    private let search: PathSearch
    /// Each edge's line on the plane, with its bends.
    private let lines: [[SIMD2<Double>]]
    private let outlines: [(code: String, rings: [[SIMD2<Double>]])]
    /// The floor the map opens on in each building.
    private let shown: [String: String]

    public init(graph: WalkGraph, campus: CampusBundle, model: TimeModel = .standard) {
        let plane = MapPlane(origin: campus.origin)
        self.graph = graph
        self.model = model
        self.plane = plane
        search = PathSearch(graph: graph, model: model)
        lines = graph.edges.map { edge in graph.line(of: edge).map { plane.planar($0.coordinate) } }
        outlines = campus.buildings.map { building in
            (building.code, building.parts.flatMap { part in ([part.outline] + part.holes).map { $0.map(plane.planar) } })
        }
        shown = Dictionary(uniqueKeysWithValues: campus.buildings.map { ($0.code, $0.shown) })
    }

    // MARK: Endpoints

    /// A building: its point of arrival if it has lines, otherwise any of its doors.
    public func endpoint(building code: String) -> Endpoint? {
        guard let anchors = graph.buildings[code]?.anchors, !anchors.isEmpty else { return nil }
        return Endpoint(place: graph.nodes[anchors[0]].place, attachments: anchors.map(attachment(at:)))
    }

    public func endpoint(door id: String) -> Endpoint? {
        guard let node = graph.doors[id] else { return nil }
        return Endpoint(place: graph.nodes[node].place, attachments: [attachment(at: node)])
    }

    private func attachment(at node: Int) -> Endpoint.Attachment {
        .init(node: node, points: [graph.nodes[node].place], inside: 0, outside: 0, kind: .corridor, level: graph.nodes[node].level)
    }

    /// A point on the map. In a building it joins the nearest indoor line on the floor that
    /// `floors` gives by building code, or on the floor the map opens on, or the building's
    /// doors if it has no lines. Elsewhere, it joins the nearest line on `surface`. Nil when
    /// that's too far away.
    public func endpoint(at coordinate: GeoCoordinate, floors: [String: String] = [:], surface: Surface) -> Endpoint? {
        let point = plane.planar(coordinate)
        let building = outlines.first { PolygonGeometry.contains($0.rings, point) }?.code
        if let building, let entry = graph.buildings[building], !entry.hasLines {
            let attachments = entry.anchors.map { node in
                let target = graph.nodes[node]
                let length = Self.length(point, plane.planar(target.place.coordinate))
                return Endpoint.Attachment(node: node, points: [RoutePoint(coordinate, height: target.place.height), target.place], inside: length, outside: 0, kind: .corridor, level: target.level)
            }
            return attachments.first.map { Endpoint(place: $0.points[0], attachments: attachments) }
        }
        let indoors = building != nil || surface == .indoors
        var snap: Snap?
        if let building, let name = floors[building] ?? shown[building] {
            snap = nearest(to: point, indoors: true, on: .init(building: building, floor: name))
        }
        guard let snap = snap ?? nearest(to: point, indoors: indoors), snap.distance <= model.maximumSnapMeters else { return nil }
        return endpoint(at: coordinate, on: snap, stubIsInside: indoors)
    }

    private struct Snap {
        var edge: Int
        var fraction: Double
        var join: SIMD2<Double>
        var distance: Double
    }

    /// The nearest line indoors or outdoors, on one floor if `level` is set. Where floors
    /// are stacked with the same line on each, it's the one the map opens on.
    private func nearest(to point: SIMD2<Double>, indoors: Bool, on level: WalkGraph.Level? = nil) -> Snap? {
        var best: Snap?
        for (index, edge) in graph.edges.enumerated() where edge.kind.isInside == indoors && edge.kind != .stairs && !edge.isOneWay && edge.length > 0 {
            let own = graph.nodes[edge.a].level
            if let level, own != level || edge.kind != .corridor { continue }
            if level == nil, let own, shown[own.building] != own.floor { continue }
            let line = lines[index]
            var walked = 0.0
            let total = Self.polylineLength(line)
            for (a, b) in zip(line, line.dropFirst()) {
                let (join, along) = Self.closest(onSegment: a, b, to: point)
                let distance = Self.length(join, point)
                if distance < best?.distance ?? .infinity {
                    best = Snap(edge: index, fraction: total > 0 ? (walked + along) / total : 0, join: join, distance: distance)
                }
                walked += Self.length(a, b)
            }
        }
        return best
    }

    private func endpoint(at coordinate: GeoCoordinate, on snap: Snap, stubIsInside: Bool) -> Endpoint {
        let edge = graph.edges[snap.edge]
        let line = graph.line(of: edge)
        let bends = Self.bendsBefore(fraction: snap.fraction, line: lines[snap.edge])
        // Corridors are level, and everything else is close to it, so an even slope will do.
        let height = line[0].height + (line[line.count - 1].height - line[0].height) * snap.fraction
        let place = RoutePoint(coordinate, height: height), join = RoutePoint(plane.coordinate(fromPlanar: snap.join), height: height)
        func attachment(toward node: Int, along: [RoutePoint], fraction: Double) -> Endpoint.Attachment {
            let length = edge.length * fraction
            let points = [place, join] + along
            return Endpoint.Attachment(
                node: node,
                points: points,
                inside: (stubIsInside ? snap.distance : 0) + (edge.kind.isInside ? length : 0),
                outside: (stubIsInside ? 0 : snap.distance) + (edge.kind.isInside ? 0 : length),
                kind: edge.kind,
                level: graph.nodes[edge.a].level
            )
        }
        return Endpoint(
            place: place,
            attachments: [
                attachment(toward: edge.a, along: line[..<bends].reversed(), fraction: snap.fraction),
                attachment(toward: edge.b, along: Array(line[bends...]), fraction: 1 - snap.fraction),
            ],
            position: .init(edge: snap.edge, fraction: snap.fraction, stub: snap.distance, stubIsInside: stubIsInside, join: join)
        )
    }

    /// A walk that stays on one edge never reaches a node, so it needs its own connection.
    private func directWalk(from start: Endpoint, to end: Endpoint) -> Endpoint.Attachment? {
        guard let from = start.position, let to = end.position, from.edge == to.edge else { return nil }
        let edge = graph.edges[from.edge]
        let line = graph.line(of: edge)
        let first = Self.bendsBefore(fraction: from.fraction, line: lines[from.edge])
        let last = Self.bendsBefore(fraction: to.fraction, line: lines[from.edge])
        let middle = from.fraction <= to.fraction ? Array(line[first..<max(first, last)]) : Array(line[last..<max(first, last)].reversed())
        let length = abs(to.fraction - from.fraction) * edge.length
        let stubs = [(from.stub, from.stubIsInside), (to.stub, to.stubIsInside)]
        return Endpoint.Attachment(
            node: -1,
            points: [start.place, from.join] + middle + [to.join, end.place],
            inside: (edge.kind.isInside ? length : 0) + stubs.filter(\.1).reduce(0) { $0 + $1.0 },
            outside: (edge.kind.isInside ? 0 : length) + stubs.filter { !$0.1 }.reduce(0) { $0 + $1.0 },
            kind: edge.kind,
            level: graph.nodes[edge.a].level
        )
    }

    // MARK: Routes

    /// The routes worth choosing between: the fastest, the most indoor, and the best
    /// trade-offs between them, fastest first. Empty when there's no way there.
    public func routes(from start: Endpoint, to end: Endpoint) -> [Route] {
        let direct = directWalk(from: start, to: end)
        var found: [Route] = []
        for weight in model.outsideWeights {
            guard let walk = search.cheapestWalk(from: start, to: end, direct: direct, outsideWeight: weight) else { continue }
            let route = self.route(walk, from: start, to: end, direct: direct)
            if !found.contains(where: { $0.edges == route.edges }) {
                found.append(route)
            }
        }
        let quickest = found.map(\.seconds).min() ?? 0
        let longest = max(quickest * model.maximumDetour, quickest + model.detourAllowanceSeconds)
        let front = found
            .filter { route in route.seconds <= longest && !found.contains { route.isBeaten(by: $0) } }
            .sorted { ($0.seconds, $0.outsideLength) < ($1.seconds, $1.outsideLength) }
        guard let fastest = front.first, let mostIndoor = front.last else { return [] }
        // These two are the reason to have a list, so everything else has to differ from them.
        var kept = isSameRoute(fastest, mostIndoor) ? [fastest] : [fastest, mostIndoor]
        for route in front.dropFirst().dropLast() where !kept.contains(where: { isSameRoute(route, $0) }) {
            kept.append(route)
        }
        return Self.labeled(Self.spread(kept.sorted { $0.seconds < $1.seconds }, limit: model.maximumRoutes))
    }

    private func isSameRoute(_ a: Route, _ b: Route) -> Bool {
        guard a.edges != b.edges else { return true }
        let shared = a.edges.intersection(b.edges).reduce(0.0) { $0 + graph.edges[$1].length }
        let shorter = min(a.distance, b.distance)
        return shorter <= 0 || (shared / shorter > model.sameRouteOverlap && abs(a.outsideLength - b.outsideLength) < model.worthwhileOutsideMeters)
    }

    /// At most `limit` routes: always the first and last, with the rest evenly picked.
    private static func spread(_ routes: [Route], limit: Int) -> [Route] {
        guard routes.count > limit, limit >= 2 else { return routes }
        return (0..<limit).map { routes[$0 * (routes.count - 1) / (limit - 1)] }
    }

    private static func labeled(_ routes: [Route]) -> [Route] {
        zip(routes, labels(routes.count)).enumerated().map { index, pair in
            var route = pair.0
            route.id = index
            route.label = pair.1
            return route
        }
    }

    /// Names for a list of `count` routes, fastest first.
    static func labels(_ count: Int) -> [Route.Label] {
        guard count > 1 else { return [.best] }
        let middle: [Route.Label] = [.balanced, .lessOutside]
        return [.fastest] + middle.prefix(count - 2) + [.mostIndoor]
    }

    private func route(_ walk: Walk, from start: Endpoint, to end: Endpoint, direct: Endpoint.Attachment?) -> Route {
        var spans: [Route.Span] = []
        var storeys = 0.0

        func add(_ span: Route.Span) {
            if let last = spans.last, last.kind == span.kind, last.to == span.from, span.kind != .stairs {
                spans[spans.count - 1].points += span.points
                spans[spans.count - 1].to = span.to
                spans[spans.count - 1].length += span.length
                spans[spans.count - 1].seconds += span.seconds
            } else if span.length > 0 || span.seconds > 0 || span.points.count > 1 {
                spans.append(span)
            }
        }
        func add(_ attachment: Endpoint.Attachment, reversed: Bool) {
            let length = attachment.inside + attachment.outside
            let points = reversed ? attachment.points.reversed() : attachment.points
            add(Route.Span(kind: attachment.kind, points: points, from: attachment.level, to: attachment.level, length: length, seconds: length / model.walkingSpeed))
        }

        if let first = walk.startAttachment, let last = walk.endAttachment {
            add(start.attachments[first], reversed: false)
            for hop in walk.hops {
                let edge = graph.edges[hop.edge], line = graph.line(of: edge)
                let ends = (graph.nodes[edge.a].level, graph.nodes[edge.b].level)
                add(Route.Span(
                    kind: edge.kind, points: hop.isForward ? line : line.reversed(), from: hop.isForward ? ends.0 : ends.1, to: hop.isForward ? ends.1 : ends.0,
                    length: edge.length, seconds: model.seconds(along: edge)
                ))
                storeys += edge.storeys
            }
            add(end.attachments[last], reversed: true)
        } else if let direct {
            add(direct, reversed: false)
        }

        let attached = [walk.startAttachment.map { start.attachments[$0] }, walk.endAttachment.map { end.attachments[$0] }, walk.startAttachment == nil ? direct : nil].compactMap(\.self)
        let walked = walk.hops.map { graph.edges[$0.edge] }
        let inside = attached.reduce(0) { $0 + $1.inside } + walked.filter(\.kind.isInside).reduce(0) { $0 + $1.length }
        let outside = attached.reduce(0) { $0 + $1.outside } + walked.filter { !$0.kind.isInside }.reduce(0) { $0 + $1.length }
        var buildings: [String] = []
        for span in spans where span.kind == .corridor && span.length > 0 {
            if let building = span.from?.building, buildings.last != building { buildings.append(building) }
        }
        return Route(
            spans: spans,
            distance: inside + outside,
            insideLength: inside,
            outsideLength: outside,
            seconds: spans.reduce(0) { $0 + $1.seconds },
            storeys: storeys,
            buildings: buildings,
            edges: Set(walk.hops.map(\.edge))
        )
    }

    // MARK: Geometry

    private static func length(_ a: SIMD2<Double>, _ b: SIMD2<Double>) -> Double {
        let d = b - a
        return (d * d).sum().squareRoot()
    }

    private static func polylineLength(_ line: [SIMD2<Double>]) -> Double {
        zip(line, line.dropFirst()).reduce(0) { $0 + length($1.0, $1.1) }
    }

    /// The closest point on a segment, and how far along it that is.
    private static func closest(onSegment a: SIMD2<Double>, _ b: SIMD2<Double>, to point: SIMD2<Double>) -> (SIMD2<Double>, Double) {
        let ab = b - a
        let squared = (ab * ab).sum()
        guard squared > 0 else { return (a, 0) }
        let t = min(max(((point - a) * ab).sum() / squared, 0), 1)
        return (a + ab * t, t * squared.squareRoot())
    }

    /// How many of the line's points come before a place `fraction` of the way along it.
    private static func bendsBefore(fraction: Double, line: [SIMD2<Double>]) -> Int {
        let target = fraction * polylineLength(line)
        var walked = 0.0
        for (index, (a, b)) in zip(line, line.dropFirst()).enumerated() {
            walked += length(a, b)
            if walked >= target { return index + 1 }
        }
        return line.count - 1
    }
}
