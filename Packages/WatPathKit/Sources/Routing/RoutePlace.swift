/// Where on campus someone walking a route is, as they'd say it themselves.
public enum RoutePlace: Sendable, Equatable {
    case floor(WalkGraph.Level)
    /// The floors run the way they're walked.
    case stairs(building: String, from: String, to: String)
    /// Between two buildings, by code.
    case bridge(from: String, to: String)
    case tunnel(from: String, to: String)
    case outside

    private init?(_ span: Route.Span) {
        switch (span.kind, span.from, span.to) {
        case (.outdoor, _, _): self = .outside
        case (.bridge, let from?, let to?) where from.building != to.building: self = .bridge(from: from.building, to: to.building)
        case (.tunnel, let from?, let to?) where from.building != to.building: self = .tunnel(from: from.building, to: to.building)
        case (.stairs, let from?, let to?) where from != to: self = .stairs(building: from.building, from: from.floor, to: to.floor)
        case (_, let from?, let to?) where from == to: self = .floor(from)
        default: return nil
        }
    }

    /// The two as one place, if that's how anyone would think of them: a hall that carries on, or
    /// one flight of stairs after another.
    private func joined(with next: RoutePlace) -> RoutePlace? {
        if self == next { return self }
        if case .stairs(let building, let from, let landing) = self, case .stairs(building, landing, let to) = next, from != to {
            return .stairs(building: building, from: from, to: to)
        }
        return nil
    }

    /// The places along a route in order, and how far along it each one ends. Anywhere it only is
    /// for less than `shortest` meters on the way, like a landing, counts as part of what came before.
    static func along(_ route: Route, shortest: Double) -> [(end: Double, place: RoutePlace)] {
        typealias Run = (end: Double, length: Double, place: RoutePlace)
        func joined(_ runs: [Run]) -> [Run] {
            runs.reduce(into: []) { joined, run in
                if let last = joined.last, let place = last.place.joined(with: run.place) {
                    joined[joined.count - 1] = (run.end, last.length + run.length, place)
                } else {
                    joined.append(run)
                }
            }
        }
        var runs: [Run] = [], walked = 0.0
        for span in route.spans {
            walked += span.length
            if span.length > 0, let place = RoutePlace(span) { runs.append((walked, span.length, place)) }
        }
        runs = joined(runs)
        let lasting = joined(runs.enumerated().filter { index, run in
            run.length >= shortest || index == 0 || index == runs.count - 1
        }.map(\.element))
        // Each lasts until the next begins, so what was left out goes to the one before it.
        let starts = lasting.dropFirst().map { $0.end - $0.length }
        return zip(lasting, starts + [walked]).map { ($1, $0.place) }
    }
}
