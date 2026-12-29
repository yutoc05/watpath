import json
from pathlib import Path

import numpy as np
import pytest
import scene_buildings
from arms import snapped
from scene_mesh import MapFrame, Mesh
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

DATA = Path(scene_buildings.__file__).parents[2] / "data/campus"
LOOKS = json.loads((DATA / "looks.json").read_text())
ORIGIN = [-80.54, 43.47]
FRAME = MapFrame({"longitude": ORIGIN[0], "latitude": ORIGIN[1]})
X, Y = FRAME.point(ORIGIN)
OUTLINE = box(X, Y, X + 40, Y + 20)


def exterior(*blocks, **more):
    """Facing east, so u runs east from the outline's southwest corner and v north."""
    return {"look": "brownBrick", "at": ORIGIN, "bearing": 90, "blocks": list(blocks), **more}


def layout(*blocks):
    spec = exterior(*blocks)
    return scene_buildings.layout(spec, scene_buildings.Site(spec, OUTLINE, [], FRAME), LOOKS)


def built(*blocks):
    """The mesh's corners, from the outline's own, and how tall the building is."""
    mesh = Mesh()
    names = {name: i + 1 for i, name in enumerate(LOOKS["looks"])}
    height, _ = scene_buildings.add_building(mesh, 0, OUTLINE, [], exterior(*blocks), LOOKS, names, FRAME)
    return np.array([position for position, *_ in mesh.vertices]) - [X, Y, 0], height


def test_a_building_is_described_from_its_own_corner():
    [block] = layout({"area": [0, 0, 10, 5], "top": 8})
    assert block.shape.bounds == pytest.approx((X, Y, X + 10, Y + 5), abs=0.01)


def test_blocks_stay_inside_the_outline_unless_they_are_free():
    inside, free = (layout({"area": [30, 0, 60, 20], "top": 8, **more})[0] for more in ({}, {"free": True}))
    assert inside.shape.area == pytest.approx(200, rel=0.01)
    assert free.shape.area == pytest.approx(600, rel=0.01)


def test_a_block_on_the_ground_replaces_what_came_before_it():
    whole, court = layout({"top": 12}, {"area": [10, 5, 20, 15], "top": 1})
    assert whole.shape.area == pytest.approx(700, rel=0.01) and court.shape.area == pytest.approx(100, rel=0.01)
    whole, upper = layout({"top": 12}, {"area": [10, 5, 20, 15], "bottom": 12, "top": 15})
    assert whole.shape.area == pytest.approx(800, rel=0.01) and upper.bottom == 12


def test_no_two_blocks_share_space():
    blocks = layout({"top": 12}, {"area": [5, 5, 25, 15], "top": 16}, {"area": [20, 0, 40, 10], "bottom": 4, "top": 9}, {"area": [22, 8, 30, 18], "bottom": 12, "top": 14})
    for i, a in enumerate(blocks):
        for b in blocks[i + 1:]:
            assert min(a.top, b.top) <= max(a.bottom, b.bottom) or a.shape.intersection(b.shape).area < 0.05
    middle = Point(X + 30, Y + 5)
    assert sorted((b.bottom, b.top) for b in blocks if b.shape.contains(middle)) == [(0, 4), (4, 9), (9, 12)]


def test_a_strip_too_thin_to_be_anything_goes_to_the_block_beside_it():
    low, tall = layout({"top": 6}, {"area": [0.4, 0, 20, 20], "top": 15})
    assert tall.shape.bounds[0] == pytest.approx(X, abs=0.03) and low.shape.bounds[0] == pytest.approx(X + 20, abs=0.03)


def test_areas_turn_with_the_walls():
    spec = exterior({"area": [10, 5, 20, 15], "top": 8}, {"area": [25, 5, 35, 15], "turn": 0, "top": 8}, turn=45)
    turned, straight = scene_buildings.layout(spec, scene_buildings.Site(spec, OUTLINE, [], FRAME), LOOKS)
    assert turned.shape.centroid.distance(Point(X + 15, Y + 10)) < 0.01 and turned.shape.bounds[0] == pytest.approx(X + 15 - 50 ** 0.5, abs=0.03)
    assert straight.shape.bounds[0] == pytest.approx(X + 25, abs=0.01)


def test_two_blocks_just_as_tall_have_no_wall_between_them():
    def between(*blocks):
        corners, _ = built(*({**b, "parapet": False} for b in blocks))
        return [z for x, y, z in corners if abs(x - 20) < 0.05 and 1 < y < 19 or abs(x - 20) < 0.05 and z < 5.9]
    halves = {"area": [0, 0, 20, 20]}, {"area": [20, 0, 40, 20]}
    level, stepped = (between({**halves[0], "top": 6}, {**halves[1], "top": top}) for top in (6, 9))
    assert len(level) < len(stepped)


@pytest.mark.parametrize("shape", ["slope", "vault", "gable", "teeth", "hip", "dome"])
def test_a_shaped_roof_rises_from_its_walls(shape):
    more = {"hip": {"to": 0.3}, "dome": {}}.get(shape, {"toward": "+v"})
    corners, height = built({"top": 6, "shape": shape, "rise": 4, **more})
    assert height == 10
    assert corners[:, 2].min() == 0 and corners[:, 2].max() == pytest.approx(10, abs=0.1)


def test_a_slope_climbs_the_way_it_says():
    corners, _ = built({"top": 6, "shape": "slope", "rise": 4, "toward": "+v"})
    south, north = (corners[np.abs(corners[:, 1] - y) < 0.05][:, 2].max() for y in (0, 20))
    assert south == pytest.approx(6, abs=0.05) and north == pytest.approx(10, abs=0.05)


def test_a_slope_can_climb_at_any_angle():
    corners, _ = built({"top": 6, "shape": "slope", "rise": 4, "toward": 45})
    height = lambda x, y: corners[np.hypot(corners[:, 0] - x, corners[:, 1] - y) < 0.1][:, 2].max()
    assert height(0, 0) == pytest.approx(6, abs=0.05) and height(40, 20) == pytest.approx(10, abs=0.05)
    assert 6.5 < height(40, 0) < 9.5 and 6.5 < height(0, 20) < 9.5


def test_a_hip_can_end_in_a_ridge():
    corners, _ = built({"top": 6, "shape": "hip", "rise": 4, "to": [0.6, 0.05]})
    ridge = corners[corners[:, 2] > 9.9]
    assert np.ptp(ridge[:, 0]) == pytest.approx(24, abs=0.5) and np.ptp(ridge[:, 1]) == pytest.approx(1, abs=0.5)


def test_a_panel_moves_onto_the_wall_beside_it():
    blocks = layout({"top": 12})
    meant = LineString([(X + 5, Y - 1), (X + 15, Y - 1)])
    moved = scene_buildings.on_wall(meant, blocks, 0, 10)
    assert [y for _, y in moved.coords] == pytest.approx([Y, Y], abs=0.01) and moved.length == pytest.approx(10)
    far = LineString([(X + 5, Y - 5), (X + 15, Y - 5)])
    assert scene_buildings.on_wall(far, blocks, 0, 10).equals(far)
    # Nor does it move onto a wall that's over by the height it hangs at.
    assert scene_buildings.on_wall(meant, blocks, 13, 15).equals(meant)


def test_a_panel_follows_its_wall_and_stops_at_its_corners():
    def panel(line, **more):
        spec = exterior({"top": 12}, {"area": [0, 0, 10, 2], "top": 0.5}, {"panel": line, "bottom": 2, "top": 10, **more})
        site = scene_buildings.Site(spec, OUTLINE, [], FRAME)
        return unary_union([p.shape for p in scene_buildings.panels(spec, site, scene_buildings.layout(spec, site, LOOKS), LOOKS)])
    x0, y0, x1, y1 = panel([12, -1, 60, -1]).bounds
    assert (x0 - X, x1 - X) == pytest.approx((12, 40), abs=0.1)
    assert y0 - Y == pytest.approx(-0.25, abs=0.02) and y1 - Y == pytest.approx(0, abs=0.05)
    # One that spans a step in the wall is drawn on both sides of it, when it's allowed to reach that far.
    stepped = panel([2, 1, 38, 1], reach=3)
    assert stepped.distance(Point(X + 5, Y + 2)) < 0.05 and stepped.distance(Point(X + 30, Y)) < 0.05
    with pytest.raises(ValueError, match="no wall near panel"):
        panel([5, -9, 15, -9])


def test_a_panel_cut_back_by_a_later_one_leaves_no_wall_behind():
    """What's left of it must not run along the new one, or both would be drawn in one plane."""
    spec = exterior({"top": 12}, {"panel": [0, 0, 40, 0], "bottom": 0, "top": 12, "look": "slatePanel"}, {"panel": [10, 0, 30, 0], "bottom": 0, "top": 12, "look": "tealGlass"})
    site = scene_buildings.Site(spec, OUTLINE, [], FRAME)
    slate, glass = (unary_union([p.shape for p in scene_buildings.panels(spec, site, scene_buildings.layout(spec, site, LOOKS), LOOKS) if p.look == look]) for look in ("slatePanel", "tealGlass"))
    assert slate.area > 0 and glass.length > 38
    assert slate.boundary.intersection(glass.buffer(0.02)).length < 1


def test_the_back_of_a_panel_isnt_drawn():
    """It's just inside the wall, where it would share a plane with the building next door."""
    spec, mesh = exterior({"top": 12}, {"panel": [10, 0, 30, 0], "bottom": 2, "top": 8, "look": "tealGlass"}), Mesh()
    glass = 1 + list(LOOKS["looks"]).index("tealGlass")
    scene_buildings.add_building(mesh, 0, OUTLINE, [], spec, LOOKS, {name: i + 1 for i, name in enumerate(LOOKS["looks"])}, FRAME)
    facing = {tuple(normal[:2]) for _, normal, _, _, params in mesh.vertices if params[0] == glass}
    assert (0, -127) in facing and (0, 127) not in facing


def test_a_block_open_underneath_stands_only_on_its_piers():
    blocks = layout({"top": 12}, {"area": [10, 0, 20, 20], "bottom": 5, "top": 12, "open": True}, {"area": [14, 2, 15.2, 3.2], "top": 5})
    under = lambda x, y: [(b.bottom, b.top) for b in blocks if b.shape.contains(Point(X + x, Y + y))]
    assert under(12, 10) == [(5, 12)] and under(14.6, 2.6) == [(5, 12), (0, 5)] and under(5, 10) == [(0, 12)]


def test_nothing_is_left_above_a_block_open_underneath():
    # A tower's lowest floors, then the passage cut through all of them.
    blocks = layout({"top": 12}, {"bottom": 12, "top": 20}, {"area": [10, 0, 20, 20], "bottom": 5, "top": 9, "open": True})
    over = lambda x: sorted((b.bottom, b.top) for b in blocks if b.shape.contains(Point(X + x, Y + 10)))
    assert over(15) == [(5, 9), (12, 20)] and over(5) == [(0, 12), (12, 20)]


def test_a_court_is_open_to_the_sky():
    blocks = layout({"top": 12}, {"bottom": 12, "top": 20}, {"area": [10, 5, 20, 15], "top": 1, "court": True})
    assert [(b.bottom, b.top) for b in blocks if b.shape.contains(Point(X + 15, Y + 10))] == [(0, 1)]


def test_a_block_with_nothing_under_it_is_a_mistake():
    shelf = {"area": [10, 0, 20, 20], "bottom": 5, "top": 9}
    with pytest.raises(ValueError, match="hangs in the air"):
        built({"area": [0, 0, 10, 20], "top": 12}, shelf)
    built({"area": [0, 0, 10, 20], "top": 12}, {**shelf, "open": True})
    built({"area": [0, 0, 20, 20], "top": 5}, shelf)
    # Eaves and other thin things can.
    built({"area": [0, 0, 10, 20], "top": 12}, {**shelf, "top": 5.4})


def test_a_block_that_never_shows_is_a_mistake():
    for lost in ({"area": [5, 5, 10, 10], "top": 4}, {"area": [90, 0, 99, 9], "top": 4}, {"circle": [5, 5, 0.4], "top": 4}):
        with pytest.raises(ValueError, match="nothing shows"):
            built(lost, {"top": 12})


def test_a_buttress_makes_way_for_a_bridge():
    ribs = {"ribs": [0, 0, 40, 0], "every": 10, "bottom": 0, "top": 10}
    spec, names = exterior({"top": 12}, ribs), {name: i + 1 for i, name in enumerate(LOOKS["looks"])}

    def count(*ways):
        mesh = Mesh()
        scene_buildings.add_building(mesh, 0, OUTLINE, [], spec, LOOKS, names, FRAME, *ways)
        return len(mesh.vertices) - len(built({"top": 12})[0])

    across = LineString([(X + 20, Y - 9), (X + 20, Y)]).buffer(2)
    assert count() > 0 and count(across) * 5 == count() * 4


def dressed(outline, *blocks, **more):
    """The looks a building's walls wear, by the side they face."""
    mesh = Mesh()
    names = {name: i + 1 for i, name in enumerate(LOOKS["looks"])}
    scene_buildings.add_building(mesh, 0, outline, [], exterior(*blocks, **more), LOOKS, names, FRAME)
    looks = {i: name for name, i in names.items()}
    vertices, _ = mesh.arrays()
    found = {}
    for vertex in vertices:
        (x, y, z), look = (int(n) for n in vertex["normal"][:3]), looks.get(int(vertex["params"][0]))
        if z == 0 and look:
            side = ("+u" if x > 0 else "-u") if abs(x) > abs(y) else ("+v" if y > 0 else "-v")
            found.setdefault(side, set()).add(look)
    return found


def test_each_side_can_wear_its_own_look():
    sides = dressed(OUTLINE, {"top": 12}, faces={"-v": "quietBrick", "+u": {"look": "fewWindows", "wall": "#FFFFFF"}})
    assert sides == {"+u": {"fewWindows"}, "-u": {"brownBrick"}, "+v": {"brownBrick"}, "-v": {"quietBrick"}}


def test_a_blocks_own_look_wins_over_the_buildings_faces():
    assert dressed(OUTLINE, {"top": 12, "look": "fewWindows"}, faces={"-v": "quietBrick"})["-v"] == {"fewWindows"}
    assert dressed(OUTLINE, {"top": 12, "faces": {"-v": "fewWindows"}}, faces={"-v": "quietBrick"})["-v"] == {"fewWindows"}


@pytest.mark.parametrize("side", scene_buildings.SIDES)
def test_the_walls_around_a_courtyard_keep_the_buildings_look(side):
    around = OUTLINE.difference(box(X + 10, Y + 5, X + 30, Y + 15))
    sides = dressed(around, {"top": 12}, faces={side: "quietBrick"})
    assert sides.pop(side) == {"quietBrick"}
    assert all(looks == {"brownBrick"} for looks in sides.values()) and len(sides) == 3


def test_mistakes_are_named():
    bad = exterior({"top": 5, "look": "marble"}, {"top": 5, "part": "way/9"}, {"top": 5, "shape": "spire", "rise": 1}, {"top": 5, "ring": [[0, 0], [5, 5], [5, 0], [0, 5]]})
    problems = scene_buildings.validate({"AA": bad, "ZZ": exterior({"top": 5})}, LOOKS, [], {"AA", "BB"})
    assert len(problems) == 6
    assert all(any(word in p for p in problems) for word in ("marble", "way/9", "spire", "crosses itself", "ZZ", "BB has no exterior"))


def test_faces_name_a_side_and_a_look_that_exist():
    problems = scene_buildings.validate({"AA": exterior({"top": 5, "faces": {"north": "brownBrick"}}, faces={"+u": "marble"})}, LOOKS, [], {"AA"})
    assert len(problems) == 2
    assert all(any(word in p for p in problems) for word in ("north", "marble"))


def test_the_real_exteriors_only_use_looks_that_exist():
    exteriors = json.loads((DATA / "exteriors.json").read_text())["buildings"]
    known = [f for name in ("buildings", "parts") for f in json.loads((DATA.parent / f"osm/{name}.geojson").read_text())["features"]]
    assert scene_buildings.validate(exteriors, LOOKS, known, set(exteriors)) == []


def test_joining_blocks_never_loses_one():
    # Two neighbors in E3. The corner they share differs in its last digit.
    shared = [(270.8099681054415, 15.80738626141267), (280.6335144695181, -5.588236118746592), (282.78241523651633, -10.118934104047913)]
    hall = Polygon([(261.8993006384467, 11.332333704002346), *shared])
    wing = Polygon([shared[2], (280.6335144695181, -5.588236118746593), shared[0], (284.3981300995426, -9.339698794813282)])
    joined = unary_union([snapped(shape) for shape in (hall, wing)])
    assert joined.area == pytest.approx(hall.area + wing.area, abs=0.01)
