"""Which floors a stair joins, and how it climbs, from what each floor draws of it."""

import pytest

for needed in ("cv2", "pymupdf"):
    pytest.importorskip(needed, reason="needs tools/floor_plans/requirements.txt")

from shapely.geometry import LineString, Polygon, box
from stairs import Flight, Shown, by_hand, join, stairs_between


def flight(low=0.0, high=6.0, left=0.0, right=1.5, ends=(1.0, 0.0), **more):
    """A drawing of a stair that climbs east, 6 m long. `ends` is how much hall is past each end."""
    return Flight(0.0, low, high, left, right, ends, **more)


def turning(**more):
    """One that turns back on itself: twice as wide, and only stepped onto from the west."""
    return flight(**{"right": 3.0, **more})


def covers(stair, *bounds):
    return Polygon(stair.box).symmetric_difference(box(*bounds)).area < 0.01


def nowhere(floor, box):
    return 0.0


def test_a_stair_stepped_onto_at_opposite_ends_runs_straight():
    stair = join(("1", flight(ends=(1, 0))), ("2", flight(ends=(0, 1))))
    assert (stair.lower, stair.upper, stair.turns) == ("1", "2", False)
    path = stair.stair().path
    assert [round(x, 1) for x, _, _ in path] == [-0.4, 0, 6, 6.4]
    assert [up for *_, up in path] == [0, 0, 1, 1]


def test_a_stair_stepped_onto_at_one_end_turns_back():
    stair = join(("1", flight(right=3, ends=(0, 1))), ("2", flight(right=3, ends=(0, 1))))
    assert stair.turns
    path = stair.stair().path
    first, *_, last = path
    # In and out at the same end, one flight up and the other back, with a landing halfway.
    assert first[0] == pytest.approx(last[0]) and abs(first[1] - last[1]) == pytest.approx(1.5)
    assert max(path, key=lambda p: -p[0])[2] == 0.5


def test_drawings_in_different_places_are_different_stairs():
    assert join(("1", flight()), ("2", flight(left=10, right=11.5))) is None
    found = stairs_between([("1", [flight()]), ("2", [flight(ends=(0, 1)), flight(left=10, right=11.5)]), ("3", [flight(left=10, right=11.5, ends=(0, 1))])])
    assert [(s.lower, s.upper) for s in found] == [("1", "2"), ("2", "3")]


def test_a_stair_fills_its_stairwell():
    # Treads are drawn short of the walls beside them, and not at all on the landing.
    walls = {"walls": (9, 1.4, 0.2, 0.3)}
    [turned] = stairs_between([("1", [turning(**walls)]), ("2", [turning(**walls)])])
    assert turned.turns and covers(turned, 0, -0.2, 7.4, 3.3)
    # One that runs straight has no landing to reach the wall with.
    [straight] = stairs_between([("1", [flight(**walls)]), ("2", [flight(ends=(0, 1), **walls)])])
    assert not straight.turns and covers(straight, 0, -0.2, 6, 1.8)


def test_stairs_over_each_other_share_one_stairwell():
    walls = {"walls": (9, 1.4, 0.2, 0.2)}
    half = turning(right=1.5, walls=(9, 1.4, 0.2, 9))  # the top floor only draws the flight down
    lower, upper = stairs_between([("1", [turning(**walls)]), ("2", [turning(**walls)]), ("3", [half])])
    assert (lower.lower, upper.lower) == ("1", "2")
    assert upper.turns and lower.box == upper.box and covers(upper, 0, -0.2, 7.4, 3.2)


def test_stairs_keep_apart_where_their_floors_draw_the_stairwell_in_different_places():
    shifted = [turning(left=0.2, right=3.2), turning(left=0.2, right=3.2)]
    across = {"1": LineString([(0, 3.1), (6, 3.1)]), "4": LineString([(0, 0.1), (6, 0.1)])}
    walls = lambda floor, shape: shape.intersection(across[floor]).length if floor in across else 0.0
    floors = [("1", [turning()]), ("2", [turning()]), ("3", shifted[:1]), ("4", shifted[1:])]
    together, apart = stairs_between(floors, nowhere), stairs_between(floors, walls)
    assert len({stair.box for stair in together}) == 1
    assert covers(apart[0], 0, 0, 6.9, 3) and covers(apart[2], 0, 0.2, 6.9, 3.2)


FOOT_WEST = ((0.0, 3.0), (0.0, 0.0), (6.0, 0.0), (6.0, 3.0))


def test_a_stair_entered_by_hand_replaces_the_one_found_there():
    floors = [("1", [flight(), flight(left=10, right=11.5)]), ("2", [flight(ends=(0, 1)), flight(left=10, right=11.5, ends=(0, 1))])]
    known = by_hand("1", "2", Shown(FOOT_WEST, True))
    found = stairs_between(floors, nowhere, [known])
    assert found[0] is known and len(found) == 2 and covers(found[1], 0, 10, 6, 11.5)
    [other] = stairs_between(floors, nowhere, none=[("1", box(-1, -1, 7, 2))])
    assert covers(other, 0, 10, 6, 11.5)


def test_a_stair_may_look_different_from_the_floor_above():
    # It's stepped onto from the west, turns, and comes out to the north.
    above = Shown(((3.0, 6.0), (6.0, 6.0), (6.0, 0.0), (3.0, 0.0)))
    stair = by_hand("1", "2", Shown(FOOT_WEST, True), above)
    assert stair.box_on("1") == FOOT_WEST and stair.box_on("2") == above.box
    ups = [up for *_, up in stair.path]
    assert ups == sorted(ups) and (ups[0], ups[-1]) == (0, 1)
    (x0, y0, _), (x1, y1, _) = stair.path[0], stair.path[-1]
    assert x0 < 0 and 0 < y0 < 1.5 and 3 < x1 < 6 and y1 < 0


def test_a_stair_can_follow_a_line_around_a_corner():
    line = ((0.0, 0.0), (6.0, 0.0), (6.0, 6.0))
    stair = by_hand("1", "2", Shown(tuple(box(0, -1, 7, 6).exterior.coords)[:-1], False, line, 2.0))
    assert stair.path[0] == pytest.approx((-0.4, 0, 0)) and stair.path[-1] == pytest.approx((6, 6.4, 1))
    assert (6, 0, 0.5) in [tuple(round(v, 3) for v in p) for p in stair.path]
    # The floor before it is off its foot below, and off its head above.
    assert stair.before("1", 1).bounds == pytest.approx((-1, -1, 0, 1)) and stair.before("2", 1).bounds == pytest.approx((5, 6, 7, 7))


def test_the_floor_before_a_stair_is_where_people_step_onto_it():
    turned, straight = by_hand("1", "2", Shown(FOOT_WEST, True)), by_hand("1", "2", Shown(FOOT_WEST))
    assert turned.before("1", 1).bounds == turned.before("2", 1).bounds == pytest.approx((-1, 0, 0, 3))
    assert straight.before("2", 1).bounds == pytest.approx((6, 0, 7, 3))
    assert straight.before("2", 1, inset=0.5).bounds == pytest.approx((6, 0.5, 7, 2.5))
