import json
import math
from pathlib import Path

import pytest
import scene_beyond
import scene_mesh
from shapely.geometry import box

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


def test_the_ground_counts_from_the_north_west_corner():
    land = scene_beyond.land(around(block(0, 0), street((WEST, 0), (0, 0)), street((0, 0), (0, SOUTH), kind="secondary")))
    [ring] = land["areas"][-1]["polygons"][0]
    x, y = (v * land["unit"] for v in (scene_beyond.on_tiles(-80.54, 43.47)[0] - TILES["west"], scene_beyond.on_tiles(-80.54, 43.47)[1] - TILES["north"]))
    assert min(ring[::2]) == pytest.approx(x, abs=1) and max(ring[1::2]) == pytest.approx(y, abs=1)
    assert len(ring) == 8
    [[small], [main]] = land["streets"]
    assert small["lines"][0][0] == pytest.approx(0, abs=20)
    assert main["lines"][0][3] == pytest.approx(3 * land["unit"], abs=20) and main["width"] > small["width"]
