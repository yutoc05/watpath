import json
from pathlib import Path

import numpy as np
import pytest
import scene_creek
import scene_ground
import scene_mesh
from shapely.geometry import LineString, Point, Polygon, box

DATA = Path(scene_creek.__file__).parents[2] / "data"
COLORS = json.loads((DATA / "campus/looks.json").read_text())["ground"]
FRAME = scene_mesh.MapFrame({"longitude": -80.54, "latitude": 43.47})
EAST, NORTH = FRAME.point([-80.53, 43.47])[0], FRAME.point([-80.54, 43.48])[1]
RAIL = {"kind": "bars", "posts": "#999999", "every": 2, "height": 1, "bars": 3, "lean": 0.3}
DESIGN = {"width": 4, "deck": "#CCCCCC", "edge": {"wide": 0.3, "up": 0.1, "down": 0.5, "wall": "#BBBBBB"}, "rail": RAIL}


def way(osm_id, kind, *points):
    return {"properties": {"osmId": osm_id, "kind": kind, "class": "footway"}, "geometry": {"type": "LineString", "coordinates": [[-80.54 + x / EAST * 0.01, 43.47 + y / NORTH * 0.01] for x, y in points]}}


# A creek running east, a walk up to it from the north, a bridge, and the walk carrying on.
CREEK = way("way/1", "stream", (-40, 0), (40, 0))
WALK = [way("way/2", "path", (0, 30), (0, 6)), way("way/3", "path", (0, -6), (0, -30))]
BRIDGE = way("way/4", "bridge", (0, 6), (0, -6))
MAP = [CREEK, *WALK, BRIDGE]


def described(**changes):
    return {"streams": {"way/1": 6}, "culverts": {"from": [], "into": []}, "beds": {}, "bridges": {"way/4": DESIGN}, **changes}


def drawn(creek=None, landscape=MAP, built=()):
    creek = scene_creek.read(creek or described(), landscape, FRAME)
    ground, standing = scene_mesh.Mesh(), scene_mesh.Mesh()
    shapes = scene_ground.add_ground(ground, box(-30, -30, 30, 30), landscape, {}, creek, list(built), FRAME, COLORS)
    scene_creek.add_bridges(ground, standing, creek, shapes["gap"])
    return creek, ground, standing, shapes


def test_the_water_lies_below_the_ground_and_nothing_level_covers_it():
    creek, ground, _, shapes = drawn(described(bridges={}), [CREEK])
    heights = {round(position[2], 2) for position, *_ in ground.vertices}
    assert heights == {0, -scene_creek.DEPTH}
    assert shapes["gap"].contains(Point(0, 0)) and shapes["gap"].bounds[3] == pytest.approx(3 + scene_creek.BANK, abs=0.6)
    level = [ground.vertices[i][0] for i in ground.indices]
    for a, b, c in zip(level[::3], level[1::3], level[2::3]):
        if a[2] == b[2] == c[2] == 0:
            middle = Point(np.mean([a[:2], b[:2], c[:2]], axis=0))
            assert not shapes["gap"].buffer(-0.1).contains(middle)


def test_a_stream_can_widen_on_its_way_down():
    line = LineString([(0, 0), (100, 0)])
    shape = scene_creek.flowing(line, [2, 8])
    across = lambda x: shape.intersection(LineString([(x, -20), (x, 20)])).length
    assert across(3) < 3.5 and across(97) > 6.5


def test_smoothing_keeps_the_ends():
    line = scene_creek.smoothed(LineString([(0, 0), (10, 0), (10, 10)]))
    assert line.coords[0] == (0, 0) and line.coords[-1] == (10, 10) and len(line.coords) > 5


def test_a_bridge_reaches_the_top_of_both_banks():
    short = way("way/4", "bridge", (0, 3), (0, -3))
    creek, _, standing, shapes = drawn(landscape=[CREEK, *WALK, short])
    [bridge] = creek.bridges
    ends = [Point(bridge.line.coords[i]) for i in (0, -1)]
    assert all(not shapes["gap"].contains(end) for end in ends) and bridge.line.length < 12
    assert min(position[2] for position, *_ in standing.vertices) == pytest.approx(-0.5)
    assert max(position[2] for position, *_ in standing.vertices) > 1


def test_a_bridge_that_stops_in_the_water_is_a_mistake():
    with pytest.raises(ValueError, match="way/4 ends in the water"):
        drawn(landscape=[CREEK, way("way/4", "bridge", (-4, 0), (4, 0))])


def test_what_shows_below_the_deck_faces_out():
    # Seen from the other side it would be drawn over the deck, which hides nothing.
    creek, _, standing, _ = drawn()
    below = [(position, normal) for position, normal, *_ in standing.vertices if position[2] < 0]
    assert below and all(position[0] * normal[0] > 0 for position, normal in below)


def test_a_walk_into_the_water_needs_a_bridge():
    creek = scene_creek.read(described(), MAP, FRAME)
    assert scene_creek.crossed(creek, MAP, FRAME) == []
    assert scene_creek.crossed(creek, [*MAP, way("way/9", "path", (9, 20), (9, -20))], FRAME) == ["way/9"]


def test_a_walk_along_the_bank_and_the_ground_under_a_building_stay():
    beside = way("way/5", "path", (-30, 4), (30, 4))
    hall = box(10, -20, 25, -2)
    *_, shapes = drawn(described(bridges={}), [CREEK, beside], [hall])
    assert not shapes["gap"].intersects(FRAME.line(beside["geometry"]["coordinates"]).buffer(1.2))
    # The creek is nearer than any bank would be, so it runs under the hall, as it does under a walkway.
    assert shapes["gap"].intersects(hall)
    pond = {"properties": {"osmId": "way/6", "kind": "water"}, "geometry": {"type": "Polygon", "coordinates": [way("", "", (-20, 10), (20, 10), (20, 25), (-20, 25), (-20, 10))["geometry"]["coordinates"]]}}
    *_, shapes = drawn(described(bridges={}), [CREEK, pond], [box(0, 22, 10, 40)])
    assert shapes["gap"].contains(Point(-10, 18)) and not shapes["gap"].intersects(box(0, 22, 10, 40).buffer(-0.1))


def test_a_culvert_ends_the_water_in_a_wall():
    creek, _, _, shapes = drawn(described(streams={"way/7": 6}, culverts={"from": ["way/7"], "into": []}, bridges={}), [way("way/7", "stream", (-10, 0), (40, 0))])
    assert shapes["gap"].bounds[0] == pytest.approx(-10, abs=0.1)
    standing = scene_mesh.Mesh()
    scene_creek.add_culverts(standing, creek, (200, 200, 200))
    below = [normal for position, normal, *_ in standing.vertices if position[2] < -0.5]
    assert below and all(normal[0] > 100 for normal in below), "it faces the water"


def test_bushes_keep_off_the_water_and_the_bridge():
    creek, *_, shapes = drawn()
    bushes = scene_creek.plant_bushes(creek, shapes["gap"])
    assert len(bushes) > 10 and bushes == scene_creek.plant_bushes(creek, shapes["gap"]), "the same every time"
    assert all(not shapes["gap"].contains(spot) and spot.distance(creek.bridges[0].line) > scene_creek.CLEARING for spot, _ in bushes)


def test_mistakes_in_the_file():
    assert scene_creek.validate(described(), MAP) == []
    wrong = described(streams={"way/8": 5}, culverts={"from": ["way/1"], "into": []}, bridges={"way/5": {"rail": {"kind": "rope"}}})
    assert scene_creek.validate(wrong, MAP) == [
        "no stream way/8 in OSM", "way/1 isn't drawn, so it has no culvert", "no bridge way/5 over a stream in OSM",
        "the bridge way/4 has no design", "way/5 has unknown rails 'rope'",
    ]
