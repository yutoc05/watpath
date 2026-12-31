"""One floor cut open, on made-up halls: what's floor, what's wall, and what stands where."""

import json
from pathlib import Path

import numpy as np
import open_floor
import pytest
import scene
import scene_inside
from scene_mesh import COVER, Mesh, rgb
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

LOOKS = {**json.loads((Path(scene.__file__).parents[2] / "data/campus/looks.json").read_text()), "buildings": {}}
INSIDE = LOOKS["interiors"]["default"]
HALLS = [box(1, 8, 15, 12), box(25, 8, 39, 12)]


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
    """A floor of a 40 m square building, ready to be drawn."""
    one = scene_inside.Storey("AA", 0, z, box(0, 0, 40, 40), traced, **parts)
    if traced:
        one.free = open_floor.gathered(one)
        one.voids = open_floor.plain_voids(one)
        one.free = open_floor.with_passages(one)
    return one


def drawn(one):
    """A storey's mesh, and what it was made from."""
    mesh = Mesh()
    _, index = scene.look_table(LOOKS)
    return mesh, scene_inside.add_storey(mesh, one, LOOKS, index)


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


BETWEEN = LineString([(2, 10), (38, 10)])


def test_a_plan_says_how_wide_the_halls_are():
    one = storey(traced=True, halls=HALLS, lanes=[BETWEEN])
    walk = scene_inside.cut_open(one).walk
    # Two halls 4 m wide, and the 10 m between them just as wide: a narrower way would only be ragged.
    assert walk.area == pytest.approx(38 * 4, rel=0.03)
    mesh, source = drawn(one)
    assert source == "plan"
    assert floor_area(mesh) == pytest.approx(walk.area, rel=0.01)


def test_the_shadow_stays_at_the_foot_of_the_walls():
    one = storey(traced=True, halls=HALLS, lanes=[BETWEEN])
    mesh, _ = drawn(one)
    raw = np.frombuffer(mesh.arrays()[0].tobytes(), dtype=np.uint8).reshape(-1, 32)
    spots = raw[:, :12].copy().view("<f4").reshape(-1, 3)
    shadow = np.abs(spots[:, 2] - 0.03) < 1e-4
    assert shadow.any()
    walk = scene_inside.cut_open(one).walk
    walls, middle = box(0, 0, 40, 40).difference(walk), LineString([(3, 10), (37, 10)])
    for (x, y, _), alpha in zip(spots[shadow], raw[shadow, 19]):
        assert walk.distance(Point(x, y)) < 0.01
        if alpha:
            assert walls.distance(Point(x, y)) < scene_inside.SHADOW
            # So nothing dark lies across the way from one hall to the next.
            assert middle.distance(Point(x, y)) > 0.05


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


def test_a_wall_that_people_walk_through_opens():
    halls = [box(5, 5, 20, 15), box(20.4, 5, 35, 15)]
    wall = Point(20.2, 10)
    assert not scene_inside.cut_open(storey(True, halls=halls)).walk.contains(wall)
    assert scene_inside.cut_open(storey(True, halls=halls, lanes=[LineString([(6, 10), (34, 10)])])).walk.contains(wall)


def test_a_wall_left_across_a_way_is_a_mistake():
    one = storey(True, halls=HALLS)
    one.lanes = [BETWEEN]  # too late for anything to have opened for it
    one.outline = one.outline.difference(box(19, 9, 21, 11))
    assert scene_inside.cut_open(one).walk.contains(Point(17, 10))
    one.free, one.outline = one.free.difference(box(4, 7, 5, 13)), box(0, 0, 40, 40)
    one.flights = [box(18, 0, 22, 40)]
    scene_inside.cut_open(one)


def test_a_door_whose_wall_is_gone_goes_with_it():
    hall = {"traced": True, "halls": [box(5, 5, 35, 15)]}
    size = lambda *doors: len(drawn(storey(**hall, doors=[LineString(d) for d in doors]))[0].indices)
    assert size([(10, 15), (11, 15)]) > size()
    assert size([(20, 9), (20, 10)]) == size()


def triangles(mesh, wanted):
    """The triangles whose corners all pass `wanted`, seen from above."""
    corners = [[mesh.vertices[i] for i in mesh.indices[at : at + 3]] for at in range(0, len(mesh.indices), 3)]
    shapes = [Polygon([v[0][:2] for v in three]) for three in corners if all(wanted(*v) for v in three)]
    return unary_union([shape for shape in shapes if shape.area > 1e-6])


def test_a_door_goes_right_through_the_wall_to_the_hall_behind_it():
    gap = scene_inside.doorway(OUTLINE, box(5, 1, 35, 6), Point(20, 0))
    assert gap.bounds == pytest.approx((18.9, -0.02, 21.1, 1.05), abs=0.1)
    # A hall that stays further off than an outer wall is thick isn't behind the door.
    assert scene_inside.doorway(OUTLINE, box(5, 5, 35, 9), Point(20, 0)) is None


def test_a_door_keeps_clear_of_corners_and_fits_the_hall():
    x0, _, x1, _ = scene_inside.doorway(OUTLINE, box(0.3, 1, 10, 6), Point(0, 0)).bounds
    assert x0 >= scene_inside.CORNER - 0.01 and x1 - x0 == pytest.approx(scene_inside.DOOR_WIDTH, abs=0.05)
    # Behind this one there's only 1.4 m of hall.
    x0, _, x1, _ = scene_inside.doorway(OUTLINE, box(19.3, 1, 20.7, 6), Point(20, 0)).bounds
    assert 19.25 < x0 and x1 < 20.75 and x1 - x0 >= 1


def test_a_stair_outside_the_mapped_outline_gets_walls_around_it():
    tower = flight(box=[(10, 0), (12, 0), (12, -5), (10, -5)])
    whole = scene_inside.squared(OUTLINE, [tower], box(5, 0.5, 35, 6))
    wall = scene_inside.OUTER_WALL
    assert whole.contains(tower.shape.buffer(wall - 0.01, join_style="mitre")) and whole.contains(OUTLINE.buffer(-0.01))
    assert whole.bounds == pytest.approx((0, -5 - wall, 40, 40), abs=0.01) and len(whole.exterior.coords) == 9
    winding = flight(box=[(9, 0), (13, 0), (13, -4), (9, -4)], along=[(10, 0), (10, -3), (13, -3)], width=2.0)
    assert scene_inside.squared(OUTLINE, [winding], Polygon()).contains(winding.shape.buffer(wall - 0.01, join_style="mitre"))


def test_fins_left_where_two_sources_dont_meet_are_cut_off():
    ragged = unary_union([OUTLINE, box(10, 40, 10.3, 42)]).difference(box(20, 39, 20.4, 40))
    assert scene_inside.squared(ragged, [], Polygon()).symmetric_difference(OUTLINE).area < 0.05


def ways_in(spread):
    """A hall 6 m behind the outer wall, and passages to it from two doors."""
    passages = [LineString([(20 + s * spread, 33), (20 + s * spread, 40.5)]).buffer(1.1, cap_style="flat") for s in (-1, 1)]
    return storey(traced=True, halls=[box(5, 30, 35, 34)], lanes=[LineString([(6, 32), (34, 32)])], passages=passages)


def test_each_door_has_its_own_way_in():
    one = ways_in(9)
    walk = scene_inside.cut_open(one).walk
    assert all(walk.contains(passage.intersection(OUTLINE).buffer(-0.02)) for passage in one.passages)
    assert not walk.contains(Point(20, 37))


def test_a_way_in_that_starts_off_the_floor_isnt_floor():
    # The outline has a corner cut out of it, and the straight way from the door goes through there.
    cut = OUTLINE.difference(box(30, 30, 40, 40))
    way = LineString([(35, 32), (20, 40)])
    one = scene_inside.Storey("AA", 0, 0.0, cut, True, ways=[way], entrances=[Point(20, 40)])
    assert scene_inside.entrances(one) == [(None, Point(20, 40))]
    one.ways = [LineString([(25, 32), (20, 40)])]
    [(inside, door)] = scene_inside.entrances(one)
    assert inside.length == pytest.approx(one.ways[0].length) and door.distance(Point(20, 40)) < 0.01


ROOM = box(5, 5, 35, 20)
VOID = box(10, 8, 20, 15)


def over(**more):
    """A floor 4 m up with an opening in it."""
    return storey(traced=True, z=4.0, below=0.0, halls=[ROOM.difference(VOID)], voids=[VOID], **more)


def rails(mesh):
    return triangles(mesh, lambda position, *_: abs(position[2] - 4 - scene_inside.RAIL) < 1e-6)


def test_an_opening_shows_the_floor_below_and_has_a_rail_around_it():
    one = over()
    mesh, _ = drawn(one)
    assert one.hole.symmetric_difference(VOID).area < 0.5
    assert floor_area(mesh) == pytest.approx(VOID.area, rel=0.02)
    assert floor_area(mesh, 4.0) == pytest.approx(ROOM.area - VOID.area, rel=0.02)
    assert rails(mesh).buffer(0.1).contains(VOID.exterior)
    # The lowest floor has nothing under it to show.
    lowest = over()
    lowest.below = None
    assert drawn(lowest)[0].vertices and lowest.hole.is_empty


def test_no_rail_stands_where_a_stair_is_stepped_onto():
    # It goes down through the opening, and is stepped onto from the east.
    down = flight(box=[(14, 12.5), (14, 10.5), (20, 10.5), (20, 12.5)])
    around = rails(drawn(over(down=[down]))[0])
    assert around.distance(Point(20, 11.5)) > 0.5 and around.distance(Point(20, 9)) < 0.1


def test_no_rail_stands_under_a_stair_that_climbs_over_the_opening():
    up = flight(box=[(10, 12.5), (10, 10.5), (4, 10.5), (4, 12.5)], low=4.0, high=8.0)
    crossing = flight(box=[(8, 12.5), (8, 10.5), (14, 10.5), (14, 12.5)], low=4.0, high=8.0)
    assert rails(drawn(over(up=[up]))[0]).distance(Point(10, 9)) < 0.1
    assert rails(drawn(over(up=[crossing]))[0]).intersection(crossing.shape.buffer(-0.1)).area < 0.01


def test_no_strip_too_narrow_to_stand_on_is_left_beside_an_opening():
    # 40 cm of floor between the opening and the wall south of it: nobody walks there.
    ledge = box(10, 5.4, 20, 15)
    one = storey(traced=True, z=4.0, below=0.0, halls=[ROOM.difference(ledge)], voids=[ledge])
    mesh, _ = drawn(one)
    assert not scene_inside.cut_open(one).walk.intersects(box(11, 5.1, 19, 5.3))
    assert rails(mesh).distance(Point(15, 5.4)) > 1 and rails(mesh).distance(Point(15, 15)) < 0.1
    # One that people can walk along stays.
    one = storey(traced=True, z=4.0, below=0.0, halls=[ROOM.difference(ledge)], voids=[ledge], lanes=[LineString([(6, 5.2), (34, 5.2)])])
    assert scene_inside.cut_open(one).walk.contains(box(11, 5.1, 19, 5.3))


def test_no_rail_stands_against_a_wall():
    # The opening goes right up to the wall on the west side.
    open_side = box(5, 8, 20, 15)
    mesh, _ = drawn(storey(traced=True, z=4.0, below=0.0, halls=[ROOM.difference(open_side)], voids=[open_side]))
    assert rails(mesh).distance(LineString([(5, 9), (5, 14)])) > 0.5 and rails(mesh).distance(Point(20, 12)) < 0.1


def test_a_rail_too_short_to_hold_is_left_out():
    whole, bit = LineString([(0, 0), (3, 0)]), LineString([(5, 0), (5.3, 0)])
    assert scene_inside.rail_along(unary_union([whole, bit])).length == pytest.approx(3)


def test_an_opening_is_as_plain_as_the_walls():
    ragged = VOID.union(box(13, 15, 14, 15.8)).difference(box(17, 8, 18, 8.7))
    one = storey(traced=True, z=4.0, below=0.0, halls=[ROOM.difference(ragged)], voids=[ragged])
    assert scene_inside.cut_open(one).hole.symmetric_difference(VOID).area < 0.6


def test_floor_shut_in_behind_a_stair_isnt_floor():
    # The stair fills the hall from wall to wall, 3 m before its end.
    stair, hall = flight(box=[(26, 12), (26, 10), (32, 10), (32, 12)], turns=True), box(5, 10, 35, 12)
    [behind] = scene_inside.behind_stairs(hall, storey(halls=[hall], up=[stair]))
    assert behind.symmetric_difference(box(32, 10, 35, 12)).area < 0.2
    walked = storey(halls=[hall], up=[stair], lanes=[LineString([(33, 11), (35, 11)])])
    assert scene_inside.behind_stairs(hall, walked) == []


def test_the_tops_of_walls_never_lie_over_a_hall(monkeypatch):
    mesh, _ = drawn(storey(True, halls=HALLS))
    tops = triangles(mesh, lambda position, *_: abs(position[2] - scene_inside.WALL) < 1e-6)
    assert not any(tops.intersects(hall.buffer(-0.1)) for hall in HALLS)
    monkeypatch.setattr(scene_inside, "grown", lambda shape, by: box(0, 0, 40, 40))  # as if its holes had been filled in
    with pytest.raises(ValueError, match="the tops of its walls"):
        drawn(storey(True, halls=HALLS))


def test_a_door_drawn_beside_its_wall_moves_onto_it():
    hall = box(5, 5, 35, 15)
    [moved] = scene_inside.on_walls([LineString([(10, 15.3), (11, 15.3)])], hall)
    assert moved.bounds == pytest.approx((10, 15, 11, 15))


def test_a_column_is_left_out_and_a_closed_room_stands():
    column, block = box(15, 9, 16.2, 10.2), box(22, 7, 28, 13)
    one = storey(traced=True, halls=[box(5, 5, 35, 15).difference(unary_union([column, block]))])
    mesh, _ = drawn(one)
    room = rgb(INSIDE["room"])
    rooms = triangles(mesh, lambda position, normal, rgba, *_: position[2] == scene_inside.WALL and tuple(rgba[:3]) == room)
    assert scene_inside.cut_open(one).walk.contains(column)
    assert rooms.intersection(block).area == pytest.approx((6 - 2 * scene_inside.WALL_WIDTH) ** 2, rel=0.05)


def covered(one, seen=Polygon()):
    mesh = Mesh()
    scene_inside.add_cover(mesh, one, seen)
    return triangles(mesh, lambda *_: True)


def test_a_floor_that_overhangs_doesnt_show_the_stairs_under_the_ground():
    stair = flight(box=[(38, 12), (38, 10), (44, 10), (44, 12)], low=-4.0, high=2.0)
    # On the ground the building's own floor is there to hide them. Above it, nothing is.
    assert covered(storey(z=0.0, down=[stair])).intersection(OUTLINE).area < 0.01
    above = covered(storey(z=2.0, down=[stair]))
    assert above.intersection(OUTLINE).area > 5 and above.intersection(stair.shape).area < 0.01


def test_the_ground_never_hides_a_tunnel():
    stair, tunnel = flight(box=[(38, 12), (38, 10), (44, 10), (44, 12)], low=-4.0, high=0.0), box(40, 13, 60, 17)
    assert covered(storey(down=[stair])).intersection(tunnel).area > 1
    assert covered(storey(down=[stair]), seen=tunnel).intersection(tunnel).area < 0.01


def test_a_bridge_lies_just_under_the_floors_it_joins():
    both = box(0, 0, 40, 40).union(box(60, 0, 100, 40))
    mesh, (_, index) = Mesh(), scene.look_table(LOOKS)
    scene_inside.add_connection(mesh, "bridge", [LineString([(38, 20), (62, 20)])], [3.0], 4.0, both, LOOKS, index, {})
    deck = triangles(mesh, lambda position, *_: 3.9 < position[2] < 4)
    assert deck.bounds == pytest.approx((39.4, 18.5, 60.6, 21.5), abs=0.01)


def test_the_sides_of_a_tunnel_reach_the_walls_whatever_angle_they_are_at():
    slanted = Polygon([(0, 0), (38, 0), (44, 40), (0, 40)])
    both = slanted.union(box(60, 0, 100, 40))
    _, sides = scene_inside.connected([LineString([(41, 20), (60, 20)])], [3.0], both)
    pieces = scene_inside.polygons(sides)
    assert len(pieces) == 2 and all(p.distance(slanted) < 0.01 and p.distance(box(60, 0, 100, 40)) < 0.01 for p in pieces)
    assert sides.intersection(both).area < 0.01


def test_a_side_that_runs_past_the_corner_of_a_building_stops_there():
    building = box(0, 0, 40, 21)  # the bridge's left side is beyond its corner
    _, sides = scene_inside.connected([LineString([(40, 20), (60, 20)])], [3.0], building)
    assert sides.bounds[0] == pytest.approx(40, abs=0.1)


def test_where_tunnels_meet_they_are_one():
    buildings = box(0, 0, 10, 40).union(box(50, 0, 60, 40)).union(box(20, -20, 40, 0))
    lines = [LineString([(10, 20), (30, 20), (50, 20)]), LineString([(30, 20), (30, 0)])]
    deck, sides = scene_inside.connected(lines, [2.0, 1.6], buildings)
    assert deck.geom_type == "Polygon" and deck.contains(Point(30, 19.2))
    assert deck.intersection(sides).area < 0.01  # no side stands across the junction
    assert len(scene_inside.polygons(sides)) == 3  # along the top, and around each corner below


def test_an_opening_stops_where_the_hall_behind_the_wall_begins():
    outline, hall = box(0, 0, 40, 40), box(2, 10, 39.5, 30)
    deep = lambda **halls: scene_inside.opening(outline, Point(40, 20), 3.0, **halls).intersection(outline).area / 3.0
    assert deep() == pytest.approx(scene_inside.OPENING_DEPTH)
    assert 0.5 < deep(halls=hall) < 0.8
    assert deep(halls=box(2, 10, 39.5, 19)) == pytest.approx(scene_inside.OPENING_DEPTH)  # it isn't behind enough of it


def test_no_nib_of_wall_is_left_where_a_hall_and_an_opening_nearly_line_up():
    hall, end = box(2, 18.2, 39, 21.4), Point(40, 20)
    outline = box(0, 0, 40, 40)
    one = storey(traced=True, halls=[hall], lanes=[LineString([(3, 20), (40, 20)])], openings=[scene_inside.opening(outline, end, 3.0, hall)])
    walls = outline.difference(scene_inside.cut_open(one).walk).intersection(box(30, 10, 40, 30))
    corners = sum(len(p.exterior.coords) - 1 for p in scene_inside.polygons(walls.simplify(0.02)))
    assert corners <= 12


def test_a_stair_along_a_line_climbs_all_the_way_around():
    line = [(10, 10), (16, 10), (16, 16)]
    stair = flight(box=[(10, 9), (17, 9), (17, 16), (10, 16)], along=line, width=2.0)
    steps = stair.steps()
    assert [top for _, top in steps] == sorted(top for _, top in steps)
    assert steps[0][0].distance(Point(10, 10)) < 0.01 and steps[-1][0].distance(Point(16, 16)) < 0.01
    assert stair.end(False).centroid.distance(Point(10, 10)) < 0.01 and stair.end(True).centroid.distance(Point(16, 16)) < 0.01


def test_a_stair_that_looks_different_from_above_stops_at_its_landing_below():
    tops = lambda up: max(position[2] for position, *_ in stairs_mesh(flight(turns=True), up).vertices)
    assert tops(up=True) == pytest.approx(2.0) and tops(up=False) > 3.4


def stairs_mesh(stair, up):
    mesh = Mesh()
    scene_inside.add_stair(mesh, stair, 0, LOOKS, up=up)
    return mesh


def test_no_wall_stands_on_the_floor_of_a_bridge_that_comes_in_at_a_slant():
    outline, end = box(0, 0, 40, 40), Point(40, 20)
    slant = LineString([(50, 30), end, (35, 15)])
    mouth = scene_inside.mouth(outline, slant, 3.6, end)
    deck = slant.buffer(3.6 / 2 - 0.05, cap_style="flat")
    wall = outline.difference(outline.buffer(-scene_inside.OUTER_WALL))
    assert deck.intersection(wall).difference(mouth).area < 0.01
    assert mouth.difference(wall).area < 0.01  # it opens the wall, and is no floor of its own
    parts = {"lanes": [LineString([(5, 20), (40, 20)])], "openings": [scene_inside.opening(outline, end, 3.6)]}
    floor = lambda **more: floor_area(drawn(storey(**parts, **more))[0])
    corner = mouth.difference(scene_inside.carve(storey(**parts))).area
    assert corner > 0.1 and floor(mouths=[mouth]) == pytest.approx(floor() + corner, abs=0.05)


def test_a_cut_wall_top_covers_the_wall_under_it():
    """Where two buildings touch, the edge between top and face would show as a line of dots."""
    mesh, _ = drawn(storey(True, halls=HALLS))
    heights = {round(float(position[2]), 4) for position, normal, *_ in mesh.vertices if abs(normal[2]) < 64}
    tops = triangles(mesh, lambda position, *_: abs(position[2] - scene_inside.WALL) < 1e-6)
    assert max(heights) < scene_inside.WALL and tops.contains(box(0, 0, 40, 40).difference(unary_union(HALLS)).buffer(scene_inside.EAVE / 2, join_style="mitre"))


def test_the_app_marks_a_building_with_the_color_of_its_rooms():
    looks = {**LOOKS, "buildings": {"EIT": {"interior": "science"}, "SLC": {"interior": "university"}}}
    mesh = Mesh()
    scene_inside.add_storey(mesh, storey(halls=HALLS), {**looks, "buildings": {"AA": looks["buildings"]["EIT"]}}, {"floor:science": 0})
    assert rgb(scene_inside.mark("EIT", looks)) in {tuple(color[:3]) for _, normal, color, *_ in mesh.vertices if normal[2] > 0}
    assert scene_inside.mark("SLC", looks) is None and scene_inside.mark("ZZ", looks) is None
