"""What's open on a traced floor, on made-up halls."""

import open_floor
import pytest
from scene_inside import Storey
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

HALL = box(5, 15, 35, 20)
ALONG = LineString([(6, 17.5), (34, 17.5)])


def storey(outline=box(0, 0, 40, 40), **parts):
    one = Storey("AA", 0, 0.0, outline, True, **{"halls": [HALL], "lanes": [ALONG], **parts})
    one.free = open_floor.gathered(one)
    return one


def test_a_door_in_the_wall_of_a_hall_opens_into_it():
    way = open_floor.way_in(Point(20, 40), storey(halls=[box(5, 35, 35, 39)], lanes=[LineString([(6, 37), (34, 37)])]))
    assert Point(way.points[-1]).distance(Point(20, 40)) < 0.7 and way.points[0][1] == pytest.approx(37, abs=0.01)
    assert way.passage.contains(Point(20, 39.5))


def test_a_door_with_no_hall_behind_it_gets_a_way_square_to_the_walls():
    one = storey()
    way = open_floor.way_in(Point(20, 0), storey(halls=[box(5, 6, 35, 12)], lanes=[LineString([(6, 9), (34, 9)])]))
    line = LineString(way.points)
    assert way.passage.area == pytest.approx(open_floor.DOOR_WIDTH * 6.3, rel=0.05)
    assert all(abs(a[0] - b[0]) < 0.05 or abs(a[1] - b[1]) < 0.05 for a, b in zip(line.coords, line.coords[1:]))
    # Too far from any hall, only rooms lead to it.
    assert open_floor.way_in(Point(20, 0), one) is None


def test_a_door_mapped_at_a_corner_moves_along_its_wall():
    way = open_floor.way_in(Point(0.2, 0), storey(halls=[box(1, 1, 30, 6)], lanes=[LineString([(2, 3), (29, 3)])]))
    door = Point(way.points[-1])
    assert 0.5 < door.distance(Point(0.2, 0)) < open_floor.SLID + 0.7


def test_the_way_to_a_door_goes_around_corners_and_never_through_a_wall():
    halls = [HALL, box(30, 20, 35, 38)]
    one = storey(halls=halls)
    way = LineString(open_floor.way_in(Point(32, 40), one).points)
    assert way.intersection(box(5, 21, 29, 38)).is_empty and way.length < 26
    assert way.difference(unary_union([one.free, box(30, 37, 35, 41)])).length < 0.05


def test_the_shortest_way_is_shortest():
    room = box(0, 0, 20, 20).difference(box(5, 0, 15, 15))
    way = LineString(open_floor.shortest((2.0, 1.0), room, LineString([(18, 0), (18, 14)])))
    # Up, over the block in the middle, and down to the line.
    assert way.length == pytest.approx(LineString([(2, 1), (5, 15), (15, 15), (18, 14)]).length, abs=0.1)
    assert open_floor.shortest((2.0, 1.0), box(0, 0, 4, 20), LineString([(18, 0), (18, 14)])) is None


def test_no_wall_is_drawn_over_an_opening_to_make_it_plainer():
    # Without the opening, the bit of hall it's in would be a nook, and go.
    nook = box(20, 20, 23, 25)
    assert not storey(halls=[HALL, nook]).free.contains(Point(21.5, 23))
    assert storey(voids=[nook]).free.contains(Point(21.5, 23))


def test_two_buildings_share_one_plain_wall():
    # Where they meet, the second is notched and the first sticks out into it.
    bump = box(40, 10, 40.8, 14)
    walls = {"AA": unary_union([box(0, 0, 40, 40), bump]), "BB": box(40, 0, 80, 40).difference(bump)}
    storeys = {code: {"1": Storey(code, 0, 0.0, wall, True, halls=[wall.centroid.buffer(5)])} for code, wall in walls.items()}
    open_floor.share_plain_walls(walls, storeys, set(), [])
    assert walls["AA"].symmetric_difference(box(0, 0, 40, 40)).area < 0.1
    assert walls["AA"].union(walls["BB"]).area == pytest.approx(3200, abs=0.5)
    assert storeys["BB"]["1"].outline.symmetric_difference(walls["BB"]).area < 0.1
