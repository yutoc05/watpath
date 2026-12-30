"""A floor's walking lines, made plainer without coming apart."""

import plainer
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

FLOOR = unary_union([box(0, 0, 40, 6), box(18, 0, 22, 30)])


def plain(lines, held=(), doors=(), floor=FLOOR):
    return plainer.plainer([list(map(tuple, line)) for line in lines], floor, set(held), list(doors))


def test_a_stub_goes_unless_theres_a_door_at_it():
    lines = [[(2, 3), (10, 3)], [(10, 3), (38, 3)], [(10, 3), (10, 5.5)]]
    held = [(2, 3), (38, 3)]
    assert plain(lines, held) == [[(2, 3), (38, 3)]]
    assert len(plain(lines, held, doors=[Point(10, 7)])) == 3
    assert len(plain(lines, [*held, (10, 5.5)])) == 3


def test_two_places_to_meet_that_are_nearly_one_become_one():
    held = [(2, 3), (38, 3), (20, 29)]
    lines = [[(2, 3), (19.5, 3)], [(19.5, 3), (20.5, 3)], [(20.5, 3), (38, 3)], [(20.5, 3), (20, 29)], [(19.5, 3), (19.5, 1), (30, 1), (30, 3)], [(30, 3), (38, 3)]]
    found = plain(lines, held)
    ends = {end for line in found for end in (line[0], line[-1])}
    assert set(held) <= ends and len(ends) == 4


def test_the_other_way_around_open_floor_goes_and_around_a_block_stays():
    held = [(2, 1.2), (38, 1.2)]
    lines = [[(2, 1.2), (10, 1.2)], [(10, 1.2), (30, 1.2)], [(10, 1.2), (12, 10), (28, 10), (30, 1.2)], [(30, 1.2), (38, 1.2)]]
    room = box(0, 0, 40, 12)
    assert plain(lines[:2] + [[(10, 1.2), (12, 4), (28, 4), (30, 1.2)]] + lines[3:], held, floor=room) == [[(2, 1.2), (38, 1.2)]]
    assert len(plain(lines, held, floor=room.difference(box(14, 3, 26, 8)))) == 4


def test_a_dead_end_stops_short_of_the_wall():
    [line] = plain([[(2, 3), (39.9, 3)]], held=[(2, 3)])
    assert line[0] == (2, 3) and 1 <= 40 - line[-1][0] < 4


def test_lines_stay_joined():
    lines = [[(2, 3), (20, 3.4)], [(20, 3.4), (38, 3)], [(20, 3.4), (20.6, 15), (20, 28)]]
    held = [(2, 3), (38, 3), (20, 28)]
    found = plain(lines, held)
    assert unary_union([LineString(line) for line in found]).buffer(0.01).geom_type == "Polygon"
    assert len(found) == 3 and all(len(line) == 2 for line in found)
