import json
from pathlib import Path

import scene_beyond
import scene_mesh
from shapely.geometry import Point, Polygon, box

COLORS = json.loads((Path(scene_beyond.__file__).parents[2] / "data/campus/beyond.json").read_text())["colors"]
FRAME = scene_mesh.MapFrame({"longitude": -80.54, "latitude": 43.47})
EAST, NORTH = FRAME.point([-80.53, 43.47])[0], FRAME.point([-80.54, 43.48])[1]
PATCH = box(0, 0, 400, 400)
AT_THE_EDGE, IN_THE_MIDDLE = box(370, 190, 390, 210), box(190, 190, 210, 210)


def lonlat(points):
    return [[-80.54 + x / EAST * 0.01, 43.47 + y / NORTH * 0.01] for x, y in points]


def block(x, y, size=10, **properties):
    ring = [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]
    return {"properties": {"kind": "building", "osmId": "way/1", **properties}, "geometry": {"type": "Polygon", "coordinates": [lonlat(ring)]}}


def street(*points, kind="residential"):
    return {"properties": {"kind": "road", "osmId": "way/2", "class": kind}, "geometry": {"type": "LineString", "coordinates": lonlat(points)}}


def drawn(features, standing=(("TALL", AT_THE_EDGE, 40),)):
    covering = scene_beyond.covering(list(standing), {}, PATCH)
    backdrop, neighbors = scene_mesh.Mesh(), scene_mesh.Mesh()
    scene_beyond.add_beyond(backdrop, neighbors, covering, features, PATCH, COLORS, FRAME)
    return backdrop, neighbors


def corners(mesh):
    return [v[0] for v in mesh.vertices]


def test_only_what_can_be_seen_over_the_edge_needs_covering():
    assert [round(top) for _, top in scene_beyond.covering([("TALL", AT_THE_EDGE, 40), ("MID", IN_THE_MIDDLE, 40)], {}, PATCH)] == [45]
    # Tall enough, and it shows from the middle too.
    assert len(scene_beyond.covering([("MID", IN_THE_MIDDLE, 60)], {}, PATCH)) == 1


def test_a_building_apple_draws_taller_is_covered_that_high():
    [(shape, top)] = scene_beyond.covering([("TALL", AT_THE_EDGE, 40)], {"TALL": 1.5}, PATCH)
    assert top == 63 and shape.contains(AT_THE_EDGE)


def test_the_cover_never_leaves_the_campus():
    [(shape, _)] = scene_beyond.covering([("TALL", box(380, 190, 400, 210), 40)], {}, PATCH)
    assert PATCH.contains(shape)


def test_what_is_drawn_beyond_stays_beyond():
    backdrop, neighbors = drawn([block(420, 200, levels=5), street((380, 220), (500, 220))])
    inside = PATCH.buffer(-0.01)
    assert not any(inside.contains(Point(x, y)) for mesh in (backdrop, neighbors) for x, y, _ in corners(mesh))
    assert max(z for *_, z in corners(neighbors)) == 5 * scene_beyond.STOREY
    assert {z for *_, z in corners(backdrop)} == {0}


def test_nothing_is_drawn_where_nothing_can_be_in_the_way():
    _, neighbors = drawn([block(-300, 200, levels=5)])
    assert not neighbors.vertices
    backdrop, neighbors = drawn([block(420, 200)], standing=[("MID", IN_THE_MIDDLE, 10)])
    assert not backdrop.vertices and not neighbors.vertices


def test_mistakes_in_the_list_are_caught():
    assert scene_beyond.validate({"taller": {"MC": 1.2, "XX": 1.1, "way/1": 0}}, {"MC", "way/1"}) == ["no building XX", "way/1 can't be 0 times as tall"]
