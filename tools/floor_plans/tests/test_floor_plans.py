"""The tool on a made-up floor plan, since the real ones aren't in git."""

import math
from dataclasses import replace

import pytest

for needed in ("cv2", "networkx", "pymupdf", "skimage"):
    pytest.importorskip(needed, reason="needs tools/floor_plans/requirements.txt")

import numpy as np
import pymupdf
from halls import MOST_TURNING, Choice, Traced, read, runs, shape, turning
from network import network, straight_in, untie, weld
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from sheet import METERS_PER_POINT, Sheet, fit, layer_kind
from spaces import split
from stack import stack, wall_points
from stairs import Flight, join, stairs_between
from storeys import storey
from tidy import PIXELS_PER_METER, clean, wall_directions
from walls import outline

SCALE = 200
TURN = 27  # degrees the building is turned from the sheet
SHELL = [(0, 0), (40, 0), (40, 20), (12, 20), (12, 30), (0, 30)]  # an L, so only one way round fits
HALL = box(0, 9, 40, 12)
STAIRS = box(1, 13, 4.6, 14.5)


def on_map(shape):
    return translate(rotate(shape, TURN, origin=(0, 0)), 500, -300)


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    """A hall across an L-shaped building, a room on each side of it with a door that swings
    into the hall, and a flight of stairs on a stair layer. Drawn in meters, y up."""
    document = pymupdf.open()
    page = document.new_page(width=700, height=560)
    layers = {name: document.add_ocg(name) for name in ("A-WALL", "A-DOOR", "A-STAIR", "ROOM-NUMBERS")}
    at = lambda x, y: pymupdf.Point(60 + x / (SCALE * METERS_PER_POINT), 500 - y / (SCALE * METERS_PER_POINT))

    def draw(layer, *lines):
        for a, b in lines:
            page.draw_line(at(*a), at(*b), width=0.5, oc=layers[layer])

    draw("A-WALL", *zip(SHELL, SHELL[1:] + SHELL[:1]))
    draw(
        "A-WALL",
        ((0, 9), (20, 9)),
        ((21, 9), (40, 9)),
        ((20, 0), (20, 9)),
        ((12, 12), (30, 12)),
        ((31, 12), (40, 12)),
        ((12, 12), (12, 20)),
    )
    draw("A-WALL", ((0, 17), (12, 17)))
    for x, y, up in ((20, 9, 1), (30, 12, -1)):
        swing = [(x + math.cos(math.radians(a)), y + up * math.sin(math.radians(a))) for a in range(0, 91, 10)]
        draw("A-DOOR", ((x, y), (x, y + up)), *zip(swing, swing[1:]))
    x0, y0, x1, y1 = STAIRS.bounds
    draw(
        "A-STAIR",
        *(((x, y0), (x, y1)) for x in np.arange(x0, x1 + 0.01, 0.3)),
        ((x0, y0), (x1, y0)),
        ((x0, y1), (x1, y1)),
    )
    draw("ROOM-NUMBERS", ((5, 3), (15, 3)), ((5, 9), (5, 12)))
    path = tmp_path_factory.mktemp("plan") / "plan.pdf"
    document.save(path)
    return Sheet(path)


@pytest.fixture(scope="module")
def spaces(plan):
    building = on_map(Polygon(SHELL))
    return split(plan, fit(plan, building), building)


def trace(spaces, choice):
    """The floor as if every flight drawn on it turned out to be a stair."""
    found = read(spaces, choice)
    return shape(spaces, choice, found, [flight.box for flight in found.flights])


def picture_point(spaces, x, y):
    spot = on_map(Point(x, y))
    scaled = PIXELS_PER_METER * spaces.zoom
    return ((spot.x - spaces.origin[0]) * scaled, (spaces.origin[1] - spot.y) * scaled)


def test_a_sheet_is_laid_on_its_outline(plan):
    placed = fit(plan, on_map(Polygon(SHELL)))
    assert placed.scale == pytest.approx(SCALE, rel=0.01)
    assert placed.off < 0.3
    corner = placed([(60, 500)])[0]
    assert math.dist(corner, on_map(Point(0, 0)).coords[0]) < 0.4


def test_layers_with_nothing_to_walk_between_are_left_out(plan):
    assert {stroke.kind for stroke in plan.strokes} == {"wall", "door", "stair"}


def test_only_the_chosen_space_becomes_a_hall(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    halls = unary_union(traced.halls)
    # The hall opens into the stairs' end of the L, and nothing closes that off.
    expected = on_map(unary_union([HALL, box(0, 12, 12, 17)]))
    assert halls.symmetric_difference(expected).area < 0.08 * expected.area
    for room in ((10, 4), (30, 4), (25, 16), (6, 24)):
        assert not halls.contains(on_map(Point(room)))


def test_halls_have_straight_walls(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    assert sum(len(h.exterior.coords) for h in traced.halls) < 14
    assert min(abs(d - TURN) for d in spaces.directions) < 1


def test_a_flight_beside_a_hall_is_found(spaces):
    [flight] = read(spaces, Choice(at=[picture_point(spaces, 25, 10.5)])).flights
    assert flight.box.intersection(on_map(STAIRS)).area > 0.75 * STAIRS.area
    assert flight.box.area < 1.3 * STAIRS.area
    # It climbs across its treads, which here is along the building.
    assert abs((flight.heading - TURN + 90) % 180 - 90) < 3


def test_a_dropped_area_has_no_hall_or_stairs(spaces):
    corners = [picture_point(spaces, x, y) for x, y in ((-1, 12), (12, 12), (12, 18), (-1, 18))]
    choice = Choice(at=[picture_point(spaces, 25, 10.5)], drop=[corners])
    assert read(spaces, choice).flights == []
    assert unary_union(trace(spaces, choice).halls).intersection(on_map(box(0, 12.5, 12, 17))).area < 1


def test_lines_go_around_an_open_stairwell(spaces):
    well = [picture_point(spaces, x, y) for x, y in ((4, 9.8), (9, 9.8), (9, 14), (4, 14))]
    choice = {"at": [picture_point(spaces, 25, 10.5)]}
    walked = lambda **more: unary_union(trace(spaces, Choice(**choice, **more)).lines)
    inside = on_map(box(4.5, 10.3, 8.5, 13.5))
    assert walked().intersects(inside)
    assert not walked(around=[well]).intersects(inside)
    halls = unary_union(trace(spaces, Choice(**choice, around=[well])).halls)
    assert halls.contains(inside.centroid)  # still floor, only not walked across


def test_a_hall_off_another_sheet_is_taken_as_it_is(spaces):
    corners = [(41, 9), (50, 9), (50, 12), (41, 12)]
    traced = trace(spaces, Choice(extra=[[picture_point(spaces, x, y) for x, y in corners]]))
    assert unary_union(traced.halls).symmetric_difference(on_map(Polygon(corners))).area < 0.5


@pytest.mark.parametrize(
    ("layer", "kind"),
    [("A-WALL-FULL", "wall"), ("S-STRS", "stair"), ("S-STRS-ANNO", "other"), ("next-door|A-WALL", None)],
)
def test_layers_are_told_apart_by_name(layer, kind):
    assert layer_kind(layer) == kind


def test_a_choice_outside_the_building_is_an_error(spaces):
    with pytest.raises(ValueError, match="no space"):
        trace(spaces, Choice(at=[(3, 3)]))


def test_walking_lines_run_down_the_hall(spaces):
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)]))
    lines = unary_union(traced.lines)
    assert lines.length > 30
    assert lines.difference(unary_union(traced.halls).buffer(0.1)).length < 0.5
    assert lines.distance(on_map(Point(25, 10.5))) < 0.4


def test_doors_are_where_the_walls_have_gaps(spaces):
    doors = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)])).doors
    for x, y in ((20.5, 9), (30.5, 12)):
        spot = on_map(Point(x, y))
        assert any(door.distance(spot) < 0.4 and 0.6 < door.length < 1.6 for door in doors)
    assert all(on_map(Point(35, 9)).distance(door) > 2 for door in doors)


def test_a_storey_covers_what_its_outer_walls_go_around(spaces):
    building = on_map(Polygon(SHELL))
    assert unary_union(storey(spaces, building)).symmetric_difference(building).area < 1
    # The same drawing under a building mapped much bigger only fills its own part of it.
    bigger = on_map(box(0, 0, 40, 60))
    wide = replace(spaces, inside=np.ones_like(spaces.inside))
    drawn = unary_union(storey(wide, bigger))
    assert drawn.symmetric_difference(building).area < 0.1 * building.area
    assert unary_union(storey(wide, bigger, whole=True)).equals(bigger)


def test_a_floor_is_laid_over_the_one_below_it(plan):
    placed = fit(plan, on_map(Polygon(SHELL)))
    below = placed(wall_points(plan, 0.3 / (SCALE * METERS_PER_POINT)))
    # Told only the scale is off by half, it finds the same place again.
    again, agreement = stack(plan, below, replace(placed, scale=placed.scale * 2))
    assert agreement > 0.9
    assert again.scale == pytest.approx(placed.scale, rel=0.01)
    corners = np.array([(60, 500), (300, 400)])
    assert np.abs(again(corners) - placed(corners)).max() < 0.3


def flight(low=0.0, high=6.0, left=0.0, right=1.5, ends=(1.0, 0.0)):
    return Flight(0.0, low, high, left, right, ends)


def test_a_stair_stepped_onto_at_opposite_ends_runs_straight():
    stair = join(("1", flight(ends=(1, 0))), ("2", flight(ends=(0, 1))))
    assert (stair.lower, stair.upper, stair.turns) == ("1", "2", False)
    assert [round(x, 1) for x, _, _ in stair.path] == [-0.4, 0, 6, 6.4]
    assert [up for *_, up in stair.path] == [0, 0, 1, 1]


def test_a_stair_stepped_onto_at_one_end_turns_back():
    stair = join(("1", flight(right=3, ends=(0, 1))), ("2", flight(right=3, ends=(0, 1))))
    assert stair.turns
    first, *_, last = stair.path
    # In and out at the same end, one flight up and the other back, with a landing halfway.
    assert first[0] == pytest.approx(last[0]) and abs(first[1] - last[1]) == pytest.approx(1.5)
    assert max(stair.path, key=lambda p: -p[0])[2] == 0.5


def test_drawings_in_different_places_are_different_stairs():
    assert join(("1", flight()), ("2", flight(left=10, right=11.5))) is None
    found = stairs_between([("1", [flight()]), ("2", [flight(ends=(0, 1)), flight(left=10, right=11.5)]), ("3", [flight(left=10, right=11.5, ends=(0, 1))])])
    assert [(s.lower, s.upper) for s in found] == [("1", "2"), ("2", "3")]


def test_a_partition_is_read_as_its_straight_walls():
    mark = np.zeros((80, 160), bool)
    mark[10:14, 5:150] = True  # 12 m of wall along
    mark[10:70, 80:84] = True  # and 5 m across it
    mark[40:46, 20:26] = True  # lettering
    walls = runs(mark, [0.0])
    assert len(walls) == 2
    lengths = sorted(np.linalg.norm(corners[1] - corners[0]) / PIXELS_PER_METER for corners in walls)
    assert lengths == pytest.approx([60 / PIXELS_PER_METER, 145 / PIXELS_PER_METER], abs=0.5)


def test_doors_ajar_turn_more_than_a_curved_wall():
    around = np.linspace(0, math.pi, 12)
    curve = np.concatenate([np.stack([np.cos(around), np.sin(around)], 1) * r for r in (10, 9.7)])
    curve[12:] = curve[12:][::-1]
    zigzag = np.array([(x, x % 2) for x in range(14)] + [(x, x % 2 + 0.2) for x in range(13, -1, -1)], float)
    assert turning(curve) < MOST_TURNING < turning(zigzag)


def test_a_door_swing_is_filled_and_a_doorway_cut_off():
    mask = np.zeros((20 * 12, 30 * 12), np.uint8)
    mask[5 * 12 : 8 * 12, 24:-24] = 1  # a 3 m hall
    mask[8 * 12 : 9 * 12, 120:132] = 1  # a 1 m doorway off its side
    mask[5 * 12 : 6 * 12, 200:201] = 0  # an open door, drawn as a line
    cleaned = clean(mask, [0.0], np.ones_like(mask))
    assert cleaned[8 * 12 + 4, 125] == 0
    assert cleaned[5 * 12 + 4, 200] == 1


def test_small_jogs_in_a_wall_are_ironed_out():
    ragged = Polygon([(0, 0), (10, 0.1), (10, 0.3), (20, 0.2), (20, 3), (12, 3.1), (12, 2.9), (0, 3)])
    tidied = outline(ragged, [0.0])
    assert len(tidied.exterior.coords) == 5
    assert tidied.symmetric_difference(ragged).area < 5


def test_wall_directions_come_longest_first():
    walls = np.array([[(0, 0), (30, 0)], [(0, 0), (0, 20)], [(0, 0), (10 * math.cos(0.7), 10 * math.sin(0.7))]])
    first, second = wall_directions(walls)
    assert min(first, 90 - first) < 1
    assert second == pytest.approx(math.degrees(0.7), abs=1)


def test_lines_that_nearly_meet_share_a_vertex():
    welded = weld([[(0, 0), (10, 0)], [(5, 0.4), (5, 8)]], [[(10.3, 0.2), (30, 0)]])
    corridor, branch = welded
    assert branch[0] in corridor
    assert corridor[-1] == (10.3, 0.2)


def test_a_tiny_loop_is_drawn_into_a_point():
    lines = [[(0, 0), (10, 0)], [(10, 0), (11, 1)], [(11, 1), (10, 1.5)], [(10, 1.5), (10, 0)], [(11, 1), (20, 1)]]
    untied = untie(lines, [])
    assert len(untied) == 2
    assert untied[0][-1] == untied[1][0] == pytest.approx((10.333, 0.833), abs=0.01)
    assert untie(lines, [[(10.0001, 0), (10, -30)]])[0][-1] == (10, 0)  # a bridge's end doesn't move
    square = [[(0, 0), (5, 0), (5, 5), (0, 5), (0, 0)]]
    assert untie(square, []) == square


def test_a_bridge_that_ends_outside_the_wall_is_met_straight_through_it():
    line = straight_in([(10.5, 5), (8, 9)], box(0, 0, 10, 10))
    assert line[0] == (10.5, 5)
    assert line[1] == pytest.approx((9.6, 5))


OUTLINES = {"AA": box(0, 0, 40, 20), "BB": box(60, 0, 100, 20), "CC": box(100.2, 0, 140, 20)}


def joined(floors, bridges=(), mapped=(), links=(), stairs=(), ways=()):
    """Each floor's lines as one shape, by "AA 1", and the notes."""
    level = lambda name: tuple(name.split())
    ends = lambda joint: {**joint, "ends": tuple(level(end) for end in joint["ends"])}
    lines, notes = network(
        {level(name): floor for name, floor in floors.items()}, OUTLINES, [LineString(m) for m in mapped],
        [ends(b) for b in bridges], [{"ends": (level(a), level(b))} for a, b in links], [ends(s) for s in stairs],
        {level(name): own for name, own in dict(ways).items()},
    )
    return {" ".join(name): unary_union([LineString(line) for line in own]) for name, own in lines.items()}, notes


def hall(x0, x1, y=10.0):
    return Traced([box(x0, y - 1.5, x1, y + 1.5)], [LineString([(x0 + 1, y), (x1 - 1, y)])])


def test_halls_reach_the_bridge_between_them():
    bridge = {"points": [(40, 10), (60, 10)], "ends": ("AA 2", "BB 1"), "name": "bridge"}
    walked, notes = joined({"AA 1": hall(0, 40), "AA 2": hall(0, 40), "BB 1": hall(60, 100)}, [bridge])
    assert walked["AA 2"].distance(Point(40, 10)) < 0.01 and walked["BB 1"].distance(Point(60, 10)) < 0.01
    # The floor it doesn't leave from isn't drawn out to it.
    assert walked["AA 1"].distance(Point(40, 10)) > 0.5
    assert notes == []


def test_halls_reach_the_stairs_on_both_floors():
    stair = {"points": [(20, 12), (26, 12)], "ends": ("AA 1", "AA 2"), "name": "the stairs", "box": box(20.4, 11.2, 25.6, 12.8)}
    walked, notes = joined({"AA 1": hall(0, 40), "AA 2": hall(0, 40)}, stairs=[stair])
    assert walked["AA 1"].distance(Point(20, 12)) < 0.01 and walked["AA 2"].distance(Point(26, 12)) < 0.01
    assert notes == []


def test_linked_floors_meet_where_the_mapped_corridor_goes_through():
    floors = {"BB 1": hall(60, 100), "CC 1": hall(100.2, 140), "CC 2": hall(100.2, 140)}
    walked, notes = joined(floors, mapped=[[(80, 10), (120, 10)]], links=[("BB 1", "CC 1")])
    assert notes == []
    assert walked["BB 1"].distance(walked["CC 1"]) < 0.01
    assert walked["BB 1"].distance(walked["CC 2"]) > 0.5


def test_a_marked_way_joins_two_buildings():
    halls = {"BB 1": hall(60, 100), "CC 1": hall(100.2, 140, y=16)}
    walked, _ = joined(halls, links=[("BB 1", "CC 1")], ways={"BB 1": [[(98, 12), (103, 14)]]})
    assert walked["BB 1"].distance(walked["CC 1"]) < 0.01
    assert walked["BB 1"].distance(Point(63, 10)) < 0.1 and walked["CC 1"].distance(Point(137, 16)) < 0.1


def test_a_marked_way_joins_halls_of_one_floor():
    apart = Traced([box(0, 8, 14, 11), box(26, 8, 40, 11)], [LineString([(1, 9.5), (13, 9.5)]), LineString([(27, 9.5), (39, 9.5)])])
    assert any("left out" in note for note in joined({"AA 1": apart})[1])
    walked, notes = joined({"AA 1": apart}, ways={"AA 1": [[(14, 12), (26, 12)]]})
    assert notes == [] and walked["AA 1"].distance(Point(20, 12)) < 0.01


def test_a_hall_nothing_leads_to_is_left_out_and_reported():
    lost = Traced([box(0, 8, 25, 11), box(36, 0, 39, 5)], [LineString([(1, 9.5), (24, 9.5)]), LineString([(37.5, 0.5), (37.5, 4.5)])])
    walked, notes = joined({"AA 1": lost})
    assert walked["AA 1"].distance(Point(37.5, 2)) > 5
    assert len(notes) == 1 and notes[0].startswith("AA 1: left out 4 m")
