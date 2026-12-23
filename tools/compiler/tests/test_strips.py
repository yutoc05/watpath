import math

import pytest
import strips
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

CORNER = [(0, 0), (6, 0), (6, 6)]


def test_a_line_around_a_corner_has_a_landing_there():
    up, on = strips.flights(CORNER, 2.0)
    assert up[-1] == pytest.approx((5, 0)) and on[0] == pytest.approx((6, 1))
    steps = strips.cells(CORNER, 2.0, 12)
    landing = max(steps, key=lambda step: step.area)
    assert landing.area == pytest.approx(4) and landing.centroid.distance(Point(6, 0)) < 0.01
    assert sum(step.area for step in steps) == pytest.approx(24)


def test_steps_follow_the_line_from_its_foot():
    steps = strips.cells(CORNER, 2.0, 12)
    assert steps[0].centroid.x < 1 and steps[-1].centroid.y > 5
    # Each goes near left, near right, far right, far left.
    (left, right, far_right, far_left) = steps[0].exterior.coords[:4]
    assert left == pytest.approx((0, 1)) and right == pytest.approx((0, -1)) and far_right[0] == far_left[0] > 0
    assert strips.ends(CORNER, 2.0) == (((0, 1), (0, -1)), ((5, 6), (7, 6)))


def test_a_curve_is_one_flight():
    curve = [(4 * math.cos(a / 10), 4 * math.sin(a / 10)) for a in range(0, 30)]
    assert len(strips.flights(curve, 1.5)) == 1
    steps = strips.cells(curve, 1.5, 16)
    assert len(steps) == 16 and all(step.is_valid for step in steps)


def test_what_a_spiral_goes_around_is_covered_too():
    spiral = [(3 * math.cos(a / 10), 3 * math.sin(a / 10)) for a in range(0, 66)]
    covered = strips.outline(spiral, 1.5)
    assert covered.contains(Point(0, 0)) and not covered.interiors
    assert covered.area == pytest.approx(Polygon(Point(0, 0).buffer(3.75)).area, rel=0.05)
    assert unary_union(strips.cells(spiral, 1.5, 20)).difference(covered.buffer(0.05)).area < 0.1
