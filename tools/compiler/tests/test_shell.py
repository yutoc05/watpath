"""How a building seen from outside is cut off at a floor, and closed around it."""

import json
from pathlib import Path

import numpy as np
import pytest
import scene
import scene_buildings
import scene_inside
import scene_shell
from plans import Floor, Plans, Stair
from scene_mesh import FACADE, MapFrame, Mesh
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

LOOKS = json.loads((Path(scene.__file__).parents[2] / "data/campus/looks.json").read_text())
ORIGIN = [-80.54, 43.47]
FRAME = MapFrame({"longitude": ORIGIN[0], "latitude": ORIGIN[1]})
X, Y = FRAME.point(ORIGIN)


def ground(x0, y0, x1, y1):
    return box(X + x0, Y + y0, X + x1, Y + y1)


SITE = ground(0, 0, 40, 20)


def same(a, b):
    """Whether two shapes differ by no more than a couple of centimeters along their edges."""
    return a.symmetric_difference(b).buffer(-0.011, join_style="mitre").is_empty


def outside(*blocks):
    exterior = {"look": "brownBrick", "at": ORIGIN, "bearing": 90, "blocks": list(blocks)}
    return scene_buildings.put_together(SITE, [], exterior, LOOKS, FRAME)


def storey(shape, z, **parts):
    return scene_inside.Storey("AA", 0, z, shape, True, **parts)


def cut(floor, building, elsewhere=Polygon()):
    """The ground covered by what closes the building around a floor, how high it reaches, and the
    walls of it: their colors, and how low they go."""
    mesh = Mesh()
    scene_shell.add_cut(mesh, floor, building, elsewhere, LOOKS, scene.look_table(LOOKS)[1])
    if not mesh.vertices:
        return Polygon(), 0, set(), None
    corners = [mesh.vertices[i] for i in mesh.indices]
    assert {v[4][3] for v in corners} == {FACADE}
    faces = [corners[i:i + 3] for i in range(0, len(corners), 3)]
    flat = unary_union([Polygon([v[0][:2] for v in f]).buffer(0.001) for f in faces if f[0][1][2] > 64])
    walls = [v for f in faces for v in f if f[0][1][2] < 64]
    return flat, max(v[0][2] for v in corners), {tuple(v[2][:3]) for v in walls}, min((v[0][2] for v in walls), default=None)


def test_whatever_stands_beside_a_floor_is_closed_level_with_it():
    half, building = ground(0, 0, 20, 20), outside({"top": 12})
    lid, top, walls, _ = cut(storey(half, 4.2), building)
    assert lid.symmetric_difference(ground(20, 0, 40, 20)).area < 2
    assert top == pytest.approx(4.2 - scene_inside.UNDER_FLOOR) and not walls  # the outside has those
    # But nothing over what's lower than the floor, on what only begins higher up, or next door.
    assert cut(storey(half, 4.2), outside({"top": 12}, {"area": [20, 0, 40, 20], "top": 3}))[0].is_empty
    assert cut(storey(half, 4.2), outside({"area": [0, 0, 20, 20], "top": 12}, {"area": [20, 0, 40, 20], "bottom": 8, "top": 12, "open": True}))[0].is_empty
    assert cut(storey(half, 4.2), building, ground(20, 0, 40, 20))[0].is_empty


def test_beside_a_floor_on_the_ground_it_is_as_high_as_the_walls():
    lid, top, walls, low = cut(storey(ground(0, 0, 20, 20), 0.0), outside({"top": 12}))
    assert lid.symmetric_difference(ground(20, 0, 40, 20)).area < 3
    assert top == pytest.approx(scene_inside.WALL) and walls and low == 0


def test_a_floor_ends_where_its_building_does_but_halls_stay():
    tower = outside({"top": 4}, {"area": [0, 0, 20, 20], "bottom": 4, "top": 30})
    whole = storey(SITE, 8.4)
    scene_shell.end_at_walls(whole, tower)
    assert whole.outline.symmetric_difference(ground(0, 0, 20, 20)).area < 1
    hall = storey(SITE, 8.4, halls=[ground(5, 8, 30, 12)])
    scene_shell.end_at_walls(hall, tower)
    wall = scene_inside.OUTER_WALL
    assert hall.outline.symmetric_difference(unary_union([ground(0, 0, 20, 20), ground(20, 8 - wall, 30 + wall, 12 + wall)])).area < 1
    # The lowest floors go by what's over the ground, and one under it can be wider than that.
    for z, area in ((0.0, SITE.area), (-4.2, SITE.area)):
        low = storey(SITE, z)
        scene_shell.end_at_walls(low, tower)
        assert low.outline.area == pytest.approx(area, rel=0.01)


def test_a_hall_past_its_building_stands_on_more_of_the_same_wall():
    tower = outside({"top": 4, "wall": "#112233"}, {"area": [0, 0, 20, 20], "bottom": 4, "top": 30, "wall": "#AABBCC"})
    reaching = lambda x: storey(unary_union([ground(0, 0, 20, 20), ground(20, 8, x, 12)]), 8.4)
    _, top, walls, low = cut(reaching(30), tower)
    assert walls == {(0xAA, 0xBB, 0xCC)} and low == pytest.approx(4) and top == pytest.approx(8.4 - scene_inside.UNDER_FLOOR)
    # Of the one it's beside, where there are more.
    two = outside({"top": 4}, {"area": [0, 0, 20, 20], "bottom": 4, "top": 30, "wall": "#AABBCC"}, {"area": [34, 0, 40, 20], "bottom": 4, "top": 30, "wall": "#112233"})
    assert cut(reaching(24), two)[2] == {(0xAA, 0xBB, 0xCC)}
    # By only a little it just sticks out, and hides none of the real wall.
    assert not cut(reaching(21), tower)[2]


def test_a_floor_that_hangs_out_has_nothing_under_it():
    over = outside({"area": [0, 0, 20, 20], "top": 12}, {"area": [20, 0, 40, 20], "bottom": 4.2, "top": 12, "open": True})
    assert not cut(storey(SITE, 4.2), over)[2]
    assert cut(storey(SITE, 1.0), over)[2]


def test_the_roof_that_counts_is_over_most_of_the_halls():
    building = outside({"top": 5}, {"area": [0, 0, 20, 20], "bottom": 5, "top": 20})
    over = lambda *shape: scene_shell.roof_over(ground(*shape), building.blocks)
    assert over(0, 0, 20, 10) == 20 and over(0, 0, 25, 10) == 20 and over(0, 0, 40, 10) == 5
    assert over(60, 0, 80, 10) is None


def test_a_cut_through_a_sloping_roof_is_as_wide_as_the_roof_is_there():
    hip = outside({"top": 4, "shape": "hip", "to": 0.5, "rise": 4})
    [(shape, _)] = hip.section(6)
    assert shape.area == pytest.approx(40 * 20 * 0.75 ** 2, rel=0.01)
    assert not hip.section(8.1)
    rounded = outside({"top": 4, "shape": "dome", "rise": 4})
    assert sum(s.area for s, _ in rounded.section(6)) == pytest.approx(40 * 20 * 0.75, rel=0.01)


def test_a_parapet_is_part_of_what_a_cut_goes_through():
    flat = outside({"top": 4})
    assert sum(s.area for s, _ in flat.section(4.3)) < 80 < flat.section(3.9)[0][0].area
    assert not flat.section(4 + scene_buildings.PARAPET_HEIGHT)


def stairs(building, *boxes, along=()):
    """A stairwell of flights between floors 4 m apart, each a box from its foot east, brought in."""
    place = lambda x, y: list(FRAME.lonlat((X + x, Y + y)))
    plans, heights = Plans(), {("AA", str(n + 1)): 4.0 * n for n in range(len(boxes) + 1)}
    for n, (x0, y0, x1, y1) in enumerate(boxes):
        lower, upper, middle = str(n + 1), str(n + 2), (y0 + y1) / 2
        path = [[*place(x0, middle), 0], [*place(x1, middle), 1]]
        plans.stairs.append(Stair("AA", lower, upper, False, [place(x0, y0), place(x0, y1), place(x1, y1), place(x1, y0)], path, [place(*p) for p in along]))
        plans.floors[("AA", lower)] = Floor(corridor=[[place(20, 10), path[0][:2]]])
        plans.floors[("AA", upper)] = Floor(corridor=[[place(20, 10), path[-1][:2]]])
    lost = scene_shell.bring_in_stairs(plans, heights, {"AA": building}, FRAME)
    return plans, [Polygon([FRAME.point(p) for p in s.box]) for s in plans.stairs], lost


def test_a_stair_that_comes_out_through_a_wall_is_moved_inside():
    house = outside({"top": 12})
    inner = SITE.buffer(-scene_shell.SHEATH + 0.01, join_style="mitre")
    plans, [stair], lost = stairs(house, (37, 5, 41, 7))
    assert not lost and inner.covers(stair) and stair.area == pytest.approx(8, rel=0.01)
    # Paths end where the stair begins now.
    ends = [line[-1] for floor in plans.floors.values() for line in floor.corridor]
    assert ends == [p[:2] for p in plans.stairs[0].path] and FRAME.point(ends[1])[0] - X == pytest.approx(39.7, abs=0.1)
    # So is one that's in the wall, or right against it, but not one that's clear of it.
    assert inner.covers(stairs(house, (36, 5, 40, 7))[1][0])
    assert same(stairs(house, (30, 5, 34, 7))[1][0], ground(30, 5, 34, 7))


def test_a_stairwell_moves_as_one_and_only_as_far_as_it_has_to():
    _, wells, lost = stairs(outside({"top": 5}, {"area": [0, 0, 38, 20], "bottom": 5, "top": 12}), (34, 5, 38, 7), (34, 5, 38, 7))
    assert not lost and same(*wells)  # though only the upper one was out
    assert wells[0].bounds[2] - X == pytest.approx(37.7, abs=0.11) and wells[0].bounds[1] - Y == pytest.approx(5, abs=0.01)


def test_a_stair_gets_smaller_where_nothing_else_would_do_and_is_reported_where_nothing_does():
    narrow = lambda y: outside({"area": [0, 0, 40, y], "top": 12}, {"area": [0, y, 40, 20], "top": 1})
    _, [stair], lost = stairs(narrow(2.4), (10, 0.2, 14, 2.2))
    assert not lost and stair.bounds[3] - stair.bounds[1] == pytest.approx(1.8, abs=0.01)
    _, [stair], lost = stairs(narrow(1.2), (10, 0.2, 14, 2.2))
    assert lost == ["AA's stairs 1–2"] and same(stair, ground(10, 0.2, 14, 2.2))


def test_an_opening_stops_short_of_the_wall_under_it():
    # Its building is only half as deep on the floor below the one shown.
    building = outside({"area": [0, 0, 20, 20], "top": 12}, {"area": [20, 0, 40, 20], "bottom": 4, "top": 12, "open": True})
    floor = storey(SITE, 8.0, below=3.0, voids=[ground(10, 5, 30, 15)], halls=[SITE])
    scene_shell.end_at_walls(floor, building)
    assert unary_union(floor.voids).symmetric_difference(ground(10, 5, 20 - scene_shell.SHEATH, 15)).area < 0.5


def test_a_floor_is_as_wide_as_the_outside_it_stands_in():
    ragged = SITE.difference(ground(0, 0, 0.6, 9)).union(ground(39, 4, 40.4, 8))
    floor = storey(ragged, 4.0)
    scene_shell.end_at_walls(floor, outside({"top": 12}))
    assert same(floor.outline, SITE)
    # Except where a bridge comes in, or a line people walk along would lose its floor.
    line = LineString([(X + 50, Y + 6), (X + 40.4, Y + 6)])
    for floor, bridges in ((storey(ragged, 4.0), [(line, 3.0)]), (storey(ragged, 4.0, lanes=[LineString([(X + 20, Y + 6), (X + 40.3, Y + 6)])]), [])):
        scene_shell.end_at_walls(floor, outside({"top": 12}), bridges)
        assert floor.outline.contains(ground(40.1, 5.5, 40.3, 6.5))


def test_a_floor_doesnt_go_around_the_posts_under_it():
    # People walk by a post under a roof that hangs out.
    porch = {"area": [40, 0, 50, 20], "bottom": 4, "top": 5, "open": True, "free": True}, {"area": [42, 9, 43.1, 12], "top": 4, "free": True}
    floor = storey(SITE, 0.0, lanes=[LineString([(X + 20, Y + 9.5), (X + 46, Y + 9.5)])])
    scene_shell.end_at_walls(floor, outside({"top": 12}, *porch))
    assert same(floor.outline, SITE)


def test_no_outside_wall_shows_in_a_gap_in_a_floor():
    def left(*lower, z=8.0, plan=SITE):
        """The ground that isn't floor any more where the building is lower."""
        floor = storey(plan, z)
        scene_shell.end_at_walls(floor, outside({"top": 12}, *lower))
        return SITE.difference(floor.outline).buffer(-0.05)
    assert left({"area": [5, 9, 35, 10], "top": 6}).is_empty  # a slot
    assert left({"area": [5, 9, 40, 10], "top": 6}).is_empty  # one that's open at its end
    assert left({"area": [10, 5, 15, 10], "top": 6}).is_empty  # a pit
    assert left({"area": [10, 5, 30, 15], "top": 9}).is_empty  # a larger one, with a roof over the floor
    # But a courtyard is one, and so is a corner that isn't built up, or a gap the plan has, too.
    assert left({"area": [10, 5, 30, 15], "top": 6}).area == pytest.approx(200, rel=0.05)
    assert left({"area": [30, 0, 40, 6], "top": 6}).area == pytest.approx(60, rel=0.05)
    pit = ground(10, 5, 15, 10)
    assert left({"area": [10, 5, 15, 10], "top": 6}, plan=SITE.difference(pit)).area == pytest.approx(25, rel=0.1)


def test_no_bit_of_floor_is_left_standing_on_a_roof():
    tower = outside({"top": 4}, {"area": [0, 0, 20, 20], "bottom": 4, "top": 30}, {"area": [35, 5, 39, 9], "bottom": 4, "top": 30})
    floor = storey(SITE, 8.0)
    scene_shell.end_at_walls(floor, tower)
    assert floor.outline.symmetric_difference(ground(0, 0, 20, 20)).area < 1


def test_only_what_is_inside_all_the_way_up_is_enclosed():
    building = outside({"area": [0, 0, 20, 20], "top": 12}, {"area": [20, 0, 40, 20], "top": 6})
    within = lambda low, high: scene_shell.enclosed(building, low, high)
    assert within(0, 5).area == pytest.approx(800, rel=0.01) and within(4, 9).area == pytest.approx(400, rel=0.01)
    assert within(4, 6.1).area == pytest.approx(800, rel=0.01)  # a floor as good as level with a roof
    assert within(13, 15).is_empty
    vault = outside({"top": 4, "shape": "slope", "rise": 4, "toward": "+u"})
    assert np.ptp([x for x, _ in scene_shell.enclosed(vault, 4, 6).exterior.coords]) < 25
