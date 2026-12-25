import json
import math
from pathlib import Path

import pytest
import scene_beyond
import scene_mesh
from shapely.geometry import Polygon, box

DATA = json.loads((Path(scene_beyond.__file__).parents[2] / "data/campus/beyond.json").read_text())
FRAME = scene_mesh.MapFrame({"longitude": -80.54, "latitude": 43.47})
EAST, NORTH = FRAME.point([-80.53, 43.47])[0], FRAME.point([-80.54, 43.48])[1]
COLUMN, ROW = (math.floor(v) for v in scene_beyond.on_tiles(-80.54, 43.47))
TILES = {"west": COLUMN - 1, "east": COLUMN + 1, "north": ROW - 1, "south": ROW + 1}
WEST, SOUTH, *_ = scene_beyond.zone(TILES, FRAME).bounds
PATCH = box(-100, -100, 100, 100)


def lonlat(points):
    return [[-80.54 + x / EAST * 0.01, 43.47 + y / NORTH * 0.01] for x, y in points]


def block(x, y, size=10, **properties):
    ring = [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]
    return {"properties": {"kind": "building", "osmId": "way/1", **properties}, "geometry": {"type": "Polygon", "coordinates": [lonlat(ring)]}}


def street(*points, kind="residential", **properties):
    return {"properties": {"kind": "road", "osmId": "way/2", "class": kind, **properties}, "geometry": {"type": "LineString", "coordinates": lonlat(points)}}


def around(*features):
    return {**DATA, "tiles": TILES, "features": list(features)}


def height(*features):
    mesh = scene_mesh.Mesh()
    scene_beyond.add_neighbors(mesh, around(*features), PATCH, FRAME)
    return max((v[0][2] for v in mesh.vertices), default=0)


def test_a_building_beside_campus_stands_at_its_full_height():
    assert height(block(110, 0, levels=5)) == pytest.approx(5 * scene_beyond.STOREY)


def test_buildings_get_lower_toward_the_edge_and_the_last_stretch_is_flat():
    halfway = scene_beyond.FLAT + scene_beyond.RISE / 2
    assert height(block(WEST + halfway, 0, levels=10)) == pytest.approx(5 * scene_beyond.STOREY, abs=0.1)
    assert height(block(WEST + scene_beyond.FLAT - 20, 0, levels=10)) == 0


def test_the_flat_stretch_is_wide_enough_for_a_tower_of_25_storeys():
    assert scene_beyond.FLAT / scene_beyond.REACH > 25 * scene_beyond.STOREY


def test_campus_has_none_and_neither_do_back_gardens():
    assert height(block(0, 0, levels=5), block(95, 0, levels=5), block(200, 0, size=4)) == 0


def test_the_tiles_have_to_leave_room_around_campus():
    assert scene_beyond.validate(TILES, PATCH, FRAME) == []
    assert "end 200 m from campus" in scene_beyond.validate(TILES, box(WEST + 200, -100, 100, 100), FRAME)[0]
    assert scene_beyond.validate(TILES, box(WEST - 200, -100, 100, 100), FRAME) == ["the tiles don't cover campus"]


def test_a_main_street_is_as_wide_as_its_lanes():
    width = lambda **street: scene_beyond.width(street)
    assert width(**{"class": "secondary"}) == width(**{"class": "secondary"}, lanes=4) > width(**{"class": "secondary"}, lanes=2)
    assert width(**{"class": "residential"}, lanes=2) == scene_beyond.STREET


def ground(*features):
    mesh = scene_mesh.Mesh()
    scene_beyond.add_land(mesh, around(*features), PATCH, FRAME)
    return mesh


def test_the_ground_fills_the_tiles_and_leaves_campus_to_campus():
    mesh = ground()
    area = sum(Polygon([mesh.vertices[i][0][:2] for i in mesh.indices[t:t + 3]]).area for t in range(0, len(mesh.indices), 3))
    assert area == pytest.approx(scene_beyond.zone(TILES, FRAME).area - 198 * 198, rel=1e-6)


def test_main_streets_go_over_small_ones_and_their_edges_under_them():
    color = lambda name: scene_mesh.rgb(DATA["colors"][name])
    mesh = ground(street((200, -200), (200, 200), kind="secondary"), street((110, 0), (300, 0)), block(400, 0))
    drawn = list(dict.fromkeys(mesh.vertices[i][2][:3] for i in mesh.indices))
    assert drawn == [color(name) for name in ("land", "roof", "streetEdge", "street", "roadEdge", "road")]


def test_the_city_is_in_runs_that_say_where_they_are():
    mesh = scene_mesh.Mesh()
    runs = scene_beyond.add_neighbors(mesh, around(block(200, 0, levels=5), block(1500, 900, levels=2)), PATCH, FRAME)
    assert [r["start"] for r in runs] == [0, runs[0]["count"]] and sum(r["count"] for r in runs) == len(mesh.indices)
    assert runs[0]["box"] == pytest.approx([199.9, -0.1, 210.1, 10.1, 18], abs=0.11)
    land = scene_mesh.Mesh()
    runs = scene_beyond.add_land(land, around(street((200, 0), (900, 0))), PATCH, FRAME)
    assert len(runs) >= 3 and sum(r["count"] for r in runs) == len(land.indices)
    assert all(r["box"][2] - r["box"][0] <= scene_beyond.CELL + 0.3 for r in runs[1:])


def names(*features, **changes):
    return scene_beyond.add_names({**around(*features), "stops": [], **changes}, PATCH, FRAME)


def test_street_names_run_along_the_street_and_stay_off_campus():
    found = names(street((-400, 0), (400, 0), name="Lester Street"))
    assert {n["text"] for n in found} == {"LESTER ST"} and {n["kind"] for n in found} == {"street"}
    assert all(abs(n["at"][0]) > 110 and abs(n["at"][2]) == pytest.approx(1) for n in found)


def test_a_name_beside_another_shows_only_from_closer():
    found = names(street((200, 200), (400, 200), name="Hickory Street West", kind="secondary"), street((200, 240), (400, 240), name="Hemlock Street"))
    first, second = found[0], next(n for n in found if n["text"] == "HEMLOCK ST")
    assert first["text"] == "HICKORY ST W" and first["reach"] == scene_beyond.READ_FROM["main"]
    assert second["reach"] == pytest.approx(40 * scene_beyond.APART, abs=2)


def test_parks_lakes_and_stops_have_level_names():
    park = {**block(300, 300, size=100, name="Waterloo Park")}
    park["properties"]["kind"] = "grass"
    found = names(park, stops=[{"name": "The Stop", "at": lonlat([(0, 0)])[0]}])
    assert [(n["kind"], n["text"], n["at"][2:]) for n in found] == [("stop", "The Stop", [0, 0]), ("park", "Waterloo Park", [0, 0])]
    park["properties"]["name"] = "Beechwood Homes Association Recreation Centre"
    assert names(park) == []


def test_spreading_starts_in_the_middle():
    assert scene_beyond.spread(5) == [2, 1, 4, 0, 3]
