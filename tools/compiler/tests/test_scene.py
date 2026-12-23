import json
import struct
from pathlib import Path

import numpy as np
import pytest
import scene
import scene_inside
from plans import Floor, Plans
from plans import Stair as TracedStair
from scene_mesh import COVER, MapFrame, Mesh
from shapely.geometry import LineString, Point, box

ORIGIN = {"latitude": 43.47, "longitude": -80.54}
FRAME = MapFrame(ORIGIN)
LOOKS_PATH = Path(scene.__file__).parents[2] / "data/campus/looks.json"
LOOK = {"style": "punched", "wall": "#B9714F", "trim": "#EADBC8", "glass": "#5E86A6", "bay": 3.6, "storey": 3.9, "window": [0.5, 0.5]}
INSIDE = {"floor": "#F3E7D0", "floor2": "#E9DABD", "pattern": "tiles", "wall": "#D9B98F", "room": "#75695A", "stairs": "#F08A3C"}
LOOKS = {
    **{k: v for k, v in json.loads(LOOKS_PATH.read_text()).items() if k not in ("looks", "interiors", "buildings")},
    "looks": {"brick": LOOK, "curtain": {**LOOK, "style": "curtain"}},
    "interiors": {"default": INSIDE},
    "buildings": {},
}
EXTERIOR = {"look": "brick", "at": [-80.54, 43.47], "bearing": 90, "blocks": [{"top": 12}]}


def lonlat(points):
    """The frame's inverse: it's a scale and an offset over a campus-sized square."""
    (x0, y0), (x1, _), (_, y1) = (FRAME.point(c) for c in ((-80.54, 43.47), (-80.53, 43.47), (-80.54, 43.48)))
    return [[-80.54 + (x - x0) / (x1 - x0) * 0.01, 43.47 + (y - y0) / (y1 - y0) * 0.01] for x, y in points]


def square(x, y, size):
    return [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]


def building(code, ring, shown="1"):
    return {"code": code, "parts": [{"osmId": f"way/{code}", "outline": lonlat(ring), "holes": []}], "floors": [{"name": "1"}, {"name": "2"}], "shown": shown}


def polygon(ring, **properties):
    return {"type": "Feature", "properties": properties, "geometry": {"type": "Polygon", "coordinates": [lonlat(ring)]}}


def built(surroundings=(), corridors=(), entries=(), plans=None, interiors=()):
    """Two 40 m buildings, 20 m apart, with a bridge between their second floors."""
    buildings = [building("AA", square(0, 0, 40)), building("BB", square(60, 0, 40))]
    levels = [("AA", "2"), ("BB", "2")]
    bridge = {"id": "b", "kind": "bridge", "levels": levels, "z": 4.0, "lowest": True, "paths": [lonlat([(40, 20), (60, 20)])]}
    heights = {(code, name): z for code in ("AA", "BB") for name, z in (("1", 0.0), ("2", 4.0))}
    exteriors = {"AA": EXTERIOR, "BB": EXTERIOR}
    sources = {"looks": LOOKS, "exteriors": exteriors, "interiors": list(interiors), "rooms": [], "parts": [], "landscape": [], "surroundings": list(surroundings)}
    ways = [(code, floor, lonlat(points)) for code, floor, points in entries]
    return scene.build_scene({"origin": ORIGIN}, buildings, [], [bridge], [lonlat(c) for c in corridors], ways, plans or Plans(), heights, sources)


def read(data):
    magic, version, length, _ = struct.unpack_from("<4sIII", data)
    assert (magic, version) == (scene.MAGIC, scene.VERSION)
    return json.loads(data[16:16 + length]), data[16 + length:]


def floor_area(mesh, height=0.0):
    """Area of the triangles facing up at one height."""
    vertices, indices = mesh.arrays()
    raw = np.frombuffer(vertices.tobytes(), dtype=np.uint8).reshape(-1, 32)
    p = raw[:, :12].copy().view("<f4").reshape(-1, 3)[np.asarray(indices).reshape(-1, 3)]
    alpha = raw[:, 19][np.asarray(indices).reshape(-1, 3)]
    level = np.all(np.abs(p[:, :, 2] - height) < 1e-4, axis=1) & np.all(alpha == 255, axis=1)
    a, b = p[level, 1] - p[level, 0], p[level, 2] - p[level, 0]
    cross = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    assert np.all(cross > -1e-3), "every floor triangle faces up"
    return cross.sum() / 2


def storey(traced=False, z=0.0, **parts):
    return scene_inside.Storey("AA", 0, z, box(0, 0, 40, 40), traced, **parts)


def drawn(one):
    """A storey's mesh, and what it was made from."""
    mesh = Mesh()
    _, index = scene.look_table(LOOKS)
    return mesh, scene_inside.add_storey(mesh, one, LOOKS, index)


def test_the_file_holds_every_buffer_it_lists():
    header, payload = read(built()[0])
    assert set(header["meshes"]) == {"ground", "outside", "surroundings", "inside"}
    for mesh in header["meshes"].values():
        assert mesh["vertices"]["offset"] % 16 == 0 and mesh["indices"]["offset"] % 16 == 0
        assert mesh["vertices"]["length"] == mesh["vertexCount"] * 32
        span = mesh["indices"]
        indices = np.frombuffer(payload, dtype="<u4", count=mesh["indexCount"], offset=span["offset"])
        assert mesh["indexCount"] % 3 == 0 and (indices.size == 0 or indices.max() < mesh["vertexCount"])
    assert header["trees"]["length"] == header["trees"]["count"] * 16
    assert [b["code"] for b in header["buildings"]] == ["AA", "BB"]


def test_a_corridor_is_carved_and_the_rest_stays_closed():
    one = storey(lanes=[LineString([(-5, 20), (45, 20)])])
    walk = scene_inside.carve(one)
    assert walk.area == pytest.approx(40 * scene_inside.CORRIDOR_WIDTH, abs=8)
    mesh, source = drawn(one)
    assert source == "lines"
    assert floor_area(mesh) == pytest.approx(walk.area, rel=0.01)


def test_rooms_off_the_hall_are_not_walkable():
    walk = scene_inside.carve(storey(lanes=[LineString([(0, 20), (40, 20)])], rooms=[box(5, 22, 15, 30)]))
    assert walk.contains(Point(10, 20)) and not walk.contains(Point(10, 26))


def test_a_short_way_in_is_floor_and_a_long_one_is_not():
    lane, way = LineString([(5, 20), (35, 20)]), lambda top: LineString([(20, 20), (20, top)])
    carve = lambda top: scene_inside.carve(storey(lanes=[lane], ways=[way(top)], entrances=[Point(20, top)]))
    assert carve(32).contains(Point(20, 28))
    assert not carve(40).contains(Point(20, 28))


def test_an_opening_is_square_to_its_wall():
    slanted = LineString([(0, 0), (30, 30)]).buffer(10, cap_style="flat")
    wall = Point(LineString([(0, 0), (30, 30)]).parallel_offset(10, "left").interpolate(0.5, normalized=True))
    gap = scene_inside.opening(slanted, wall, 2.0)
    assert gap.area == pytest.approx(2.0 * 2 * scene_inside.OPENING_DEPTH)
    assert gap.intersection(slanted).area == pytest.approx(gap.area / 2, rel=0.01)


def test_a_bridge_mapped_short_of_its_buildings_reaches_them():
    both = box(0, 0, 40, 40).union(box(60, 0, 100, 40))
    path = scene_inside.reaching(LineString([(43, 20), (56, 20)]), both)
    assert path.coords[0][0] == pytest.approx(39.5) and path.coords[-1][0] == pytest.approx(60.5)
    untouched = LineString([(40, 20), (60, 20)])
    assert scene_inside.reaching(untouched, both).equals(untouched)


def test_a_bridge_mapped_again_as_a_building_is_drawn_once():
    count = lambda *shapes: read(built(surroundings=shapes)[0])[0]["meshes"]["surroundings"]["indexCount"]
    assert count(polygon([(41, 18.5), (59, 18.5), (59, 21.5), (41, 21.5), (41, 18.5)])) == 0
    assert count(polygon(square(45, 45, 12))) > 0


def test_looks_are_checked():
    looks = {**LOOKS, "looks": {"brick": {**LOOK, "style": "wavy"}}, "buildings": {"AA": {"interior": "marble"}, "ZZ": {}}}
    issues = scene.validate(looks, {"AA": EXTERIOR, "BB": EXTERIOR}, [], {"AA", "BB"}, [polygon(square(0, 0, 5), code="QQ")])
    assert {i.severity for i in issues} == {"error"} and len(issues) == 4
    assert all(any(word in i.message for i in issues) for word in ("wavy", "marble", "ZZ", "QQ"))


HALLS = [box(1, 8, 15, 12), box(25, 8, 39, 12)]
BETWEEN = LineString([(2, 10), (38, 10)])


def test_a_plan_says_how_wide_the_halls_are():
    one = storey(traced=True, halls=HALLS, lanes=[BETWEEN])
    walk = scene_inside.carve(one)
    # Two 4 m halls, and only the 10 m between them carved at a guess.
    assert walk.area == pytest.approx(2 * 14 * 4 + 10 * scene_inside.LINK_WIDTH, rel=0.03)
    mesh, source = drawn(one)
    assert source == "plan"
    assert floor_area(mesh) == pytest.approx(walk.area, rel=0.01)


def test_the_universitys_plans_come_before_any_other():
    plans = Plans({("AA", "1"): Floor(hall=[[lonlat(h.exterior.coords)] for h in HALLS])})
    other = polygon([(5, 20), (35, 20), (35, 35), (5, 35), (5, 20)], code="AA", kind="hall")
    meshes = lambda **more: read(built(**more)[0])[1]
    assert meshes(plans=plans) == meshes(plans=plans, interiors=[other])
    assert meshes() != meshes(interiors=[other])


def test_the_shadow_stays_at_the_foot_of_the_walls():
    one = storey(traced=True, halls=HALLS, lanes=[BETWEEN])
    mesh, _ = drawn(one)
    raw = np.frombuffer(mesh.arrays()[0].tobytes(), dtype=np.uint8).reshape(-1, 32)
    spots = raw[:, :12].copy().view("<f4").reshape(-1, 3)
    shadow = np.abs(spots[:, 2] - 0.03) < 1e-4
    assert shadow.any()
    walk = scene_inside.carve(one)
    walls, middle = box(0, 0, 40, 40).difference(walk), LineString([(3, 10), (37, 10)])
    for (x, y, _), alpha in zip(spots[shadow], raw[shadow, 19]):
        assert walk.distance(Point(x, y)) < 0.01
        if alpha:
            assert walls.distance(Point(x, y)) < scene_inside.SHADOW
            # So nothing dark lies across the way from one hall to the next.
            assert middle.distance(Point(x, y)) > 0.05


def test_every_traced_floor_has_its_own_part_of_the_mesh():
    ring = lambda shape: [lonlat(shape.exterior.coords)]
    floors = {("AA", name): Floor(storey=[ring(box(0, 0, 40, 40))], hall=[ring(HALLS[0])]) for name in ("1", "2")}
    box_ = lonlat([(6, 9), (6, 11), (12, 11), (12, 9)])
    stair = TracedStair("AA", "1", "2", False, box_, [[*lonlat([(5, 10)])[0], 0], [*lonlat([(13, 10)])[0], 1]])
    header, _ = read(built(plans=Plans(floors, [stair]))[0])
    aa, bb = header["buildings"]
    assert [(f["name"], f["z"]) for f in aa["floors"]] == [("1", 0.0), ("2", 4.0)] and aa["shown"] == 0
    assert [s["from"] for s in aa["stairs"]] == [0]
    # Nobody traced BB, so it only has the floor it's shown on.
    assert [f["name"] for f in bb["floors"]] == ["1"] and bb["stairs"] == []
    assert header["bridges"][0]["ends"] == [{"building": 0, "floor": 1}]
    # Under floor 1 there's nothing, and under floor 2 the storey below, closed.
    assert aa["floors"][0]["under"]["count"] == 0 < aa["floors"][1]["under"]["count"]
    # Between them, the parts cover the whole mesh and never share any of it.
    parts = [part for b in (aa, bb) for part in (b["floors"][-1]["under"], *(f["own"] for f in b["floors"]), *b["stairs"])] + header["bridges"]
    at = 0
    for part in sorted(parts, key=lambda p: (p["start"], p["count"])):
        assert part["start"] == at
        at += part["count"]
    assert at == header["meshes"]["inside"]["indexCount"]


def flight(**more):
    """A stair 2 m wide and 6 m long, from the ground to 4 m up."""
    return scene_inside.Stair(**{"box": [(10, 12), (10, 10), (16, 10), (16, 12)], "turns": False, "low": 0.0, "high": 4.0, **more})


@pytest.mark.parametrize("turns", [False, True])
def test_steps_climb_evenly_from_one_floor_to_the_next(turns):
    steps = flight(turns=turns).steps()
    tops = [top for _, top in steps]
    assert tops == sorted(tops) and 0 < tops[0] < 0.6 and 3.4 < tops[-1] < 4
    assert max(b - a for a, b in zip(tops, tops[1:])) < 0.4
    assert sum(step.area for step, _ in steps) == pytest.approx(12, rel=0.05)
    first, last = steps[0][0].centroid.x, steps[-1][0].centroid.x
    # One that turns back comes out beside its own foot.
    assert first < 11 and (last < 12 if turns else last > 15)


def test_the_floor_is_open_above_a_stair():
    hall = {"halls": [box(5, 5, 35, 20)]}
    whole, opened = (floor_area(drawn(storey(traced=True, z=4.0, down=down, **hall))[0], 4.0) for down in ([], [flight()]))
    assert whole - opened == pytest.approx(12, rel=0.02)


def test_the_ground_hides_a_stair_that_goes_down_outside_the_building():
    def cover(stair):
        mesh = Mesh()
        scene_inside.add_cover(mesh, storey(down=[stair]), box(0, 0, 40, 40))
        return mesh.vertices

    outside = [(38, 12), (38, 10), (44, 10), (44, 12)]
    hidden = cover(flight(box=outside, low=-4.0, high=0.0))
    assert hidden and all(rgba[3] == 0 and params[3] == COVER for _, _, rgba, _, params in hidden)
    assert all(position[0] >= 40 and position[2] == 0 for position, *_ in hidden)
    assert cover(flight(box=outside)) == []


OUTLINE = box(0, 0, 40, 40)
BODY = OUTLINE.buffer(-0.5, join_style="mitre")


def test_stubs_and_slots_are_tidied_away():
    hall = box(5, 5, 35, 15)
    stub, slot = box(20, 5, 20.4, 7), box(10, 15, 10.6, 16.5)
    tidied = scene_inside.tidied(hall.difference(stub).union(slot), OUTLINE, BODY)
    assert tidied.symmetric_difference(hall).area < 0.1


def test_a_thin_wall_between_two_halls_is_kept():
    wall = box(20, 5, 20.4, 15)
    tidied = scene_inside.tidied(box(5, 5, 35, 15).difference(wall), OUTLINE, BODY)
    assert tidied.intersection(wall).area < 0.1


def test_a_door_whose_wall_is_gone_goes_with_it():
    hall = {"traced": True, "halls": [box(5, 5, 35, 15)]}
    size = lambda *doors: len(drawn(storey(**hall, doors=[LineString(d) for d in doors]))[0].indices)
    assert size([(10, 15), (11, 15)]) > size()
    assert size([(20, 9), (20, 10)]) == size()
