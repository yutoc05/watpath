import pytest
from import_osm import Edge
from import_scene import beyond_box, build_beyond, build_landscape, build_parts, build_rooms, build_surroundings


def way(ident, ring, **tags):
    return {"type": "way", "id": ident, "tags": {k.replace("__", ":"): v for k, v in tags.items()}, "geometry": [{"lon": x, "lat": y} for x, y in ring]}


def square(x, y, size):
    return [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]


OUTLINES = [{"type": "Feature", "properties": {"code": "MC", "osmId": "way/1"}, "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in square(0, 0, 10)]]}}]


EVERYWHERE = Edge([[-1, -1], [90, -1], [90, 80], [-1, 80]])


def test_a_part_belongs_to_the_building_it_stands_in():
    tower = way(2, square(2, 2, 4), building__part="yes", building__levels="6", building__min_level="2")
    elsewhere = way(3, square(50, 50, 4), building__part="yes")
    [part] = build_parts([tower, elsewhere], OUTLINES)
    assert part["properties"] == {"code": "MC", "osmId": "way/2", "levels": 6, "minLevel": 2}


def test_surroundings_leave_out_our_buildings_roofs_and_bridges():
    elements = [way(1, square(0, 0, 10), building="university"), way(4, square(20, 0, 5), building="roof"), way(5, square(30, 0, 5), building="bridge"), way(6, square(40, 0, 5), building="yes", height="12 m")]
    [other] = build_surroundings(elements, OUTLINES, EVERYWHERE)
    assert other["properties"] == {"osmId": "way/6", "height": 12.0}


def test_rooms_need_a_building_and_outdoor_steps_are_not_rooms():
    elements = [way(7, square(1, 1, 2), indoor="corridor"), way(8, square(4, 4, 2), indoor="room", room="toilet"), way(9, square(60, 60, 2), indoor="room"), way(10, [(1, 1), (2, 2)], highway="steps")]
    assert [(f["properties"]["osmId"], f["properties"]["kind"]) for f in build_rooms(elements, OUTLINES)] == [("way/7", "corridor"), ("way/8", "toilet")]


def test_the_ground_skips_tunnels_bridges_and_rooms():
    tree = {"type": "node", "id": 11, "lon": 1.0, "lat": 2.0, "tags": {"natural": "tree", "leaf_type": "needleleaved"}}
    elements = [tree, way(12, [(0, 0), (1, 1)], highway="footway"), way(13, [(0, 0), (1, 1)], highway="footway", tunnel="yes"), way(14, [(0, 0), (1, 1)], highway="footway", bridge="yes"),
                way(15, square(1, 1, 2), indoor="area", landuse="grass"), way(16, square(20, 20, 5), landuse="grass")]
    found = {f["properties"]["osmId"]: f["properties"] for f in build_landscape(elements, EVERYWHERE)}
    assert set(found) == {"node/11", "way/12", "way/16"}
    assert found["node/11"]["conifer"] is True and found["way/12"]["kind"] == "path" and found["way/16"]["kind"] == "grass"


def test_the_ground_has_streams_and_the_bridges_over_them():
    elements = [
        way(1, [(0, 5), (10, 5)], waterway="stream", name="Laurel Creek"), way(2, [(10, 5), (20, 5)], waterway="stream", tunnel="culvert"), way(3, [(0, 9), (9, 9)], waterway="drain"),
        way(4, [(4, 0), (4, 8)], highway="footway", bridge="yes"), way(5, [(6, 0), (6, 8)], highway="footway", bridge="yes", covered="yes"),
        way(6, [(15, 0), (15, 8)], highway="footway", bridge="yes"), way(7, [(2, 0), (2, 4)], highway="footway", bridge="yes"),
    ]
    found = {f["properties"]["osmId"]: f["properties"] for f in build_landscape(elements, EVERYWHERE)}
    assert found == {
        "way/1": {"kind": "stream", "osmId": "way/1", "name": "Laurel Creek"},
        "way/4": {"kind": "bridge", "osmId": "way/4", "class": "footway"},
    }


def test_the_box_around_campus_is_whole_map_tiles():
    assert beyond_box({"west": 8191, "east": 8192, "north": 8191, "south": 8192}) == pytest.approx((-0.021973, -0.021973, 0.021973, 0.021973), abs=1e-6)


def test_beyond_is_only_what_lies_around_campus():
    box = (-0.005, -0.005, 0.015, 0.015)
    edge, step = Edge([[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01]]), 0.0005  # about 55 m
    elements = [
        way(1, square(0.004, 0.004, step), building="yes"), way(2, square(0.01 + step, 0.004, step), building="yes", building__levels="6"), way(3, square(0.02, 0.004, step), building="yes"),
        way(4, [(0.009, 0.002), (0.012, 0.002)], highway="residential", name="Lester Street"), way(5, [(0.009, 0.003), (0.012, 0.003)], highway="footway"), way(6, [(0.009, 0.005), (0.012, 0.005)], highway="service", tunnel="yes"),
        way(7, square(0.01 + step, 0.006, step), leisure="park", name="Waterloo Park"),
        way(8, square(0.012, 0.002, step), landuse="farmland"),
    ]
    assert [f["properties"] for f in build_beyond(elements, edge, box)] == [
        {"kind": "building", "osmId": "way/2", "levels": 6}, {"kind": "field", "osmId": "way/8"}, {"kind": "grass", "osmId": "way/7", "name": "Waterloo Park"}, {"kind": "road", "osmId": "way/4", "class": "residential", "name": "Lester Street"},
    ]


def test_what_is_past_the_edge_of_the_map_is_left_out():
    edge = Edge([[0, 0], [10, 0], [10, 10], [0, 10]])
    houses = [way(1, square(4, 4, 2), building="yes"), way(2, square(30, 4, 2), building="yes")]
    assert [f["properties"]["osmId"] for f in build_surroundings(houses, [], edge)] == ["way/1"]
    # A road that crosses the map stays whole: the compiler cuts it off at the edge.
    ground = [way(3, [(-5, 5), (15, 5)], highway="residential"), way(4, [(-5, 5), (5, 5)], highway="footway"), way(5, [(20, 5), (30, 5)], highway="footway"), way(6, square(-20, -20, 60), landuse="grass")]
    assert {f["properties"]["osmId"] for f in build_landscape(ground, edge)} >= {"way/4", "way/6"}
    assert "way/5" not in {f["properties"]["osmId"] for f in build_landscape(ground, edge)}


def test_what_is_left_out_inside_the_map_belongs_to_the_city_around_it():
    edge = Edge([[0, 0], [10, 0], [10, 10], [0, 10]], [[[3, 3], [8, 3], [8, 8], [3, 8]]])
    houses = [way(1, square(1, 1, 1), building="yes"), way(2, square(5, 5, 1), building="yes")]
    assert [f["properties"]["osmId"] for f in build_surroundings(houses, [], edge)] == ["way/1"]
    assert [f["properties"]["osmId"] for f in build_beyond(houses, edge, (-20, -20, 20, 20))] == ["way/2"]


def test_a_court_says_what_is_played_on_it():
    [court] = build_landscape([way(1, square(4, 4, 2), leisure="pitch", sport="basketball")], EVERYWHERE)
    assert (court["properties"]["kind"], court["properties"]["sport"]) == ("pitch", "basketball")
