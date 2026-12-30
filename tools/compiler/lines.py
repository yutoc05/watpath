"""Where bridges and tunnels run (data/campus/lines.geojson): along OpenStreetMap's ways and outlines,
and between the mouths the floor plans show. Each line's `source` says which. Its `width` is in
meters, from the walls the plans draw, and fits the halls at both ends. Where a route isn't known
there is no line, so a connection may have none.

Each feature says what it is. A bridge or tunnel also names its connection and the building at each
end, which is where the floor numbers go. Halls come from the floor plans (plans.py), so a line of
kind `corridor` is only for a building without one. It's just a line, and stays inside buildings.
"""

from __future__ import annotations

from arms import LocalFrame, outline
from issues import Issue
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

KINDS = {"corridor", "bridge", "tunnel"}
# A corridor may leave a building by this much, in meters: outlines aren't exact.
OUTSIDE_TOLERANCE = 0.3
# A line that ends this close to another, in meters, was meant to join it.
JOIN_TOLERANCE = 1.0
WIDTHS = (1.5, 5.0)  # meters: what a bridge or tunnel may measure between its walls


def attach_lines(connections: list[dict], features: list[dict], issues: list[Issue]) -> list[list]:
    """Gives each bridge and tunnel its `paths` and returns the corridors. A path's
    `from` and `to` index its connection's ends; null is a junction (the T in the
    ML–AL–EV1 tunnel)."""
    by_id = {c["id"]: c for c in connections}
    corridors = []
    for index, feature in enumerate(features):
        properties = feature["properties"]
        kind = properties.get("kind")
        points = feature["geometry"]["coordinates"]
        where = f"lines.geojson feature {index}"
        if kind not in KINDS:
            issues.append(Issue("error", f"{where}: unknown kind {kind!r}"))
            continue
        if len(points) < 2:
            issues.append(Issue("error", f"{where}: a line needs two points"))
            continue
        if kind == "corridor":
            if "connection" in properties:
                issues.append(Issue("error", f"{where}: a corridor doesn't belong to a connection"))
            corridors.append(points)
            continue
        connection = by_id.get(properties.get("connection"))
        if connection is None:
            issues.append(Issue("error", f"{where}: no connection {properties.get('connection')!r}"))
            continue
        if connection["kind"] != kind:
            issues.append(Issue("error", f"{where}: {connection['id']} is a {connection['kind']}, not a {kind}"))
            continue
        ends = [e["building"] for e in connection["ends"]]
        unknown = [code for code in (properties.get("from"), properties.get("to")) if code is not None and code not in ends]
        if unknown:
            issues.append(Issue("error", f"{where}: {connection['id']} doesn't reach {unknown[0]}"))
            continue
        start, finish = (ends.index(code) if code is not None else None for code in (properties.get("from"), properties.get("to")))
        width = properties.get("width")
        if not isinstance(width, (int, float)) or not WIDTHS[0] <= width <= WIDTHS[1]:
            issues.append(Issue("error", f"{where}: {connection['id']} needs a width between {WIDTHS[0]:g} and {WIDTHS[1]:g} m, not {width!r}"))
            continue
        connection["paths"].append({"points": points, "from": start, "to": finish, "width": width})
    return corridors


def check_corridors_inside(corridors: list[list], buildings: list[dict], frame: LocalFrame, issues: list[Issue]) -> None:
    """A corridor outside every building is a mistake: only bridges and tunnels are."""
    inside = unary_union([outline(b, frame) for b in buildings])
    for corridor in corridors:
        outside = LineString([frame.to_meters(p) for p in corridor]).difference(inside)
        for piece in getattr(outside, "geoms", [outside]):
            if piece.length > OUTSIDE_TOLERANCE:
                east, north = piece.coords[0]
                issues.append(Issue("error", f"lines.geojson: a corridor runs {piece.length:.1f} m outside the buildings at {frame.to_lonlat((east, north))}"))


def check_lines_meet(features: list[dict], frame: LocalFrame, issues: list[Issue]) -> None:
    """Lines join only at shared vertices: that's how the routing graph knows they meet.
    One that stops just short looks joined on the map and silently isn't."""
    lines = [[tuple(p) for p in f["geometry"]["coordinates"]] for f in features]
    shapes = [LineString([frame.to_meters(list(p)) for p in line]) for line in lines]
    vertices = [set(line) for line in lines]
    for index, line in enumerate(lines):
        for end in (line[0], line[-1]):
            near = Point(frame.to_meters(list(end)))
            others = [i for i, shape in enumerate(shapes) if i != index and shape.distance(near) < JOIN_TOLERANCE]
            if others and not any(end in vertices[i] for i in others):
                issues.append(Issue("error", f"lines.geojson: the line ending at {list(end)} stops short of another: give them a shared vertex"))
