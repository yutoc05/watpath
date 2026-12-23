import json
import struct
from pathlib import Path

import numpy as np
import pytest
import scene
import scene_inside
from scene_mesh import MapFrame, Mesh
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
    "buildings": {"AA": {"look": "brick"}, "BB": {"look": "brick"}},
}


def lonlat(points):
    """The frame's inverse: it's a scale and an offset over a campus-sized square."""
    (x0, y0), (x1, _), (_, y1) = (FRAME.point(c) for c in ((-80.54, 43.47), (-80.53, 43.47), (-80.54, 43.48)))
    return [[-80.54 + (x - x0) / (x1 - x0) * 0.01, 43.47 + (y - y0) / (y1 - y0) * 0.01] for x, y in points]


def square(x, y, size):
    return [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]


def building(code, ring):
    return {"code": code, "parts": [{"osmId": f"way/{code}", "outline": lonlat(ring), "holes": []}], "floors": [{"name": "1"}, {"name": "2"}]}


def polygon(ring, **properties):
    return {"type": "Feature", "properties": properties, "geometry": {"type": "Polygon", "coordinates": [lonlat(ring)]}}


def built(surroundings=(), corridors=(), entries=(), plans=(), interiors=()):
    """Two 40 m buildings, 20 m apart, with a bridge between them."""
    buildings = [building("AA", square(0, 0, 40)), building("BB", square(60, 0, 40))]
    bridge = {"id": "b", "kind": "bridge", "buildings": ["AA", "BB"], "ends": [{"building": "AA", "floors": ["2"]}, {"building": "BB", "floors": ["2"]}],
              "paths": [{"points": lonlat([(40, 20), (60, 20)])}]}
    sources = {"looks": LOOKS, "plans": list(plans), "interiors": list(interiors), "rooms": [], "parts": [], "landscape": [], "surroundings": list(surroundings)}
    return scene.build_scene({"origin": ORIGIN}, buildings, [], [bridge], [lonlat(c) for c in corridors], [(c, lonlat(p)) for c, p in entries], sources)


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


def inside(corridors=(), halls=(), rooms=(), traced=(), doors=()):
    mesh = Mesh()
    _, index = scene.look_table(LOOKS)
    result = scene_inside.add_inside(mesh, "AA", 0, box(0, 0, 40, 40), [LineString(c) for c in corridors], [LineString(h) for h in halls],
                                     list(traced), list(rooms), [Point(d) for d in doors], [], LOOKS, index, FRAME)
    return mesh, result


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
    mesh, result = inside(corridors=[[(-5, 20), (45, 20)]])
    assert result["source"] == "lines"
    assert result["walk"].area == pytest.approx(40 * scene_inside.CORRIDOR_WIDTH, abs=8)
    assert floor_area(mesh) == pytest.approx(result["walk"].area, rel=0.01)


def test_rooms_off_the_hall_are_not_walkable():
    room = polygon([(5, 22), (15, 22), (15, 30), (5, 30), (5, 22)], code="AA", kind="room")
    _, result = inside(corridors=[[(0, 20), (40, 20)]], rooms=[room])
    assert not result["walk"].contains(Point(10, 26))


def test_a_short_way_in_is_floor_and_a_long_one_is_not():
    corridor = [(5, 20), (35, 20)]
    _, near = inside(corridors=[corridor], halls=[[(20, 20), (20, 32)]], doors=[(20, 32)])
    assert near["walk"].contains(Point(20, 28))
    _, far = inside(corridors=[corridor], halls=[[(20, 20), (20, 40)]], doors=[(20, 40)])
    assert not far["walk"].contains(Point(20, 28))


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
    issues = scene.validate({**LOOKS, "buildings": {"AA": {"look": "marble"}, "ZZ": {"look": "brick"}}}, {"AA", "BB"}, [polygon(square(0, 0, 5), code="QQ")])
    errors = [i.message for i in issues if i.severity == "error"]
    assert len(errors) == 3 and any("marble" in e for e in errors) and any("ZZ" in e for e in errors) and any("QQ" in e for e in errors)
    assert [i.message for i in issues if i.severity == "warning"] == ["looks.json: BB has no look, using plain brick"]


HALLS = [polygon([(1, 8), (15, 8), (15, 12), (1, 12), (1, 8)], code="AA", kind="hall"), polygon([(25, 8), (39, 8), (39, 12), (25, 12), (25, 8)], code="AA", kind="hall")]


def test_a_plan_says_how_wide_the_halls_are():
    corridor = [(2, 10), (38, 10)]
    mesh, result = inside(corridors=[corridor], traced=HALLS)
    # Two 4 m halls, and only the 10 m between them carved at a guess.
    assert result["source"] == "plan"
    assert result["walk"].area == pytest.approx(2 * 14 * 4 + 10 * scene_inside.LINK_WIDTH, rel=0.03)
    assert floor_area(mesh) == pytest.approx(result["walk"].area, rel=0.01)


def test_the_universitys_plans_come_before_any_other():
    other = polygon([(5, 20), (35, 20), (35, 35), (5, 35), (5, 20)], code="AA", kind="hall")
    alone, both = (read(built(plans=HALLS, interiors=i)[0])[1] for i in ((), (other,)))
    assert alone == both
    assert read(built(interiors=(other,))[0])[1] != read(built()[0])[1]


def test_the_shadow_stays_at_the_foot_of_the_walls():
    mesh, result = inside(traced=HALLS, corridors=[[(2, 10), (38, 10)]])
    raw = np.frombuffer(mesh.arrays()[0].tobytes(), dtype=np.uint8).reshape(-1, 32)
    spots = raw[:, :12].copy().view("<f4").reshape(-1, 3)
    shadow = np.abs(spots[:, 2] - 0.03) < 1e-4
    assert shadow.any()
    walk = result["walk"]
    walls, middle = box(0, 0, 40, 40).difference(walk), LineString([(3, 10), (37, 10)])
    for (x, y, _), alpha in zip(spots[shadow], raw[shadow, 19]):
        assert walk.distance(Point(x, y)) < 0.01
        if alpha:
            assert walls.distance(Point(x, y)) < scene_inside.SHADOW
            # So nothing dark lies across the way from one hall to the next.
            assert middle.distance(Point(x, y)) > 0.05
