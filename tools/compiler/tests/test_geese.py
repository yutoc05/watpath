import math

import numpy as np
import pytest
from scene_buildings import PARAPET_HEIGHT, Block
from scene_geese import ROOM, STANCE, corners, perches, roomy
from shapely.geometry import Point, Polygon, box

CAMPUS = np.array([200.0, 0.0])


def block(shape, top, **extra):
    return Block(shape, 0.0, top, "brick", (1, 1, 1), (1, 1, 1), **extra)


def test_corners_point_out_of_the_building():
    found = corners(box(0, 0, 20, 10))
    assert len(found) == 4
    for corner, ahead, back in found:
        assert math.hypot(*ahead) == pytest.approx(1)
        assert (corner - np.array([10, 5])) @ ahead > 0
        assert box(0, 0, 20, 10).contains(Point(corner - ahead * back))


def test_a_goose_on_a_corner_has_a_foot_on_each_side_of_the_parapet():
    corner, ahead, back = corners(box(0, 0, 20, 10))[0]
    curb = box(0, 0, 20, 10).difference(box(0.5, 0.5, 19.5, 9.5))
    across = np.array([-ahead[1], ahead[0]])
    for side in (-1, 1):
        assert curb.distance(Point(corner - ahead * back + across * side * STANCE)) < 0.01


def test_only_real_corners_count():
    """Not the one that points inward, nor the ones at the ends of a wall that's too short."""
    assert len(corners(Polygon([(0, 0), (30, 0), (30, 10), (10, 10), (10, 30), (0, 30)]))) == 5
    assert len(corners(Polygon([(0, 0), (30, 0), (30, 20), (12, 20), (12, 22), (0, 22)]))) == 4


def test_it_stands_on_the_parapet_and_looks_toward_campus():
    found = perches([[block(box(0, -10, 40, 10), 15.0)]], [], CAMPUS)
    assert len(found) == 2
    for x, _, z, heading in found:
        assert x > 38 and z == 15 + PARAPET_HEIGHT and abs(heading) == pytest.approx(math.pi / 4, abs=0.01)


def test_nothing_stands_in_its_way():
    tower = block(box(45, -40, 60, 40), 30.0)
    assert perches([[block(box(0, -10, 40, 10), 15.0)]], [tower], CAMPUS) == []
    # Something lower is part of the view.
    assert len(perches([[block(box(0, -10, 40, 10), 15.0)]], [block(box(50, -40, 60, 40), 6.0)], CAMPUS)) == 2


def test_it_is_at_the_edge_of_a_building():
    """Not on something small on top of one, nor on one that's hardly there."""
    house = block(box(0, -10, 40, 10), 15.0)
    assert all(z == 15 + PARAPET_HEIGHT for _, _, z, _ in perches([[house, block(box(10, -5, 20, 5), 17.0)]], [], CAMPUS))
    assert perches([[block(box(0, -10, 40, 10), 4.0)]], [], CAMPUS) == []


def test_every_place_on_a_lawn_has_the_room_it_says():
    lawn = box(0, 0, 100, 60).difference(box(40, 20, 60, 40))
    found = roomy(lawn, 26, 1)
    assert len(found) >= 8
    for x, y, room in found:
        assert ROOM[0] <= room <= ROOM[1] and lawn.contains(Point(x, y).buffer(room - 0.02))
    assert found == roomy(lawn, 26, 1), "the same every time it's compiled"


def test_a_strip_too_narrow_for_a_goose_has_none():
    assert roomy(box(0, 0, 100, 4), 26, 1) == []
