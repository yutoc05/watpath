"""The tracks trains run on through the 3D campus, for the app to run them (Train.swift)."""

from __future__ import annotations

from scene_mesh import MapFrame
from shapely.geometry import LineString, Point
from shapely.ops import substring

# How much track to keep past the edge of the map, for a whole train to stand on.
APPROACH = 45.0
# Ways that follow each other share an end, give or take this much.
JOINT = 0.5


def joined(name: str, ways: list[LineString]) -> LineString:
    """One line down ways that follow each other, whichever way round each was drawn."""
    points = list(ways[0].coords)
    if len(ways) > 1 and Point(points[0]).distance(ways[1]) < Point(points[-1]).distance(ways[1]):
        points.reverse()
    for way in ways[1:]:
        onward = list(way.coords)
        if Point(points[-1]).distance(Point(onward[0])) > JOINT:
            onward.reverse()
        if Point(points[-1]).distance(Point(onward[0])) > JOINT:
            raise ValueError(f"train.json: the {name} track has a gap at {[round(v) for v in points[-1]]}")
        points += onward[1:]
    return LineString(points)


def tracks(specs: list[dict], landscape: list[dict], patch, frame: MapFrame) -> list[dict]:
    """Each track as far as the map goes and a little past it: its points, how far along them a
    train enters and leaves the map, and how far its stop is."""
    rails = {f["properties"]["osmId"]: f for f in landscape if f["properties"]["kind"] == "rail"}
    found = []
    for spec in specs:
        name = spec["name"]
        if missing := [way for way in spec["ways"] if way not in rails]:
            raise ValueError(f"train.json: the {name} track has no rails in OSM for {', '.join(missing)}")
        line = joined(name, [frame.line(rails[way]["geometry"]["coordinates"]) for way in spec["ways"]])
        on_map = line.intersection(patch)
        if on_map.geom_type != "LineString" or on_map.length < 4 * APPROACH:
            raise ValueError(f"train.json: the {name} track doesn't cross the map in one piece")
        enter, leave = sorted(line.project(Point(end)) for end in (on_map.coords[0], on_map.coords[-1]))
        start = max(enter - APPROACH, 0)
        track = substring(line, start, min(leave + APPROACH, line.length))
        stop = line.project(Point(frame.point(spec["stop"])))
        if not enter < stop < leave:
            raise ValueError(f"train.json: the {name} track's stop is off the map")
        found.append({
            "name": name,
            "points": [[round(x, 2), round(y, 2)] for x, y in track.coords],
            "enter": round(enter - start, 2), "leave": round(leave - start, 2), "stop": round(stop - start, 2),
        })
    return found
