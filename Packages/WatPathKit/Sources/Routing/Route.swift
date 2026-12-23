import CampusGeo

/// A way from one place to another, and what it costs.
public struct Route: Sendable, Identifiable, Equatable {
    public enum Label: String, Sendable, Equatable {
        case best = "Best route"
        case fastest = "Fastest"
        case balanced = "Balanced"
        case lessOutside = "Less outside"
        case mostIndoor = "Most indoor"
    }

    /// A stretch of one kind on one floor, in walking order. Each stair is its own.
    public struct Span: Sendable, Equatable {
        public var kind: WalkGraph.Edge.Kind
        public var points: [RoutePoint]
        /// The floors it starts and ends on: nil outdoors. They're only different for stairs,
        /// and for what joins two buildings.
        public var from: WalkGraph.Level?
        public var to: WalkGraph.Level?
        /// Meters across the ground.
        public var length: Double
        /// How long it takes, including any door and stairs along it.
        public var seconds: Double
    }

    /// Its place in the list it came from.
    public internal(set) var id = 0
    public internal(set) var label = Label.best
    public var spans: [Span]
    /// Meters.
    public var distance: Double
    public var insideLength: Double
    public var outsideLength: Double
    public var seconds: Double
    /// Storeys climbed or descended.
    public var storeys: Double
    /// Buildings passed through, in order.
    public var buildings: [String]
    /// The graph edges it uses, for telling routes apart.
    var edges: Set<Int>

    /// The whole line, from start to finish.
    public var points: [RoutePoint] {
        var line: [RoutePoint] = []
        for point in spans.flatMap(\.points) where line.last != point {
            line.append(point)
        }
        return line
    }

    /// The floor it covers the most ground on in each building, by code.
    public var mainFloors: [String: String] {
        var walked: [WalkGraph.Level: Double] = [:]
        for span in spans where span.kind == .corridor {
            if let level = span.from { walked[level, default: 0] += span.length }
        }
        return Dictionary(grouping: walked, by: \.key.building).compactMapValues { floors in
            floors.max { ($0.value, $1.key.floor) < ($1.value, $0.key.floor) }?.key.floor
        }
    }

    /// The last floor it's on indoors.
    public var lastLevel: WalkGraph.Level? {
        spans.last { $0.to != nil }?.to
    }

    /// How much of the walk is indoors, from 0 to 1.
    public var insideFraction: Double {
        distance > 0 ? insideLength / distance : 1
    }

    /// How long is left from `distance` meters along the route.
    public func secondsRemaining(at distance: Double) -> Double {
        var walked = 0.0
        var left = seconds
        for span in spans {
            let end = walked + span.length
            if distance >= end {
                left -= span.seconds
                walked = end
            } else {
                return max(left - span.seconds * (distance - walked) / span.length, 0)
            }
        }
        return 0
    }

    /// True when `other` is at least as good on both time and time outside, and
    /// better on one of them.
    func isBeaten(by other: Route) -> Bool {
        other.seconds <= seconds && other.outsideLength <= outsideLength
            && (other.seconds < seconds || other.outsideLength < outsideLength)
    }
}
