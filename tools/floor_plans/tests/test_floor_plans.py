"""The tool on a made-up floor plan, since the real ones aren't in git."""

import math

import pytest

for needed in ("cv2", "networkx", "pymupdf", "skimage"):
    pytest.importorskip(needed, reason="needs tools/floor_plans/requirements.txt")

import numpy as np
import pymupdf
from halls import Choice, Traced, trace
from network import network, straight_in, untie, weld
from shapely import line_merge
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from sheet import METERS_PER_POINT, Sheet, fit, layer_kind
from spaces import split
from tidy import PIXELS_PER_METER, clean, outline, wall_directions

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
    (flight,) = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)])).stairs
    assert flight.intersection(on_map(STAIRS)).area > 0.75 * STAIRS.area
    assert flight.area < 1.3 * STAIRS.area


def test_a_dropped_area_has_no_hall_or_stairs(spaces):
    corners = [picture_point(spaces, x, y) for x, y in ((-1, 12), (12, 12), (12, 18), (-1, 18))]
    traced = trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)], drop=[corners]))
    assert traced.stairs == []
    assert unary_union(traced.halls).intersection(on_map(box(0, 12.5, 12, 17))).area < 1


def test_a_dropped_landing_stays_dropped(spaces):
    foot = [picture_point(spaces, x, y) for x, y in ((4.8, 12.3), (11.8, 12.3), (11.8, 16.8), (4.8, 16.8))]
    halls = unary_union(trace(spaces, Choice(at=[picture_point(spaces, 25, 10.5)], drop=[foot])).halls)
    assert halls.intersection(on_map(box(6, 13.5, 11, 16))).area < 1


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


def joined(traced, bridges=(), mapped=(), ways=()):
    outlines = {"AA": box(0, 0, 40, 20), "BB": box(60, 0, 100, 20), "CC": box(100.2, 0, 140, 20)}
    lines, notes = network(traced, outlines, [LineString(m) for m in mapped], list(bridges), dict(ways))
    return unary_union([LineString(line) for line in lines]), notes


def hall(x0, x1, y=10.0):
    return Traced([box(x0, y - 1.5, x1, y + 1.5)], [], [LineString([(x0 + 1, y), (x1 - 1, y)])])


def test_halls_reach_the_bridge_between_them():
    bridge = {"points": [(40, 10), (60, 10)], "ends": ("AA", "BB"), "name": "bridge"}
    walked, notes = joined({"AA": hall(0, 40), "BB": hall(60, 100)}, [bridge])
    assert walked.distance(Point(40, 10)) < 0.01 and walked.distance(Point(60, 10)) < 0.01
    assert notes == []


def test_a_mapped_way_into_the_building_next_door_is_kept():
    walked, _ = joined({"BB": hall(60, 100), "CC": hall(100.2, 140)}, mapped=[[(80, 10), (120, 10)]])
    assert LineString([(80, 10), (120, 10)]).difference(walked.buffer(0.3)).length < 0.01


def test_a_marked_way_joins_two_buildings():
    halls = {"BB": hall(60, 100), "CC": hall(100.2, 140, y=16)}
    walked, _ = joined(halls, ways={"BB": [[(98, 12), (103, 14)]]})
    assert line_merge(walked).geom_type == "LineString"
    assert walked.distance(Point(63, 10)) < 0.1 and walked.distance(Point(137, 16)) < 0.1


def test_a_marked_way_joins_halls_of_one_building():
    apart = Traced(
        [box(0, 8, 14, 11), box(26, 8, 40, 11)],
        [],
        [LineString([(1, 9.5), (13, 9.5)]), LineString([(27, 9.5), (39, 9.5)])],
    )
    assert any("left out" in note for note in joined({"AA": apart})[1])
    walked, notes = joined({"AA": apart}, ways={"AA": [[(14, 12), (26, 12)]]})
    assert notes == [] and walked.distance(Point(20, 12)) < 0.01


def test_a_building_with_no_plan_keeps_its_mapped_corridors():
    walked, _ = joined({"AA": hall(0, 40)}, mapped=[[(62, 5), (98, 5)]])
    assert walked.distance(Point(80, 5)) < 0.01


def test_a_hall_nothing_leads_to_is_left_out_and_reported():
    lost = Traced(
        [box(0, 8, 25, 11), box(36, 0, 39, 5)],
        [],
        [LineString([(1, 9.5), (24, 9.5)]), LineString([(37.5, 0.5), (37.5, 4.5)])],
    )
    walked, notes = joined({"AA": lost})
    assert walked.distance(Point(37.5, 2)) > 5
    assert len(notes) == 1 and notes[0].startswith("AA: left out 4 m")
