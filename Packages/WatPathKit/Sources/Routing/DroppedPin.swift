import CampusGeo

/// A pin on the map, for a place that no building or door marks.
public struct DroppedPin: Hashable, Sendable, Codable {
    public var coordinate: GeoCoordinate
    /// Whether it was placed in the Path Map, and so stands somewhere indoors.
    public var isIndoors: Bool
    /// The floor it stands on, in a building that has its halls drawn.
    public var level: WalkGraph.Level?

    public init(_ coordinate: GeoCoordinate, isIndoors: Bool = false, level: WalkGraph.Level? = nil) {
        self.coordinate = coordinate
        self.isIndoors = isIndoors
        self.level = level
    }

    private enum CodingKeys: CodingKey {
        case isIndoors, level
    }

    /// Pins used to be saved as only a coordinate, and those still have to open.
    public init(from decoder: any Decoder) throws {
        coordinate = try GeoCoordinate(from: decoder)
        let container = try decoder.container(keyedBy: CodingKeys.self)
        isIndoors = try container.decodeIfPresent(Bool.self, forKey: .isIndoors) ?? false
        level = try container.decodeIfPresent(WalkGraph.Level.self, forKey: .level)
    }

    public func encode(to encoder: any Encoder) throws {
        try coordinate.encode(to: encoder)
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(isIndoors, forKey: .isIndoors)
        try container.encodeIfPresent(level, forKey: .level)
    }
}

extension Router {
    /// Joins the graph on the pin's own floor, or on whichever side of the walls it was placed.
    public func endpoint(pin: DroppedPin) -> Endpoint? {
        endpoint(at: pin.coordinate, floors: pin.level.map { [$0.building: $0.floor] } ?? [:], surface: pin.isIndoors ? .indoors : .outdoors)
    }
}
