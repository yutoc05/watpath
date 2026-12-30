"""Walls made plain, and walking lines made straight."""

import pytest
import smooth
from arms import grown
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union
from straight import straighter

HALL = box(0, 0, 30, 10)
NOTHING = Polygon()


def corners(shape):
    return len(shape.simplify(0.01).exterior.coords) - 1


@pytest.mark.parametrize("ragged", [
    HALL.union(box(10, 10, 11, 11.5)),  # a nook
    HALL.difference(box(10, 0, 10.4, 2)),  # a stub of wall
    HALL.union(box(20, 10, 30, 10.6)),  # a small step
    HALL.difference(box(14, 4, 15, 5)),  # a column
    HALL.difference(unary_union([box(x, 9.5, x + 0.5, 10) for x in range(2, 28, 4)])),  # a row of jambs
])
def test_small_things_in_a_wall_go(ragged):
    plain = smooth.plain(ragged, NOTHING, NOTHING)
    assert corners(plain) == 4 and not plain.interiors
    assert plain.symmetric_difference(HALL).area < 7


def test_the_shape_of_a_place_stays():
    bend = unary_union([HALL, box(20, 0, 30, 40)])
    assert smooth.plain(bend, NOTHING, NOTHING).symmetric_difference(bend).area < 0.1
    around = HALL.buffer(10, join_style="mitre").difference(HALL)
    assert smooth.plain(around, NOTHING, NOTHING).symmetric_difference(around).area < 0.1


def test_what_people_need_stays_open_and_what_is_shut_stays_shut():
    nook, stub = box(10, 10, 11, 11.5), box(20, 0, 20.4, 2)
    ragged = HALL.union(nook).difference(stub)
    plain = smooth.plain(ragged, [nook], [stub])
    assert plain.contains(nook.buffer(-0.02)) and plain.intersection(stub).area < 0.02


def test_two_spaces_never_run_together():
    both = unary_union([HALL.union(box(10, 10, 12, 10.7)), box(0, 11, 30, 20)])
    plain = smooth.plain(both, NOTHING, NOTHING)
    assert len(plain.geoms) == 2 and plain.geoms[0].distance(plain.geoms[1]) > 0.25


def test_a_thin_ring_keeps_its_hole_when_it_grows():
    """GEOS filled it in, which laid a white sheet over the halls of a whole floor."""
    ring = box(0, 0, 40, 40).difference(box(0.3, 0.3, 39.7, 39.7))
    assert grown(ring, 0.02).area == pytest.approx(ring.area + 0.02 * ring.length, rel=0.02)


def test_a_line_wobbles_no_more_than_its_floor_makes_it():
    wobbly = [(1, 5), (8, 5.6), (15, 4.5), (22, 5.4), (29, 5)]
    assert straighter(wobbly, HALL) == [(1, 5), (29, 5)]
    bend = unary_union([HALL, box(20, 0, 30, 40)])
    around = straighter([(1, 5), (12, 5.3), (25, 5), (25.4, 20), (25, 39)], bend)
    assert around[0] == (1, 5) and around[-1] == (25, 39) and len(around) == 3
    assert LineString(around).difference(bend).length == 0


def test_a_line_stays_on_its_own_side_of_a_block():
    """The hall behind it is another hall, with doors of its own."""
    ring = box(0, 0, 30, 20).difference(box(5, 5, 25, 15))
    behind = [(2, 2), (2, 18), (28, 18), (28, 2)]
    assert straighter(behind, ring) == behind
    assert straighter(behind, box(0, 0, 30, 20)) == [(2, 2), (28, 2)]
    # Around a column or a stair, either side will do.
    assert straighter([(2, 10), (15, 16), (28, 10)], box(0, 0, 30, 20).difference(box(13, 11, 17, 14))) == [(2, 10), (28, 10)]
